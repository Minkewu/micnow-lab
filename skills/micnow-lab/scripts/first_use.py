"""Mac first use. A browser is optional. No firmware writes or simulated results."""
import argparse
import contextlib
import datetime
import http.client
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

from control_client import call
from control_mcp import SessionConnection
from host_inspection import HostInspection
from receiver19 import probe

SHARED = Path('local-data/agent-control-2026-11-27/session.json')
PRIVATE = Path('Library/Application Support/MicNow/Agent')


class Blocked(Exception):
    pass


def active_input():
    # Keep optional OS metadata checks bounded and independent of device access.
    try:
        item = subprocess.run([sys.executable, '-B', str(Path(__file__).with_name('typeless_route.py'))],
                              text=True, capture_output=True, timeout=4, check=True).stdout.strip()
        if item in ('idle', 'ambiguous', 'other', 'USBAudio1.0'):
            return item
    except (OSError, subprocess.SubprocessError):
        pass
    return 'unavailable'


def narrow_host():
    info = HostInspection().inspect()
    cfg = info.get('settings', {})
    mic = cfg.get('saved_microphone') or {}
    label = mic.get('label') or ''
    return {'version': info['software'].get('version'),
            'settings': cfg.get('status'), 'dictation': cfg.get('shortcuts', []),
            'saved_input': ('USBAudio1.0' if label == 'USBAudio1.0' else
                            'auto' if label.startswith('Auto-detect') else
                            'other' if label else 'unknown'),
            'shortcut_unambiguous': (len(cfg.get('shortcuts', [])) == 1 and
                                     'unrecognized_shortcut' not in info.get('notes', [])),
            'active_input': 'not_requested'}


def checked(response):
    if not response.get('ok'):
        raise Blocked(response.get('error', {}).get('code','service_error'))
    c = response['control']
    if (c.get('mode') != 'local-plan' or c.get('simulation') is not False
            or c.get('hardware_written') is not False or c.get('schema') != 'micnow-control/1'):
        raise Blocked('not_local_plan')
    return c


def shared_service(pointer):
    resolver = SessionConnection(pointer)
    file = resolver()
    # Never send the local-plan workflow to an old simulation.
    if (json.loads(pointer.read_text()).get('mode') != 'local-plan'
            or json.loads(Path(file).read_text()).get('mode') != 'local-plan'):
        raise Blocked('not_local_plan')
    def request(op, args):
        if resolver() != file:
            raise Blocked('session_changed')
        return checked(call(file,op,args))
    return request


def private_service(folder, shortcut, voice=None):
    def request(op, args):
        data = {'folder':str(folder),'op':op,'args':args,'shortcut':shortcut,'voice':voice}
        proc = subprocess.run(['node',str(Path(__file__).with_name('standalone.mjs'))],
                              input=json.dumps(data),text=True,capture_output=True,timeout=10,
                              env={k:os.environ[k] for k in ('PATH','HOME','TMPDIR','LANG') if k in os.environ})
        if proc.returncode:
            raise Blocked('node_unavailable')
        return checked(json.loads(proc.stdout))
    return request


@contextlib.contextmanager
def locked(folder):
    import fcntl
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (folder.resolve()!=folder or folder.stat().st_uid!=os.getuid()
            or folder.stat().st_mode & 0o077):
        raise Blocked('private_folder_required')
    fd = os.open(folder/'.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Blocked('invalid_lock')
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def summary(state):
    doc = state['document']
    out = {'revision':state['revision'],'initialized':bool(doc),
           'dashboard_synchronized':state['dashboard']['synchronized']}
    if doc:
        profile = doc['context']['profile_id']
        out.update(profile=profile,speak=doc['speak'],
                   skills=[v['id'] for v in doc['catalog'] if v['id'] in doc['library'] and v['status']=='ready'],
                   keys={k:(v.get('skill') or {}).get('id') or v.get('label') or v['action']
                         for k,v in doc['profiles'][profile]['keys'].items()})
    return out


def configure(request, source, op, args):
    args = dict(args)
    before = request('status', {})
    if op=='status' or (op=='setup' and before['initialized']):
        return dict(summary(before), source=source, result='preserved' if op=='setup' else 'read')
    if source=='shared' and not before['initialized']:
        raise Blocked('shared_plan_uninitialized')
    if op!='setup':
        if not before['initialized']:
            raise Blocked('setup_required')
        if args.get('expected_revision')!=before['revision']:
            raise Blocked('REVISION_CONFLICT')
        if before['dashboard']['editing']:
            raise Blocked('WEB_EDIT_IN_PROGRESS')
        if op=='bind' and args.get('key') not in ('k2','k3'):
            raise Blocked('PROTECTED_KEY')
        if op=='undo':
            change_id = args.pop('change_id', None)
            last = before.get('last_result') or {}
            if (not change_id or last.get('change_id') != change_id or last.get('restored')
                    or last.get('key') not in ('k2','k3') or not before.get('can_undo')):
                raise Blocked('CHANGE_NOT_CURRENT')
    result = request(op,args)
    after = request('status',{})
    if result['document'] != after['document'] or result['revision'] != after['revision']:
        raise Blocked('readback_conflict_do_not_retry')
    if op=='setup':
        if not after['document'] or after['revision']!=1:
            raise Blocked('setup_not_verified')
    else:
        old, new = before['document'], after['document']
        changed = old!=new
        if op=='bind':
            k=args['key']
            profile=old['context']['profile_id']
            key = new['profiles'][profile]['keys'][k]
            if key.get('action')!='skill' or key.get('skill',{}).get('id')!=args['skill_id'] or key.get('enabled') is False:
                raise Blocked('bind_not_verified')
        else:
            change=after['last_result'] or {}
            k,profile=change.get('key'),change.get('profile_id')
            if (not changed or not change.get('restored') or k not in ('k2','k3')
                    or new['profiles'][profile]['keys'][k]!=change.get('after')):
                raise Blocked('undo_not_verified')
        old['profiles'][profile]['keys'][k]=new['profiles'][profile]['keys'][k]
        if old!=new or after['revision']!=before['revision']+int(changed):
            raise Blocked('unexpected_change_do_not_retry')
    verified = after['revision'] != before['revision']
    receipt = dict(summary(after), source=source,
                   result='verified_local' if verified else 'unchanged')
    if verified and op=='bind':
        last = after.get('last_result') or {}
        if (not last.get('change_id') or last.get('key')!=k or last.get('profile_id')!=profile
                or last.get('after')!=key or last.get('restored')):
            raise Blocked('change_not_verified_do_not_retry')
        receipt['change_id'] = last['change_id']
    return receipt


def plan(op, args, session, shortcut):
    if session:
        return configure(shared_service(session),'shared',op,args)
    if sys.platform != 'darwin':
        raise Blocked('standalone_macos_only')
    folder = Path.home()/PRIVATE
    if not folder.exists() and op!='setup':
        raise Blocked('setup_required')
    with locked(folder):
        return configure(private_service(folder,shortcut),'standalone',op,args)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--session-file',type=Path)
    p.add_argument('--probe',action='store_true',help='Read device identity and table 0 once; no SET/SAVE.')
    actions=p.add_mutually_exclusive_group()
    actions.add_argument('--setup',action='store_true',help='Initialize a missing local plan, preserve an existing plan.')
    actions.add_argument('--bind',nargs=2,metavar=('KEY','SKILL'))
    actions.add_argument('--undo',action='store_true')
    p.add_argument('--expected-revision',type=int)
    p.add_argument('--change-id', help='Use the ID from the successful bind receipt for undo.')
    a=p.parse_args()
    op='setup' if a.setup else 'bind' if a.bind else 'undo' if a.undo else 'status'
    args={}
    if op=='undo':
        if not a.change_id:
            p.error('undo requires the --change-id from a verified bind')
        args['change_id']=a.change_id
    elif a.change_id:
        p.error('--change-id only applies to undo')
    if op in ('bind','undo'):
        if a.expected_revision is None or a.expected_revision<0:
            p.error('inspect first and provide --expected-revision')
        args['expected_revision']=a.expected_revision
    if a.bind:
        if a.bind[0] not in ('k2','k3'):
            p.error('only k2 and k3 can be bound')
        args.update(key=a.bind[0],skill_id=a.bind[1])
    out={'simulation':False,'hardware_written':False,'typeless_written':False,
         'observed_at':datetime.datetime.now().astimezone().isoformat(timespec='seconds')}
    out['typeless']=narrow_host()
    if a.probe:
        out['typeless']['active_input']=active_input()
        out['hardware']=probe()
    else:
        out['hardware']={'status':'not_requested'}
    shortcuts=out['typeless']['dictation']
    shortcut=shortcuts[0] if out['typeless']['shortcut_unambiguous'] else ''
    session=a.session_file
    if session is None:
        # Only this project's documented stable pointer, never another chat's data.
        candidate=Path.cwd()/SHARED
        if candidate.exists() or candidate.is_symlink():
            session=candidate
    try:
        out['plan']=plan(op,args,session,shortcut)
    except Blocked as e:
        out['plan']={'error':str(e)}
    except (ValueError,OSError,KeyError,TypeError,AttributeError,subprocess.SubprocessError,http.client.HTTPException):
        out['plan']={'error':'shared_unavailable' if session else 'local_unavailable'}
    out['speak_shortcut_matches']=None
    speak=out['plan'].get('speak')
    if speak and speak.get('toolId')=='typeless' and shortcuts:
        out['speak_shortcut_matches']=speak.get('shortcut') in shortcuts
    out['ok']='error' not in out['plan'] and (not a.probe or out['hardware']['status']=='read_verified')
    print(json.dumps(out,ensure_ascii=False,indent=2))
    return 0 if out['ok'] else 1


if __name__=='__main__':
    sys.exit(main())
