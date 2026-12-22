"""Opt-in, read-only Typeless inspection. Never grants permission or captures audio."""
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import stat
import threading
import time
import uuid

from device_bridge import BridgeError

BUNDLE_ID = 'now.typeless.desktop'
TESTED_VERSIONS = {'2.13.0'}
MAX_BYTES = 524288


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def read_regular(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
        raise ValueError('Unsupported settings file')
    descriptor = os.open(str(path), os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    with os.fdopen(descriptor, 'rb') as stream:
        content = stream.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValueError('Settings file too large')
    return content


def label(value):
    if not isinstance(value, str) or not 0 < len(value) <= 160:
        return None
    return ''.join(c for c in value if ord(c) >= 32)


def shortcut(value):
    if not isinstance(value, str) or len(value) > 80:
        return None
    tokens = value.split('+')
    allowed = {'Fn', 'Ctrl', 'Control', 'Cmd', 'Command', 'Alt', 'Option', 'Shift',
               'LeftOption', 'RightOption', 'LeftAlt', 'RightAlt', 'LeftControl', 'RightControl',
               'LeftShift', 'RightShift', 'LeftCommand', 'RightCommand', 'Space', 'Enter',
               'Return', 'Tab', 'Escape', 'Backspace', 'Delete', 'Meta', 'Windows', '[', ']',
               'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'}
    if not 1 <= len(tokens) <= 5 or any(t not in allowed and not re.fullmatch(r'[A-Za-z0-9]|F(?:[1-9]|1[0-9]|2[0-4])', t) for t in tokens):
        return None
    return value


class HostInspection:
    def __init__(self, home=None, applications=None, system=None):
        self.home = Path(home) if home else Path.home()
        self.applications = applications or [Path('/Applications'), self.home / 'Applications']
        self.system = system or platform.system()
        self.lock = threading.RLock()
        self.report = None
        self.fingerprint = None

    def view(self):
        with self.lock:
            result = copy.deepcopy(self.report)
        if result:
            # A receipt is a dated observation, never a live permission or audio guarantee.
            result['snapshot_only'] = True
        return result

    def inspect(self):
        with self.lock:
            previous = self.report
            report = {'schema': 'micnow-host-inspection/0.1', 'id': str(uuid.uuid4()),
                      'inspected_at': timestamp(), 'platform': self.system, 'read_only': True,
                      'software': {'name': 'Typeless', 'status': 'not_found'},
                      'settings': {'status': 'not_read', 'shortcuts': [], 'saved_microphone': None},
                      'ui_observation': None, 'notes': [],
                      'verification': {'audio_captured': False, 'hardware_verified': False,
                                       'dictation_tested': False, 'settings_changed': False}}
            if self.system != 'Darwin':
                report['software']['status'] = 'unsupported_platform'
            else:
                self._read_app(report)
            # Hash only the small allowlisted projection, never account data or raw files.
            fingerprint = hashlib.sha256(json.dumps([report['software'], report['settings']], sort_keys=True).encode()).hexdigest()
            if previous and fingerprint == self.fingerprint:
                report['ui_observation'] = copy.deepcopy(previous.get('ui_observation'))
            elif previous and previous.get('ui_observation'):
                report['notes'].append('ui_observation_invalidated')
            self.fingerprint = fingerprint
            self.report = report
            return self.view()

    def _read_app(self, report):
        for root in self.applications:
            app = Path(root) / 'Typeless.app'
            try:
                info = plistlib.loads(read_regular(app / 'Contents/Info.plist'))
                if info.get('CFBundleIdentifier') != BUNDLE_ID:
                    continue
                version = info.get('CFBundleShortVersionString', '')
                if not isinstance(version, str) or not re.fullmatch(r'\d+(?:\.\d+){1,3}', version):
                    version = None
                report['software'] = {'name': 'Typeless', 'status': 'installed', 'version': version,
                                      'bundle_id': BUNDLE_ID, 'source': 'app_bundle',
                                      'adapter_verified': version in TESTED_VERSIONS}
                break
            except FileNotFoundError:
                continue
            except (OSError, ValueError, plistlib.InvalidFileException):
                report['software']['status'] = 'unreadable'
        if report['software']['status'] != 'installed':
            return
        try:
            path = self.home / 'Library/Application Support/Typeless/app-settings.json'
            raw = json.loads(read_regular(path))
            if not isinstance(raw, dict):
                raise ValueError('Unsupported settings schema')
            settings = {'status': 'read', 'source': 'typeless_settings_file',
                        'source_name': 'Typeless/app-settings.json', 'shortcuts': [], 'saved_microphone': None}
            bindings = raw.get('featureShortcutBindings')
            if isinstance(bindings, dict) and isinstance(bindings.get('dictationMode'), list):
                values = bindings['dictationMode']
                settings['shortcut_field'] = 'featureShortcutBindings.dictationMode'
                settings['shortcuts'] = list(dict.fromkeys(s for s in (shortcut(v) for v in values[:20]) if s))
                if len(settings['shortcuts']) != len(values):
                    report['notes'].append('unrecognized_shortcut')
            else:
                # Old pushToTalk keys remain in new versions: never use them as a fallback.
                report['notes'].append('shortcut_schema_unknown')
            microphone = raw.get('selectedMicrophoneDevice')
            if isinstance(microphone, dict) and label(microphone.get('label')):
                cached = raw.get('microphoneDevices', [])
                listed = any(isinstance(d, dict) and d.get('deviceId') == microphone.get('deviceId')
                             for d in cached) if isinstance(cached, list) and microphone.get('deviceId') else None
                settings['saved_microphone'] = {'label': label(microphone['label']),
                                               'listed_in_saved_devices': listed,
                                               'live_availability': 'unknown'}
                if listed is False:
                    report['notes'].append('saved_microphone_not_in_cached_list')
            report['settings'] = settings
            if not report['software']['adapter_verified']:
                report['notes'].append('version_needs_ui_verification')
        except FileNotFoundError:
            report['settings']['status'] = 'missing'
        except (OSError, ValueError, UnicodeError):
            report['settings']['status'] = 'unreadable'

    def observe(self, report_id, evidence, source):
        """Attach an Agent's explicit UI observation, tied to this settings snapshot.

        This is evidence reported by the host, not an OS permission API. The browser
        cannot submit it. No raw screenshots, account fields or arbitrary paths.
        """
        with self.lock:
            if source != 'agent':
                raise BridgeError('AGENT_OBSERVATION_REQUIRED', '界面核对需由 Agent 提交。')
            if not self.report or report_id != self.report['id']:
                raise BridgeError('STALE_INSPECTION', '设置快照已变化，请重新读取后核对。')
            required = {'observed_at', 'typeless_version', 'dictation_shortcut', 'dictation_mode',
                        'microphone_label', 'microphone_permission', 'accessibility_permission'}
            if not isinstance(evidence, dict) or set(evidence) != required:
                raise BridgeError('INVALID_OBSERVATION', '界面核对字段无效。')
            try:
                if not isinstance(evidence['observed_at'], str):
                    raise ValueError()
                observed = datetime.fromisoformat(evidence['observed_at'].replace('Z', '+00:00'))
                if observed.tzinfo is None or not -30 <= time.time() - observed.timestamp() <= 3600:
                    raise ValueError()
                if evidence['typeless_version'] != self.report['software'].get('version'):
                    raise ValueError()
                if not shortcut(evidence['dictation_shortcut']) or evidence['dictation_mode'] not in ('toggle', 'hold', 'unknown'):
                    raise ValueError()
                if not label(evidence['microphone_label']):
                    raise ValueError()
                if any(evidence[k] not in ('granted', 'denied', 'unknown') for k in ('microphone_permission', 'accessibility_permission')):
                    raise ValueError()
            except (ValueError, TypeError, KeyError):
                raise BridgeError('INVALID_OBSERVATION', '界面核对已过期或与当前版本不符。')
            # Re-read immediately to reject a concurrent Typeless edit before attaching evidence.
            expected = self.fingerprint
            self.inspect()
            if self.fingerprint != expected:
                raise BridgeError('STALE_INSPECTION', 'Typeless 设置已变化，请重新核对界面。')
            self.report['ui_observation'] = dict(evidence, source='agent_ui_observation', observer='Codex / Agent',
                                                  settings_match=evidence['dictation_shortcut'] in self.report['settings']['shortcuts'])
            return self.view()
