"""One local configuration record for Web and Agent; hardware remains simulated.

Desired settings, device readback and host observations are different evidence.
No external application writes, audio capture, window injection or permission grants.
"""
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
import uuid

from device_bridge import BridgeError
from device_sim import valid_shortcut


class ControlError(Exception):
    def __init__(self, code, message, status=409):
        super().__init__(message)
        self.code, self.status = code, status


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def identifier(value):
    return isinstance(value, str) and value not in ('constructor', 'prototype', '__proto__') and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9:_-]{0,95}', value)


def text(value, limit=500):
    return isinstance(value, str) and len(value) <= limit and not any((ord(c) < 32 and c not in '\n\t') or 0xD800 <= ord(c) <= 0xDFFF for c in value)


def normalized_shortcut(value):
    return re.sub(r'\s+', '', value).replace('RightAlt', 'RightOption').replace('LeftAlt', 'LeftOption')


def validate_document(value):
    required = {'context', 'speak', 'profiles', 'library', 'catalog'}
    if not isinstance(value, dict) or set(value) != required:
        raise ControlError('INVALID_DOCUMENT', '共享配置字段不完整。', 400)
    context = value['context']
    if not isinstance(context, dict) or set(context) != {'device_id', 'platform', 'profile_id'} or not identifier(context['device_id']) or context['platform'] not in ('macos', 'windows', 'unknown') or not identifier(context['profile_id']):
        raise ControlError('INVALID_CONTEXT', '需要设备、系统和当前按键方案。', 400)
    speak = value['speak']
    if not isinstance(speak, dict) or set(speak) != {'toolId', 'shortcut', 'mode', 'enabled'} or not identifier(speak['toolId']) or not text(speak['shortcut'], 120) or speak['mode'] not in ('hold', 'toggle', 'single') or type(speak['enabled']) is not bool:
        raise ControlError('INVALID_SPEAK', 'Speak 设置格式无效。', 400)
    profiles = value['profiles']
    if not isinstance(profiles, dict) or not 1 <= len(profiles) <= 120 or context['profile_id'] not in profiles:
        raise ControlError('INVALID_PROFILES', '按键方案无效。', 400)
    for name, profile in profiles.items():
        if not identifier(name) or not isinstance(profile, dict) or set(profile) != {'name', 'keys'} or not text(profile['name'], 120) or not isinstance(profile['keys'], dict) or set(profile['keys']) != {'k1', 'k2', 'k3'}:
            raise ControlError('INVALID_PROFILES', '按键方案字段无效。', 400)
        for key in profile['keys'].values():
            if not isinstance(key, dict) or not identifier(key.get('action')) or len(json.dumps(key)) > 8192:
                raise ControlError('INVALID_KEY', '按键数据无效。', 400)
    catalog = value['catalog']
    if not isinstance(catalog, list) or len(catalog) > 80:
        raise ControlError('INVALID_CATALOG', 'Skill 数量超过本地试验范围。', 400)
    ids = set()
    for item in catalog:
        fields = {'id', 'name', 'description', 'prompt', 'status', 'custom', 'requires', 'input', 'output'}
        if not isinstance(item, dict) or set(item) != fields or not identifier(item['id']) or item['id'] in ids or not text(item['name'], 100) or not text(item['description'], 500) or not text(item['prompt'], 12000) or item['status'] not in ('ready', 'needs-adaptation') or type(item['custom']) is not bool or item['requires'] not in ([], ['email']) or item['input'] not in ('provided-text', 'email-connection') or not text(item['output'], 300):
            raise ControlError('INVALID_SKILL', 'Skill 信息或输入要求无效。', 400)
        ids.add(item['id'])
    if not isinstance(value['library'], list) or any(not isinstance(s, str) for s in value['library']) or len(value['library']) != len(set(value['library'])) or not set(value['library']) <= ids:
        raise ControlError('INVALID_LIBRARY', '已添加 Skill 与目录不一致。', 400)
    for profile in profiles.values():
        for key in profile['keys'].values():
            if key['action'] == 'skill' and (not isinstance(key.get('skill'), dict) or key['skill'].get('id') not in ids):
                raise ControlError('MISSING_SKILL', '按键引用的 Skill 不在目录中。', 400)
    return copy.deepcopy(value)


class Control:
    def __init__(self, server, directory):
        self.server = server
        self.directory = Path(directory)
        self.path = self.directory / 'control.json'
        self.plans = {}
        if not self.path.exists():
            self._save({'format': 'micnow-control/1', 'revision': 0, 'document': None,
                        'preferences': {}, 'history': [], 'requests': {}, 'last_result': None,
                        'pending': None, 'verification': None, 'updated_at': None, 'source': None})
        state = self._load()
        if state['pending']:
            state['last_result'] = {'status': 'interrupted', 'message': '上次配置中断，已保留设置；请重新回读核对。', 'at': now()}
            state['pending'] = None
            state['verification'] = None
            self._save(state)

    def _load(self):
        try:
            if self.path.is_symlink() or self.path.stat().st_size > 8 * 1024 * 1024:
                raise ValueError()
            state = json.loads(self.path.read_text())
            if state['format'] != 'micnow-control/1' or type(state['revision']) is not int:
                raise ValueError()
            if state['document']:
                validate_document(state['document'])
            return state
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise ControlError('STORAGE_UNAVAILABLE', '本地配置无法读取，原文件已保留。') from error

    def _save(self, value):
        if self.directory.is_symlink() or self.path.is_symlink():
            raise ControlError('UNSAFE_PATH', '配置目录已变化，停止写入。')
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, path = tempfile.mkstemp(prefix='.control-', dir=str(self.directory))
        try:
            with os.fdopen(fd, 'w') as stream:
                json.dump(value, stream, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(path, self.path)
        finally:
            if os.path.exists(path):
                os.unlink(path)

    def _check(self, state, revision):
        if type(revision) is not int or revision != state['revision']:
            raise ControlError('REVISION_CONFLICT', '配置已被另一处修改，请先载入最新设置。')

    def _commit(self, state, document, source, kind, preferences=None, result=None):
        state['history'] = (state['history'] + [{'document': state['document'], 'preferences': state['preferences'], 'kind': kind}])[-12:]
        state.update(document=document, preferences=preferences if preferences is not None else state['preferences'],
                     revision=state['revision'] + 1, source=source, updated_at=now(), pending=None,
                     last_result=result or {'status': 'saved', 'message': '已保存共享配置，真实设备待验证。', 'at': now()})
        self._save(state)

    def view(self):
        state = self._load()
        device = self.server.bridge.state()
        document = state['document']
        desired = document['speak'] if document else None
        actual = device['config']
        differences = []
        if desired:
            for field, actual_field in [('shortcut', 'shortcut'), ('mode', 'speak_mode')]:
                left, right = desired[field], actual[actual_field]
                if (normalized_shortcut(left) != normalized_shortcut(right)) if field == 'shortcut' else (left != right):
                    differences.append({'field': field, 'desired': left, 'observed': right})
        last = state.get('verification') or {}
        verification_current = bool(last.get('verified') and last.get('speak') == desired and last.get('session_id') == device['session_id'] and last.get('device_revision') == device['revision'] and not differences and device['verification']['config'])
        public = {k: state[k] for k in ('revision', 'document', 'preferences', 'updated_at', 'source', 'last_result')}
        return dict(public, schema='micnow-control/1', initialized=document is not None,
                    can_undo=bool(state['history'] and state['history'][-1]['document']),
                    simulation=True, hardware_verified=False, device={k: device[k] for k in ('session_id', 'revision', 'config', 'verification')},
                    differences=differences, verification_current=verification_current,
                    host_inspection=self.server.host_inspection.view(),
                    capabilities={'read': True, 'shared_config': True, 'simulated_apply': True, 'real_device_apply': False,
                                  'external_app_write': False, 'task_prepare': True, 'task_execute': False},
                    task_state={'state': 'unknown', 'reason': '当前配置接口不证明 Agent 任务已执行；任务灯态继续由宿主事件接入。'})

    def sync(self, data, source):
        state = self._load()
        self._check(state, data['expected_revision'])
        document = validate_document(data['document'])
        if state['document']:
            old = state['document']['context']
            if (old['device_id'], old['platform']) != (document['context']['device_id'], document['context']['platform']):
                raise ControlError('CONTEXT_CHANGED', '共享会话属于另一台设备或系统，未覆盖其配置。')
        if state['document'] != document:
            only_selection = state['document'] and all(state['document'][k] == document[k] for k in document if k != 'context')
            if only_selection:
                # Viewing a different App is a concurrency boundary, not an undoable edit.
                state.update(document=document, revision=state['revision'] + 1, source=source, updated_at=now())
                self._save(state)
            else:
                self._commit(state, document, source, 'web-edit' if state['document'] else 'import')
        return self.view()

    def plan(self, data):
        if type(data.get('match_typeless', False)) is not bool:
            raise ControlError('INVALID_ARGUMENT', '匹配选项需要 true 或 false。', 400)
        state = self._load()
        self._check(state, data['expected_revision'])
        if not state['document']:
            raise ControlError('OPEN_WEB_FIRST', '请先打开本地看板，接入现有配置。')
        document = copy.deepcopy(state['document'])
        host_id = None
        if data.get('match_typeless'):
            host = self.server.host_inspection.view()
            ui = host.get('ui_observation') if host else None
            if not host or not host['software'].get('adapter_verified') or len(host['settings']['shortcuts']) != 1:
                raise ControlError('INSPECT_TYPELESS', '先读取并核对当前 Typeless 设置。')
            fresh = ui and 0 <= time.time() - datetime.fromisoformat(ui['observed_at'].replace('Z', '+00:00')).timestamp() <= 3600
            if not fresh or not ui.get('settings_match') or ui['dictation_mode'] not in ('hold', 'toggle'):
                raise ControlError('CHECK_TYPELESS_UI', '需要 Agent 核对 Typeless 的开始与结束方式。')
            document['speak'].update(toolId='typeless', shortcut=host['settings']['shortcuts'][0], mode=ui['dictation_mode'])
            host_id = host['id']
        device = self.server.bridge.state()
        target = document['speak']
        chord = normalized_shortcut(target['shortcut'])
        if target['toolId'] != 'typeless' or not target['enabled'] or not valid_shortcut(chord) or target['mode'] not in ('hold', 'toggle'):
            raise ControlError('UNSUPPORTED_CONFIGURATION', '当前模拟写入仅支持已启用的 Typeless、有效快捷键与按住/按两次模式；原设置保留。')
        plan_id = str(uuid.uuid4())
        plan = {'id': plan_id, 'revision': state['revision'], 'session_id': device['session_id'],
                'device_revision': device['revision'], 'created': time.monotonic(), 'document': document,
                'host_id': host_id, 'before_device': copy.deepcopy(device['config'])}
        self.plans = {k: v for k, v in self.plans.items() if time.monotonic() - v['created'] < 300}
        self.plans[plan_id] = plan
        return {'plan_id': plan_id, 'revision': state['revision'], 'before': state['document']['speak'],
                'after': target, 'device_before': device['config'], 'simulation': True,
                'message': '应用到本地模拟设备并回读；不修改 Typeless，不表示真机可用。'}

    def apply(self, data, source):
        state = self._load()
        request_id = data['request_id']
        if not identifier(request_id) or len(request_id) > 80 or not identifier(data['plan_id']):
            raise ControlError('INVALID_REQUEST', '请求编号无效。', 400)
        if request_id in state['requests']:
            receipt = state['requests'][request_id]
            if receipt['plan_id'] != data['plan_id']:
                raise ControlError('REQUEST_REUSED', '此请求编号已用于另一项配置。')
            current = self.view()
            if receipt['result'].get('verified') and (not current['verification_current'] or receipt['result']['session_id'] != current['device']['session_id'] or receipt['result']['device_revision'] != current['device']['revision']):
                return {'status':'stale', 'verified':False, 'replayed':True, 'message':'这项请求曾执行过，但当前配置已经变化；请重新核对。', 'at':now()}
            return dict(receipt['result'], replayed=True)
        self._check(state, data['expected_revision'])
        plan = self.plans.get(data['plan_id'])
        if not plan or time.monotonic() - plan['created'] > 300 or plan['revision'] != state['revision']:
            raise ControlError('PLAN_EXPIRED', '配置预览已失效，请重新检查差异。')
        device = self.server.bridge.state()
        if device['session_id'] != plan['session_id'] or device['revision'] != plan['device_revision']:
            raise ControlError('DEVICE_CHANGED', '设备或其设置已变化，请重新读取。')
        if plan['host_id']:
            before = self.server.host_inspection.view()
            after = self.server.host_inspection.inspect()
            if before['id'] != plan['host_id'] or before['settings'] != after['settings'] or before['software'] != after['software'] or not after.get('ui_observation'):
                raise ControlError('HOST_CHANGED', 'Typeless 设置已变化，请重新核对。')
        original_state = copy.deepcopy(state)
        state['pending'] = {'request_id': request_id, 'plan_id': plan['id'], 'before': plan['before_device'], 'phase': 'applying'}
        self._save(state)
        target = plan['document']['speak']
        try:
            reply = self.server.bridge.setup({'shortcut': normalized_shortcut(target['shortcut']), 'speak_mode': target['mode']}, source, request_id)
            state['pending']['phase'] = 'verifying'
            self._save(state)
            checked = self.server.bridge.state()
            expected = dict(plan['before_device'], shortcut=normalized_shortcut(target['shortcut']), speak_mode=target['mode'])
            if not reply.get('ok') or checked['config'] != expected or not checked['verification']['config']:
                raise ControlError('READBACK_FAILED', '模拟设备回读未通过。')
            result = {'status': 'verified', 'verified': True, 'session_id': checked['session_id'],
                      'device_revision': checked['revision'], 'message': '共享配置与模拟设备回读一致；真机收音与出字待验证。', 'at': now()}
            state['verification'] = dict(result, speak=copy.deepcopy(target))
            self._commit(state, plan['document'], source, 'apply', result=result)
            state['history'][-1]['device_undo'] = {'before': plan['before_device'], 'after': checked['config'],
                                                 'session_id': checked['session_id'], 'revision': checked['revision']}
        except (ControlError, BridgeError, OSError) as error:
            restored = False
            try:
                current = self.server.bridge.state()
                # Only restore this same session; never send an old plan to a new device.
                if current['session_id'] == plan['session_id']:
                    original = plan['before_device']
                    rollback = self.server.bridge.setup({'shortcut': original['shortcut'], 'speak_mode': original['speak_mode']}, source, request_id + '-restore')
                    restored = bool(rollback.get('ok') and self.server.bridge.state()['config'] == original)
            except (BridgeError, OSError):
                pass
            result = {'status': 'failed', 'verified': False, 'restored': restored, 'at': now(),
                      'message': '配置未通过，已恢复模拟设备原设置。' if restored else '配置未通过，设备结果待确认；已保留共享设置。',
                      'error': getattr(error, 'code', 'WRITE_FAILED')}
            state = original_state
            state.update(pending=None, last_result=result, verification=None)
        state['requests'][request_id] = {'plan_id': plan['id'], 'result': result}
        state['requests'] = dict(list(state['requests'].items())[-24:])
        self._save(state)
        return result

    def bind(self, data, source):
        state = self._load()
        self._check(state, data['expected_revision'])
        document = copy.deepcopy(state['document'])
        if not document:
            raise ControlError('OPEN_WEB_FIRST', '请先打开本地看板。')
        if data['key'] not in ('k2', 'k3'):
            raise ControlError('PROTECTED_KEY', 'Agent 自动配置保留 Speak 和第一键；请在原按键流程中手动确认。')
        profile_id = data.get('profile_id') or document['context']['profile_id']
        if not identifier(profile_id) or profile_id not in document['profiles']:
            raise ControlError('UNKNOWN_PROFILE', '当前按键方案已变化。')
        item = next((s for s in document['catalog'] if s['id'] == data['skill_id']), None)
        if not item or item['id'] not in document['library'] or item['status'] != 'ready':
            raise ControlError('SKILL_NOT_READY', '请先添加并完成这个 Skill 的适配。')
        old = document['profiles'][profile_id]['keys'][data['key']]
        if old.get('action') == 'skill' and old.get('skill', {}).get('id') == item['id']:
            return self.view()
        document['profiles'][profile_id]['keys'][data['key']] = {
            'action': 'skill', 'type': 'skill', 'shortcut': '', 'label': '', 'description': '',
            'skill': {'id': item['id'], 'targetAgent': 'current'}, 'defaultPolicy': 'enabled',
            'validation': 'local-preview', 'risk': 'low', 'note': '', 'platformNotes': {},
            'reviewedShortcuts': {}, 'enabled': True}
        self._commit(state, document, source, 'binding')
        return self.view()

    def preference(self, data, source):
        state = self._load()
        self._check(state, data['expected_revision'])
        if not state['document'] or data['skill_id'] not in state['document']['library']:
            raise ControlError('UNKNOWN_SKILL', '请先添加这个 Skill。')
        if data['style'] not in ('default', 'concise', 'detailed'):
            raise ControlError('INVALID_PREFERENCE', '请选择默认、简短或详细。', 400)
        prefs = copy.deepcopy(state['preferences'])
        if data['style'] == 'default':
            prefs.pop(data['skill_id'], None)
        else:
            prefs[data['skill_id']] = {'style': data['style']}
        if prefs != state['preferences']:
            self._commit(state, state['document'], source, 'preference', preferences=prefs)
        return self.view()

    def undo(self, data, source):
        state = self._load()
        self._check(state, data['expected_revision'])
        if not state['history'] or not state['history'][-1]['document']:
            raise ControlError('NO_HISTORY', '没有可撤销的配置修改。')
        previous = state['history'][-1]
        original = copy.deepcopy(state)
        previous = copy.deepcopy(previous)
        profile_id = state['document']['context']['profile_id']
        if profile_id in previous['document']['profiles']:
            previous['document']['context']['profile_id'] = profile_id
        result = {'status': 'saved', 'message': '已撤销上次修改；设备需重新核验。', 'at': now()}
        rollback = previous.get('device_undo')
        if rollback:
            current = self.server.bridge.state()
            if current['session_id'] != rollback['session_id'] or current['revision'] != rollback['revision'] or current['config'] != rollback['after']:
                raise ControlError('DEVICE_CHANGED', '设备已变化，未撤销；请重新核对设置。')
            state['pending'] = {'action': 'undo', 'before': rollback['before']}
            self._save(state)
            try:
                reply = self.server.bridge.setup({'shortcut': rollback['before']['shortcut'], 'speak_mode': rollback['before']['speak_mode']}, source, str(uuid.uuid4()))
                checked = self.server.bridge.state()
                if not reply.get('ok') or checked['config'] != rollback['before'] or not checked['verification']['config']:
                    raise ControlError('UNDO_READBACK_FAILED', '撤销回读未通过，共享配置保留。')
                state['verification'] = {'verified': True, 'session_id': checked['session_id'], 'device_revision': checked['revision'], 'speak': copy.deepcopy(previous['document']['speak'])}
                result['message'] = '已撤销上次调整，并回读确认模拟设备。'
            except (ControlError, BridgeError, OSError) as error:
                original.update(pending=None, verification=None, last_result={'status':'failed', 'message':'撤销未通过，保留共享配置；请重新核对设备。', 'at':now()})
                self._save(original)
                raise ControlError('UNDO_FAILED', original['last_result']['message']) from error
        state.update(document=previous['document'], preferences=previous['preferences'],
                     history=state['history'][:-1], revision=state['revision'] + 1,
                     last_result=result, source=source, updated_at=now(), pending=None)
        if not rollback and digest(original['document']['speak']) == digest(state['document']['speak']):
            result['message'] = '已撤销上次修改，按键设置已同步。'
        self._save(state)
        return self.view()

    def task(self, data):
        state = self._load()
        if not state['document']:
            raise ControlError('OPEN_WEB_FIRST', '请先打开本地看板。')
        document = state['document']
        item = next((s for s in document['catalog'] if s['id'] == data['skill_id'] and s['id'] in document['library']), None)
        if not item:
            raise ControlError('UNKNOWN_SKILL', '没有找到已添加的 Skill。')
        if not text(data.get('input', ''), 20000):
            raise ControlError('INVALID_INPUT', '输入内容过长或格式无效。', 400)
        if data.get('input_source', 'provided-text') not in ('provided-text', 'selection', 'utterance'):
            raise ControlError('INVALID_INPUT_SOURCE', '只使用用户明确提供的文字、选区或本次语音。', 400)
        if item['status'] != 'ready':
            return {'status': 'needs_adaptation', 'message': '这个 Skill 的脚本或平台依赖尚未适配。', 'executed': False}
        if item['requires']:
            return {'status': 'needs_connection', 'requires': item['requires'], 'message': '请由当前 Agent 核对邮箱连接，再通过宿主的授权工具执行。', 'executed': False}
        if not data.get('input', '').strip():
            return {'status': 'needs_input', 'message': '请提供要处理的内容。', 'executed': False}
        return {'status': 'prepared', 'skill': {k: item[k] for k in ('id', 'name', 'prompt', 'input', 'output')},
                'preference': state['preferences'].get(item['id'], {'style': 'default'}),
                'input': {'source': data.get('input_source', 'provided-text'), 'text': data['input']},
                'executed': False, 'message': '只准备本次任务；未读取剪贴板、发送到窗口或执行外部操作。'}

    def dispatch(self, action, data, source):
        fields = {
            'sync': ({'expected_revision', 'document'}, set()),
            'plan': ({'expected_revision'}, {'match_typeless'}),
            'apply': ({'expected_revision', 'plan_id', 'request_id'}, set()),
            'bind': ({'expected_revision', 'key', 'skill_id'}, {'profile_id'}),
            'preference': ({'expected_revision', 'skill_id', 'style'}, set()),
            'undo': ({'expected_revision'}, set()),
            'task': ({'skill_id'}, {'input', 'input_source'})}
        if action not in fields:
            raise ControlError('UNKNOWN_ACTION', '不支持此配置操作。', 404)
        required, optional = fields[action]
        if not isinstance(data, dict) or set(data) - required - optional or required - set(data):
            raise ControlError('INVALID_ARGUMENT', '操作字段无效。', 400)
        if 'skill_id' in data and not identifier(data['skill_id']):
            raise ControlError('INVALID_ARGUMENT', 'Skill 编号无效。', 400)
        if action in ('plan', 'task'):
            return getattr(self, action)(data)
        return getattr(self, action)(data, source)
