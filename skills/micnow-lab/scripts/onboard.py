"""Mac one-request setup. All Agent hosts call this same entry point."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import audio_inputs
import first_plan
import mic_preference
import receiver19
from voice_apps import APPS, choices, choose, input_id, require

HOSTS=('codex','claude-code','claude','workbuddy','local')
ERRORS=(OSError,RuntimeError,ValueError,TypeError,KeyError,IndexError,AttributeError,
        subprocess.SubprocessError,first_plan.legacy.Blocked,receiver19.Stop)


def probe():
    # Do not open the direct USB serial port on the Dongle onboarding path.
    try:
        transport,path=receiver19.endpoint()
        if transport!='dongle':
            return dict(status='expected_dongle',transport=transport)
        with receiver19.port(transport,path) as fd:
            def exchange(dst,cmd,payload=b''):
                reply=ask(dst,cmd,payload)
                if dst==0 and cmd==0x33:
                    peer.append(reply[3:9])
                return reply
            ask=receiver19.exchange(fd,True)
            peer=[]
            hw=receiver19.snapshot(transport,exchange)
            # Keep private identifiers only in memory, never in a report.
            return dict(hw,_identity=(path,peer[0]))
    except receiver19.Stop as e:
        if str(e)=='link_not_ready':
            return dict(status='link_not_ready',transport='dongle')
        return dict(status=str(e))
    except PermissionError:
        return dict(status='permission_denied')
    except (OSError,subprocess.SubprocessError):
        return dict(status='transport_unavailable')


def public_device(state):
    return {k:state[k] for k in ('status','protocol','transport','receiver','tx','profile') if k in state}


def initial_probe(wait):
    state=probe()
    if wait:
        for delay in (1,2):
            if state['status'] not in ('no_device','link_not_ready','port_busy'):
                break
            time.sleep(delay)
            state=probe()
    return state


def login_home(home):
    # A redirected HOME cannot own the desktop app. Never switch to the login
    # directory or read preferences there when a host provides another home.
    import pwd
    return home==Path(pwd.getpwuid(os.getuid()).pw_dir)


def next_action(result):
    pending=result['pending']
    if not pending:
        return 'done' if result['stage']=='voice_verified' else 'ready_for_trial'
    if 'permission_denied' in pending:
        return 'request_local_access'
    if 'existing_plan_unavailable' in pending:
        return 'check_original_plan'
    if result.get('device',{}).get('status')!='read_verified':
        return 'check_connection' if 'device' in result else 'review'
    if 'choose_input' in pending:
        return 'choose_input'
    if 'input_busy_or_unknown' in pending:
        return 'wait_for_idle'
    if 'confirm_voice_shortcut_and_mode' in pending:
        return 'inspect_selected_app'
    if pending==['local_plan_pending']:
        return 'apply'
    return 'review'


def setup(args,home=None):
    result=configure(args,home)
    result['next_action']=next_action(result)
    return result


def configure(args,home):
    home=home or Path.home()
    out=dict(schema='micnow-onboarding/1',agent=args.agent,device_write=False,
             physical_keys='unverified',dictation='untested',audio_action='unchanged',
             mode='apply' if args.apply else 'inspect',pending=[],stage='blocked')
    pending=out['pending']
    try:
        session=first_plan.pointer(args.session_file)
        if session is None and args.agent=='workbuddy':
            session=first_plan.workbuddy_session(home)
    except ERRORS:
        pending.append('existing_plan_unavailable')
        return out
    state=initial_probe(args.prepare_app)
    out['device']=public_device(state)
    ready=state['status']=='read_verified'
    if not ready:
        pending.append(state['status'])
    try:
        plan=first_plan.profile(home,session)
    except ERRORS:
        pending.append('existing_plan_unavailable')
        return out
    found={key:ver for key,a in APPS.items() if (ver:=a.info(home))}
    out['installed_inputs']=sorted(found)
    existing=(plan or {}).get('speak') or {}
    key=choose(args.input,existing.get('toolId'),found)
    if key is None:
        if not existing and len(found)>1:
            out['choices']=choices(found)
        pending.append('saved_tool_unavailable' if existing else
                       'choose_input' if found else 'input_missing')
    else:
        app=APPS[key]
        obs=(args.shortcut,args.mode) if args.shortcut else None
        report=app.detect(home,found.get(key),obs)
        # A first launch may create missing preferences. Only launch a known,
        # chosen app, once. Never replace an unreadable or malformed file.
        if (args.prepare_app and not args.protect_app and ready and key in found and app.filename
                and report['source']=='settings_unavailable' and not obs
                and (not existing or existing.get('toolId')==key)
                and missing_settings(app.settings(home))):
            audio=audio_inputs.read(app.clients)
            if audio['unique_receiver'] and audio['active']=='no_client' and audio['default']!='unknown':
                controller=mic_preference.Lifecycle(app)
                if not controller.running() and app.info(home)==found[key] and probe()==state:
                    controller.start()
                    out['app_started']=True
                    for _ in range(12):
                        report=app.detect(home,app.info(home),obs)
                        if report['source']=='preferences':
                            break
                        time.sleep(.25)
                    require(app.info(home)==found[key] and probe()==state,'startup_changed')
        out['input']=report
        if key not in found:
            pending.append('input_missing')
        elif not report['shortcut'] or not report['mode']:
            pending.append('confirm_voice_shortcut_and_mode')
        else:
            speak=dict(toolId=key,shortcut=report['shortcut'],mode=report['mode'],enabled=True)
            if plan is None and ready and args.apply and not args.use_once:
                plan=first_plan.profile(home,session,create=speak)
            if args.use_once and (not plan or plan['speak']!=speak):
                out['session_speak']=speak
            elif plan and plan['speak']!=speak:
                pending.append('existing_speak_conflict')
    if plan:
        out['plan']={k:plan[k] for k in ('result','source','revision','keys','speak','profile')}
    elif 'session_speak' not in out:
        pending.append('local_plan_pending')
    if key is None or key not in found:
        return out
    audio=audio_inputs.read(app.clients)
    if args.prepare_app and ready and audio['active'] in ('builtin','dongle','other','usb'):
        for _ in range(6):
            time.sleep(.5)
            updated=audio_inputs.read(app.clients)
            if updated['default']!=audio['default'] or not updated['unique_receiver']:
                pending.append('settings_changed')
                break
            audio=updated
            if audio['active'] in ('idle','no_client'):
                break
    out['audio']=audio
    if not audio['unique_receiver']:
        pending.append('receiver_input_not_unique')
    if audio['active'] not in ('idle','no_client'):
        pending.append('input_busy_or_unknown')
    if audio['default']=='unknown':
        pending.append('system_input_unknown')

    def guard(running,rollback=False):
        route=audio_inputs.read(app.clients)
        require(route['active']=='idle' or (not running and route['active']=='no_client'),'app_busy')
        if rollback:
            return
        require(route['unique_receiver'] and route['default']==audio['default'],'route_changed')
        require(probe()==state,'device_changed')
        current=first_plan.profile(home,session)
        require((current or {}).get('revision')==(plan or {}).get('revision'),'plan_changed')

    if report['preference']!='matched':
        if not pending and args.apply and report['can_select']:
            if args.protect_app:
                pending.append('application_protected')
                return out
            try:
                action=mic_preference.select(app,home,report,guard)
                out['audio_action']=action
                report=app.detect(home,app.info(home),obs)
                out['input']=report
                out['audio']=audio_inputs.read(app.clients)
                if (not out['audio']['unique_receiver'] or out['audio']['default']!=audio['default']
                        or report['shortcut']!=speak['shortcut'] or report['mode']!=speak['mode']):
                    pending.append('settings_changed')
                if action not in ('selected_readback','saved_while_closed'):
                    pending.append('check_audio_selection')
            except ERRORS:
                pending.append('inspect_audio_before_retry')
                out['audio_action']='needs_review'
        if report['preference']!='matched':
            if obs and report['source']=='explicit_observation' and args.trial and not app.filename:
                out['audio_action']='observe_only'
            else:
                pending.append('confirm_application_input')
    if not pending:
        if (out['audio']['active']=='no_client' and (args.trial or args.prepare_app)
                and app.filename and not args.protect_app and not out.get('app_started')):
            # Start only a verified installed app for the requested test, never force-quit it.
            controller=mic_preference.Lifecycle(app)
            if not controller.running() and app.info(home)==found[key]:
                guard(False)
                controller.start()
            for _ in range(12):
                out['audio']=audio_inputs.read(app.clients)
                if out['audio']['active']!='no_client':
                    break
                time.sleep(.25)
            refreshed=app.detect(home,app.info(home),obs)
            if (refreshed['version']!=report['version'] or refreshed['preference']!='matched'
                    or refreshed['shortcut']!=report['shortcut'] or refreshed['mode']!=report['mode']
                    or not out['audio']['unique_receiver'] or out['audio']['default']!=audio['default']):
                out['input']=refreshed
                pending.append('settings_changed')
                return out
        if out['audio']['active'] not in ('idle','no_client'):
            pending.append('input_busy_or_unknown')
            return out
        if out['audio']['active']=='no_client':
            out['pending'].append('open_input_app')
            return out
        out['stage']='awaiting_voice_test'
        # Only an explicit test may open an ephemeral foreground field.
        if args.trial:
            from voice_trial import trial
            if out['audio']['active']!='idle':
                pending.append('input_busy_or_unknown')
                out['stage']='blocked'
                return out
            guard(True)
            result=trial(app,report['mode'],audio['default'])
            out['dictation']=result
            if result['status']=='verified' and probe()==state:
                out['stage']='voice_verified'
            else:
                out['stage']='trial_incomplete'
                pending.append('review_voice_test')
    return out


def missing_settings(file):
    try:
        file.lstat()
    except FileNotFoundError:
        return True
    except OSError:
        pass
    return False


def parser():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--agent',choices=HOSTS,default='local')
    p.add_argument('--input',type=input_id,choices=['auto',*APPS],default='auto')
    p.add_argument('--shortcut',help='Confirmed shortcut, only with explicit app and mode')
    p.add_argument('--mode',choices=('hold','toggle','single'))
    p.add_argument('--session-file',type=Path)
    p.add_argument('--use-once',action='store_true',help='Use the requested voice tool without replacing the existing Speak plan')
    p.add_argument('--apply',action='store_true',help='Initialize missing local plan and match the selected app microphone')
    p.add_argument('--prepare-app',action='store_true',help='With --apply, wait briefly for readiness and open the selected app if needed')
    p.add_argument('--protect-app',action='store_true',help='Forbid application changes, launch and quit')
    p.add_argument('--trial',action='store_true',help='After successful checks, open one foreground test')
    return p


def main(argv=None):
    p=parser()
    args=p.parse_args(argv)
    if args.prepare_app and not args.apply:
        p.error('--prepare-app requires --apply')
    if args.use_once and args.input=='auto':
        p.error('--use-once requires an explicit input')
    if bool(args.shortcut)!=bool(args.mode) or (args.shortcut and args.input=='auto'):
        p.error('Use --input TOOL --shortcut KEY --mode MODE together.')
    os.umask(0o077)
    if sys.platform!='darwin':
        result={'stage':'blocked','pending':['mac_required']}
    else:
        try:
            if not login_home(Path.home()):
                args.protect_app=True
            result=setup(args)
        except ERRORS:
            result={'stage':'blocked','pending':['check_local_state_before_retry']}
    result.setdefault('next_action',next_action(result))
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 2 if result['pending'] else 0


if __name__=='__main__':
    sys.exit(main())
