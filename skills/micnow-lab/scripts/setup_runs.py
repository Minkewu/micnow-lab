"""Receipt-backed, cancellable local setup jobs. Simulation transport only."""
import copy
import hashlib
import json
import threading
import time
from collections import OrderedDict

from device_bridge import BridgeError
from device_sim import valid_shortcut

STEPS = (('connect', '识别模拟设备'), ('read', '读取并保留已有设置'),
         ('save', '配置 Speak'), ('verify', '回读核对'),
         ('trial', '测试模拟 Speak'), ('keys', '检查按键保护'))


class SetupStopped(Exception):
    def __init__(self, code, message):
        self.code, self.message = code, message


class SetupRuns:
    def __init__(self, server):
        self.server = server
        self.lock = threading.RLock()
        self.runs = OrderedDict()
        self.latest = None
        self.cancelled = threading.Event()
        self.worker = None

    def busy(self):
        with self.lock:
            return bool(self.latest and self.runs[self.latest]['status'] == 'running')

    def view(self):
        # Progress has its own lock: a slow serial reply must not freeze the UI.
        with self.lock:
            run = copy.deepcopy(self.runs.get(self.latest))
        state = self.server.bridge.state(refresh=not self.busy())
        current = {k: state[k] for k in ('session_id', 'revision', 'config', 'speak', 'verification')}
        if run:
            run.pop('fingerprint', None)
            run['current'] = (run['session_id'] == state['session_id'] and
                              (run['status'] != 'completed' or (
                                  run['result']['revision'] == state['revision'] and
                                  run['result']['config'] == state['config'] and
                                  state['verification']['config'] and state['verification']['trial'] and
                                  not state['speak']['active'] and not state['speak']['pressed'])))
        return {'ok': True, 'connected': True, 'simulation': True,
                'capabilities': {'simulated_setup': True, 'real_device_setup': False,
                                 'software_install': False},
                'device_id': state['device']['id'], 'current': current, 'run': run,
                'host_inspection': self.server.host_inspection.view()}

    def start(self, data, source):
        allowed = {'id', 'session_id', 'expected_revision', 'shortcut', 'speak_mode', 'target_app', 'host'}
        if set(data) - allowed or not {'id', 'session_id', 'expected_revision'} <= set(data):
            raise BridgeError('INVALID_ARGUMENT', '需要当前模拟会话、配置版本和请求编号。')
        if (not isinstance(data['id'], str) or not 0 < len(data['id']) <= 96 or
                not isinstance(data['session_id'], str) or type(data['expected_revision']) is not int or
                data.get('host', 'local') not in ('codex', 'workbuddy', 'local') or
                ('shortcut' in data and not valid_shortcut(data['shortcut'])) or
                ('speak_mode' in data and data['speak_mode'] not in ('hold', 'toggle')) or
                ('target_app' in data and data['target_app'] not in ('codex', 'workbuddy', 'general'))):
            raise BridgeError('INVALID_ARGUMENT', '配置参数无效。')
        fingerprint = json.dumps(data, sort_keys=True)
        with self.lock:
            existing = self.runs.get(data['id'])
            if existing:
                if existing['fingerprint'] != fingerprint:
                    raise BridgeError('ID_CONFLICT', '此请求编号已用于另一份配置。')
                return copy.deepcopy(existing)
            if self.busy():
                raise BridgeError('SETUP_BUSY', '已有配置正在进行，请等待或取消当前配置。')
            state = self.server.bridge.state()
            if state['session_id'] != data['session_id']:
                raise BridgeError('SESSION_CHANGED', '模拟设备已更换，请刷新后重试。')
            if state['revision'] != data['expected_revision']:
                raise BridgeError('REVISION_CONFLICT', '设置已经变化，请重新读取后配置。')
            if not state['simulation'] or state['real_hardware_connected']:
                raise BridgeError('SIMULATION_ONLY', '此流程仅支持模拟设备。')
            self.cancelled.clear()
            run = {'id': data['id'], 'fingerprint': fingerprint, 'session_id': state['session_id'],
                   'source': source, 'host': data.get('host', 'local'), 'status': 'running',
                   'started_at': time.time(), 'finished_at': None, 'result': None, 'error': None,
                   'simulation': True, 'steps': [{'id': key, 'label': label, 'status': 'pending',
                                                'receipts': []} for key, label in STEPS]}
            self.runs[run['id']] = run
            self.latest = run['id']
            while len(self.runs) > 32:
                self.runs.popitem(last=False)
            self.worker = threading.Thread(target=self._execute, args=(run, data), daemon=True)
            self.worker.start()
            return copy.deepcopy(run)

    def cancel(self, run_id):
        with self.lock:
            if run_id != self.latest:
                raise BridgeError('STALE_OPERATION', '当前配置已变化，请刷新。')
            if self.busy():
                self.cancelled.set()
            return {'requested': self.busy(), 'id': run_id}

    def _check(self):
        if self.cancelled.is_set():
            raise SetupStopped('CANCELLED', '已停止后续步骤，已保存的设置保留。')

    def _execute(self, run, data):
        bridge = self.server.bridge
        step = None
        activated = False
        desired = None
        error = None
        trial = None
        def stage(key):
            nonlocal step
            self._check()
            with self.lock:
                step = next(item for item in run['steps'] if item['id'] == key)
                step.update(status='running', started_at=time.time())
        def done(note):
            with self.lock:
                step.update(status='done', note=note, finished_at=time.time())
        def call(name, args=None, suffix=None, allow_failure=False):
            self._check()
            request_id = hashlib.sha256((run['id'] + ':' + (suffix or name)).encode()).hexdigest()[:32]
            reply = bridge.command(name, args or {}, run['source'], request_id)
            with self.lock:
                step['receipts'].append({'command': name, 'request_id': request_id,
                                         'ok': reply.get('ok', False), 'at': time.time(),
                                         'error': reply.get('error', {}).get('code')})
            if not reply.get('ok') and not allow_failure:
                failure = reply.get('error', {})
                raise SetupStopped(failure.get('code', 'DEVICE_ERROR'), failure.get('message', '设备未确认此步骤。'))
            return reply
        try:
            # One configuration owner; progress reads and cancellation do not take this lock.
            with self.server.lock:
                stage('connect')
                if bridge.state()['session_id'] != run['session_id']:
                    raise SetupStopped('SESSION_CHANGED', '模拟设备已更换。')
                call('device.info')
                capabilities = call('device.capabilities')['result']
                done('已收到设备身份与能力回执')
                stage('read')
                original = call('config.get')['result']
                if original['revision'] != data['expected_revision']:
                    raise SetupStopped('REVISION_CONFLICT', '设置已经变化，未覆盖新设置。')
                desired = dict(original['config'], **{k: data[k] for k in ('shortcut', 'speak_mode', 'target_app') if k in data})
                if bridge.initial_shortcut_pending and original['revision'] == 0 and 'shortcut' not in data:
                    desired['shortcut'] = bridge.known_shortcut
                if desired['target_app'] not in capabilities['supported_apps']:
                    raise SetupStopped('UNSUPPORTED_APP', '模拟环境暂不支持此配置，原设置保留。')
                bindings = self.server.dashboard.state(self.server.platform_skill.state())
                done('保留已有快捷键、语音工具和 Skill 绑定')
                stage('save')
                patch = {k: v for k, v in desired.items() if original['config'][k] != v}
                timed_out = False
                if patch:
                    reply = call('config.set', {'patch': patch, 'expected_revision': original['revision']}, allow_failure=True)
                    timed_out = reply.get('error', {}).get('code') == 'RESPONSE_TIMEOUT'
                    if not reply.get('ok') and not timed_out:
                        raise SetupStopped(reply['error']['code'], reply['error']['message'])
                    done('写入回执超时，继续回读确认' if timed_out else '模拟设备已保存')
                else:
                    done('已有设置符合要求，无需改写')
                stage('verify')
                verified = call('config.verify', {'expected_config': desired})['result']
                done('回读一致；丢失回执已核对' if timed_out else '设备回读与目标设置一致')
                stage('trial')
                if bridge.state()['speak']['active'] or bridge.state(False)['speak']['pressed']:
                    raise SetupStopped('SPEAK_BUSY', 'Speak 正在使用，结束后可重新检查。')
                activated = True
                call('speak.press')
                trial = call('speak.test')['result']
                call('speak.release')
                if desired['speak_mode'] == 'toggle':
                    call('speak.press', suffix='speak.stop.press')
                    call('speak.release', suffix='speak.stop.release')
                final = bridge.state()
                if final['speak']['active'] or final['speak']['pressed']:
                    raise SetupStopped('SPEAK_NOT_STOPPED', '模拟 Speak 尚未停止。')
                activated = False
                done('按下、样例返回与停止均已核验')
                stage('keys')
                after = self.server.dashboard.state(self.server.platform_skill.state())
                if bindings != after:
                    raise SetupStopped('BINDINGS_CHANGED', '按键绑定已变化，请重新核对。')
                done('Enter 与 Speak 保护保留；Skill 绑定未变')
                self._check()
                with self.lock:
                    run['result'] = {'revision': verified['revision'], 'config': desired,
                                     'config_verified': final['verification']['config'],
                                     'trial_verified': final['verification']['trial'],
                                     'speak_stopped': True, 'bindings_preserved': True,
                                     'settings_changed': bool(patch), 'timeout_reconciled': timed_out,
                                     'trial': trial, 'hardware_verified': False,
                                     'software_installed': False, 'external_app_tested': False}
                    run['status'] = 'completed'
        except (SetupStopped, BridgeError) as exc:
            error = {'code': exc.code, 'message': str(getattr(exc, 'message', exc))}
        except Exception:
            error = {'code': 'SETUP_ERROR', 'message': '本地配置中断，保留当前设置和记录。'}
        finally:
            if activated:
                # Even cancellation/failure must release a key this job pressed.
                with self.server.lock:
                    bridge.command('speak.release', source=run['source'])
                    if bridge.state()['speak']['active']:
                        bridge.command('speak.press', source=run['source'])
                        bridge.command('speak.release', source=run['source'])
                    if bridge.state()['speak']['active']:
                        error = {'code': 'STOP_UNCONFIRMED', 'message': '尚未确认 Speak 停止，请检查模拟连接。'}
            with self.lock:
                if error:
                    run['error'] = error
                    run['status'] = 'cancelled' if error['code'] == 'CANCELLED' else 'blocked'
                    if step and step['status'] == 'running':
                        step.update(status=run['status'], note=error['message'], finished_at=time.time())
                run['finished_at'] = time.time()
