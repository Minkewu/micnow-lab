#!/usr/bin/env python3
"""Local stdio tools for shared configuration. No Agent token or model API required."""
import argparse
import json
import os
from pathlib import Path
import stat
import sys
import time
import uuid
from urllib.parse import parse_qsl, urlsplit
from control_client import call, compact
from device_client import read_connection


class SessionConnection:
    """Resolve only the explicitly installed session pointer on every call.

    Server restarts replace their temporary credential file. Never persist that
    temporary path in an Agent's MCP configuration or scan for other sessions.
    Discovery stays available when the local preview is stopped.
    """
    def __init__(self, path):
        self.path = Path(path).expanduser().absolute()
        self.dashboard_url = None

    def __call__(self):
        self.dashboard_url = None
        info = self.path.lstat()
        if (self.path.is_symlink() or not stat.S_ISREG(info.st_mode) or info.st_size > 8192
                or (hasattr(os, 'getuid') and info.st_uid != os.getuid())):
            raise ValueError('invalid_session_file')
        session = json.loads(self.path.read_text())
        if not isinstance(session, dict):
            raise ValueError('invalid_session_file')
        value = session.get('connection_file')
        local_plan = session.get('mode') == 'local-plan' and session.get('simulation') is False
        if (not local_plan and session.get('simulation') is not True) or not isinstance(value, str) or not Path(value).is_absolute():
            raise ValueError('invalid_session_connection')
        read_connection(value)
        url = session.get('preview_url')
        if isinstance(url, str) and len(url) <= 512 and not any(ord(c) < 32 for c in url):
            try:
                parsed = urlsplit(url)
                if (parsed.scheme == 'http' and parsed.hostname == '127.0.0.1'
                        and parsed.username is None and parsed.password is None
                        and parsed.port and parsed.path == '/'
                        and all(k in ('lang', 'setup') and v in ('zh-CN', 'en', 'ja', 'ko', 'agent')
                                for k, v in parse_qsl(parsed.query, keep_blank_values=True))
                        and parsed.fragment in ('speak', 'keys', 'voice', 'settings', '')):
                    self.dashboard_url = url
            except ValueError:
                pass
        return value

def schema(properties=None, required=()):
    return {'type':'object', 'properties':properties or {}, 'required':list(required), 'additionalProperties':False}

REV = {'expected_revision': {'type':'integer', 'minimum':0}}
TEXT = {'type':'string'}
TOOLS = [
    ('micnow_inspect', '直接读取本地方案、Speak、Skill、revision 和看板同步结果。改键随后调用 micnow_bind_skill；恢复调用 micnow_undo。', schema(), True),
    ('micnow_configure', '仅供明确开启的历史模拟实验使用。local-plan 模式不支持设备写入；更改本地第二、第三键请用 micnow_bind_skill。', schema({**REV,'match_typeless':{'type':'boolean'}}, REV), False),
    ('micnow_bind_skill', '更换当前或指定方案的第二、第三键 Skill；保留第一键与 Speak。', schema({**REV,'key':{'type':'string','enum':['k2','k3']},'skill_id':TEXT,'profile_id':TEXT}, [*REV,'key','skill_id']), False),
    ('micnow_set_preference', '保存用户明确提出的回复长度偏好，不自行改变按键。', schema({**REV,'skill_id':TEXT,'style':{'type':'string','enum':['default','concise','detailed']}}, [*REV,'skill_id','style']), False),
    ('micnow_prepare_task', '只加载一个已添加 Skill，检查显式输入和依赖。返回正文与输入，交由当前宿主执行；不粘贴、不发送。', schema({'skill_id':TEXT,'input':TEXT,'input_source':{'type':'string','enum':['provided-text','selection','utterance']}}, ['skill_id']), True),
    ('micnow_undo', '本地方案：恢复上次 Agent 改动的按键，保留 Speak 和其他设置；按键后来被修改则停止，不写硬件。历史模拟模式依旧检查会话与回读。', schema(REV, REV), False),
]
VERSIONS = ('2025-11-25','2025-06-18','2025-03-26','2024-11-05')

def execute(connection, name, arguments):
    definition = next((t for t in TOOLS if t[0] == name), None)
    if not definition or not isinstance(arguments,dict):
        raise ValueError('unknown_tool_or_invalid_arguments')
    contract = definition[2]
    if set(arguments)-set(contract['properties']) or set(contract['required'])-set(arguments):
        raise ValueError('unexpected_or_missing_arguments')
    resolver = connection
    connection = resolver() if callable(resolver) else resolver
    if name == 'micnow_inspect':
        result = call(connection,'status')
    elif name == 'micnow_configure':
        result = call(connection,'plan',arguments)
        if result.get('ok'):
            result = call(connection,'apply', {'expected_revision':arguments['expected_revision'],
                'plan_id':result['result']['plan_id'], 'request_id':str(uuid.uuid4())})
    else:
        action = {'micnow_bind_skill':'bind','micnow_set_preference':'preference','micnow_prepare_task':'task','micnow_undo':'undo'}[name]
        result = call(connection,action,arguments)
    if 'control' in result: result['control'] = compact(result['control'])
    if isinstance(resolver, SessionConnection) and resolver.dashboard_url:
        result['dashboard_url'] = resolver.dashboard_url
    return result

def handle(message, connection):
    method = message.get('method')
    params = message.get('params',{})
    if not isinstance(params,dict): raise ValueError('invalid_params')
    if method == 'initialize':
        return {'protocolVersion':params.get('protocolVersion') if params.get('protocolVersion') in VERSIONS else VERSIONS[0],
                'serverInfo':{'name':'micnow-control-local','version':'0.8.0-local.1'}, 'capabilities':{'tools':{'listChanged':False}}}
    if method == 'ping': return {}
    if method == 'tools/list':
        return {'tools':[{'name':name,'description':description,'inputSchema':contract,'outputSchema':{'type':'object','properties':{'ok':{'type':'boolean'}},'required':['ok'],'additionalProperties':True},
                         'annotations':{'readOnlyHint':read,'destructiveHint':False,'openWorldHint':False}}
                        for name,description,contract,read in TOOLS]}
    if method == 'tools/call':
        try:
            result = execute(connection,params.get('name'),params.get('arguments',{}))
        except (ValueError,OSError,KeyError,TypeError):
            result = {'ok':False,'error':{'code':'LOCAL_CONNECTION_OR_ARGUMENT_ERROR','message':'操作未完成。先核对参数；若本地预览已关闭，按 Skill 的共享配置流程启动并重新检查，不需要重新安装工具。'}}
        return {'content':[{'type':'text','text':json.dumps(result,ensure_ascii=False)}], 'structuredContent':result,
                'isError':not result.get('ok') or result.get('result',{}).get('status') in ('failed','stale')}
    raise ValueError('method_not_found')

def audit_call(path, name, started, response):
    """Opt-in local timing only: never arguments, prompts, URLs or credentials."""
    if not path or name not in {tool[0] for tool in TOOLS}:
        return
    result = response.get('structuredContent', {})
    record = {'at': time.time(), 'tool': name, 'duration_ms': round((time.monotonic()-started)*1000),
              'ok': not response.get('isError', True)}
    revision = result.get('control', {}).get('revision')
    if type(revision) is int:
        record['revision'] = revision
    try:
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        with os.fdopen(fd, 'a') as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 1024*1024
                    or info.st_mode & 0o077 or (hasattr(os, 'getuid') and info.st_uid != os.getuid())):
                raise ValueError('invalid_audit_file')
            stream.write(json.dumps(record) + '\n')
    except (OSError, ValueError):
        print('MicNow timing record unavailable; tool result is unchanged.', file=sys.stderr)

def main():
    parser=argparse.ArgumentParser()
    source=parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--connection',help='One explicitly selected live connection file.')
    source.add_argument('--session-file',help='Stable local session.json; resolves a new connection after preview restart.')
    parser.add_argument('--audit-log', help='Optional private local JSONL of tool names, timing and revisions only.')
    args=parser.parse_args()
    connection=SessionConnection(args.session_file) if args.session_file else args.connection
    initialized=False
    while True:
        raw=sys.stdin.buffer.readline(65537)
        if not raw: break
        request_id=None
        try:
            if len(raw)>65536: raise ValueError('message_too_large')
            message=json.loads(raw)
            if not isinstance(message,dict) or message.get('jsonrpc')!='2.0': raise ValueError('invalid_request')
            request_id=message.get('id')
            if 'id' not in message: continue
            if not initialized and message.get('method')!='initialize': raise ValueError('not_initialized')
            started=time.monotonic()
            result=handle(message,connection)
            if message['method']=='tools/call':
                audit_call(args.audit_log, message.get('params',{}).get('name'), started, result)
            if message['method']=='initialize': initialized=True
            response={'jsonrpc':'2.0','id':request_id,'result':result}
        except (ValueError,TypeError):
            response={'jsonrpc':'2.0','id':request_id,'error':{'code':-32600,'message':'Invalid request or unavailable method'}}
        print(json.dumps(response,ensure_ascii=False),flush=True)

if __name__=='__main__': main()
