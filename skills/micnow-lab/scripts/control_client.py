#!/usr/bin/env python3
"""Task-level MicNow configuration access. Uses the same record as the local Web."""
import argparse
import json
from pathlib import Path
import sys
import uuid
from device_client import invoke


def call(connection, action, arguments=None):
    return invoke(connection, '/api/control' + ('/' + action if action != 'status' else ''),
                  dict(arguments or {}, source='agent') if action != 'status' else None)


def compact(state):
    document = state.get('document')
    configuration = None
    if document:
        context = document['context']
        configuration = {'context': context, 'speak': document['speak'], 'library': document['library'],
                         'current_profile': document['profiles'][context['profile_id']],
                         'profiles': [{'id': k, 'name': v['name']} for k, v in document['profiles'].items()]}
    return {**{k: v for k, v in state.items() if k != 'document'},
            'configuration': configuration,
            'skills': [] if not document else [{k: v for k, v in s.items() if k != 'prompt'} for s in document['catalog'] if s['id'] in document['library']]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    connection_source = p.add_mutually_exclusive_group(required=True)
    connection_source.add_argument('--connection')
    connection_source.add_argument('--session-file', help='Resolve the installed stable local session without scanning for credentials.')
    p.add_argument('action', choices=['status', 'sync', 'plan', 'apply', 'match', 'bind', 'preference', 'task', 'undo'])
    p.add_argument('--input-file', help='JSON arguments, never executed as code.')
    a = p.parse_args()
    try:
        if a.session_file:
            from control_mcp import SessionConnection
            a.connection = SessionConnection(a.session_file)()
        data = {}
        if a.input_file:
            path = Path(a.input_file)
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 524288:
                raise ValueError('参数文件无效。')
            data = json.loads(path.read_text())
            if not isinstance(data, dict):
                raise ValueError('参数需为对象。')
        if a.action == 'match':
            status = call(a.connection, 'status')
            if not status.get('ok'):
                result = status
            else:
                revision = status['control']['revision']
                preview = call(a.connection, 'plan', {'expected_revision': revision, 'match_typeless': True})
                result = preview if not preview.get('ok') else call(a.connection, 'apply', {
                    'expected_revision': revision, 'plan_id': preview['result']['plan_id'], 'request_id': str(uuid.uuid4())})
        else:
            result = call(a.connection, a.action, data)
        if 'control' in result:
            result['control'] = compact(result['control'])
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get('ok') and result.get('result', {}).get('status') not in ('failed','stale') else 1
    except (ValueError, OSError) as error:
        print(json.dumps({'ok': False, 'error': str(error)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    sys.exit(main())
