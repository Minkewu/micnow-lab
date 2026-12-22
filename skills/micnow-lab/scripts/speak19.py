"""Mac / 1.9.0 / Dongle. Scoped SW4 verification and Right Option alignment."""
import argparse
from contextlib import contextmanager
import datetime
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import first_use
import receiver19 as hw
from receiver19 import Stop

ORIGINAL = ['00 2A', '01 28', '09 00', '00 28']
TARGET = ['40 00', *ORIGINAL[1:]]
SUB = bytes([1,0,0,0])
OFF = bytes(4)


def check(ok, error):
    if not ok:
        raise Stop(error)


def host():
    info = first_use.narrow_host()
    check(info['shortcut_unambiguous'] and info['dictation']==['RightOption'], 'typeless_shortcut_mismatch')
    session = Path.cwd()/first_use.SHARED
    state = first_use.plan('status',{},session if session.exists() or session.is_symlink() else None,'')
    check(state.get('speak')=={'enabled':True,'toolId':'typeless','shortcut':'RightOption','mode':'toggle'},
          'speak_plan_mismatch')
    return dict(revision=state['revision'],profile=state['profile'],speak=state['speak'],
                typeless=info['version'],saved_input=info['saved_input'])


class Board:
    def __init__(self, ask):
        self.ask = ask
        self.peer = self.caps = None
        self.uptime = -1

    def query(self,dst,cmd,data=b''):
        reply = self.ask(dst,cmd,data)
        if (dst,cmd) == (0,0x33):
            check(reply[0]==1,'link_not_ready')
            if self.peer is None:
                self.peer = reply[3:9]
            check(self.peer==reply[3:9] and self.peer not in (bytes(6),b'\xff'*6),'peer_changed')
        if (dst,cmd)==(1,3):
            if self.caps is None:
                self.caps = reply
            check(reply==self.caps,'capabilities_changed')
        if (dst,cmd)==(1,1):
            uptime=int.from_bytes(reply[1:],'little')
            check(reply[0]==25 and uptime>=self.uptime,'tx_restarted')
            self.uptime=uptime
        return reply

    def read(self,expected=None):
        state=hw.snapshot('dongle',self.query)
        check(state['tx']=='1.1.0' and state['receiver']=='0.2.1','wrong_build')
        table=state['table0']
        check(table in (ORIGINAL,TARGET),'unrecognized_key_table')
        if expected is not None:
            check(table==expected,'table_changed')
        return state

    def session(self):
        if self.caps[14] & 4 == 0:
            return 'unsupported'
        data=self.query(1,0xD3)
        check(data[0] <= 2 and not data[1] and bool(any(data[2:]))==(data[0]==1),'bad_session')
        return ('idle','active','unknown')[data[0]]

    def subscribe(self,mask):
        check(self.caps[1]&8 and self.caps[3]&1,'no_key_events')
        check(self.query(1,4,mask)==mask,'subscription_unverified')

    def heartbeat(self):
        self.query(1,1)
        self.query(0,0x33)

    def set_shadow(self,table):
        check(table in (TARGET,ORIGINAL),'unsupported_target')
        data = bytes([0,0])+bytes.fromhex(table[0])
        check(self.query(1,0x52,data)==data,'write_echo_mismatch')
        self.read(table)


def classify(data):
    if len(data)!=10 or data[:2]!=b'\x02\x06' or data[3] or any(data[5:]):
        return 'other_report'
    return {(0,0):'release',(0,42):'backspace',(64,0):'right_option'}.get((data[2],data[4]),'other_key')


@contextmanager
def link(report,mode,callback):
    kind,path=hw.endpoint()
    check(kind=='dongle','dongle_only')
    with hw.port(kind,path) as fd:
        board=Board(hw.exchange(fd,True,mode=mode,on_event=callback))
        report['before']=board.read()
        report['session_before']=board.session()
        report['caps']={str(i):board.caps[i+1] for i in (0,2,4,5,13)}
        check(report['session_before'] in ('idle','unsupported'),'session_not_idle')
        board.subscribe(SUB)
        report['subscription']='active'
        try:
            yield board
        finally:
            try:
                board.subscribe(OFF)
                report['subscription']='cleared'
            except (Stop,OSError):
                report['subscription']='clear_unconfirmed'


class Pad:
    def __init__(self,proc):
        self.proc=proc
        self.entries=[]
        self.buf=b''
        os.set_blocking(proc.stdout.fileno(),False)

    def send(self,word):
        if self.proc.poll() is None:
            self.proc.stdin.write((word+'\n').encode())
            self.proc.stdin.flush()

    def drain(self):
        while True:
            try:
                data=os.read(self.proc.stdout.fileno(),2048)
            except BlockingIOError:
                break
            if not data:
                raise Stop('pad_closed')
            self.buf+=data
            while b'\n' in self.buf:
                line,self.buf=self.buf.split(b'\n',1)
                word=line.decode('ascii')
                check(word!='cancel','cancelled')
                self.entries.append(word)
        return self.entries


@contextmanager
def testpad(action):
    if action=='check':
        yield None
        return
    with tempfile.TemporaryDirectory(prefix='micnow-sw4-') as tmp:
        exe=Path(tmp)/'MicNow-Speak-Check'
        source='front_pad.swift' if action in ('front_abc','front_usb') else 'speak_pad.swift'
        subprocess.run(['/usr/bin/swiftc',str(Path(__file__).with_name(source)),'-o',str(exe)],
                       check=True,timeout=60,capture_output=True)
        subprocess.run([str(exe),'--self-test'],timeout=5,check=True,capture_output=True)
        args=[str(exe)]+(['--usb'] if action in ('front_usb','speak_usb') else [])
        with subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as proc:
            try:
                pad=Pad(proc)
                for _ in range(100):
                    # An inert start screen may wait in the background. The saved
                    # trial checks foreground focus at the user's click instead.
                    if 'ready' in pad.drain() and (action=='saved_wait' or 'focused' in pad.entries):
                        break
                    time.sleep(.05)
                else:
                    raise Stop('pad_not_focused')
                yield pad
            finally:
                if proc.poll() is None:
                    try:
                        pad.send('quit')
                        proc.wait(2)
                    except (BrokenPipeError,subprocess.TimeoutExpired):
                        proc.terminate()


def checkpoint(path,report):
    check(path is not None,'missing_checkpoint')
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as f:
        json.dump({'time':report['observed_at'],'before':report['before'],'target':TARGET,
                   'speak':'SW4','index':0,'scope':'pre_write_snapshot_only'},f,indent=2)
        f.flush()
        os.fsync(f.fileno())


def known_route(route):
    # An open Core Audio client can persist between dictations.
    return route in ('idle','USBAudio1.0')


def trial(board,pad,events,report):
    # No audio capture, global keyboard hooks or dictated content.
    check(not events,'unsolicited_activity')
    check(not set(pad.drain()).intersection({'prefix_changed','backspace','inserted','option_down','option_up'}),
          'test_input_not_empty')
    start=time.monotonic()
    pad.send('go')
    print('READY: speak pad',file=sys.stderr,flush=True)
    first=None
    talking=False
    routes=[]
    seen=[]
    report['input_during']=routes
    report['session_during']=seen
    report['reports']=events
    while time.monotonic()-start<135:
        board.heartbeat()
        entries=pad.drain()
        route=first_use.active_input()
        if not routes or routes[-1]!=route:
            routes.append(route)
        state=board.session()
        if not seen or seen[-1]!=state:
            seen.append(state)
        report['text_inserted']='inserted' in entries
        report['prefix_intact']='prefix_changed' not in entries and 'backspace' not in entries
        report['mac_option_seen']='option_down' in entries
        check(len(events)<=48,'report_overflow')
        if first is None and (events or report['mac_option_seen'] or not report['prefix_intact']):
            first=time.monotonic()
        if first is not None:
            if not talking and ('right_option' in events or state=='active'):
                talking=True
                pad.send('speaking')
            if report['text_inserted'] or not report['prefix_intact'] or time.monotonic()-first>32:
                break
        time.sleep(.32)
    pad.send('verify')
    for _ in range(3):
        board.heartbeat()
        time.sleep(.3)
    entries=pad.drain()
    report['text_inserted']='inserted' in entries
    report['prefix_intact']='prefix_changed' not in entries and 'backspace' not in entries
    report['air_key_verified']=('right_option' in events and not set(events)-{'right_option','release'})
    report['input_after']=first_use.active_input()
    report['session_after']=board.session()
    check(first is not None,'no_physical_input')
    check(report['prefix_intact'],'prefix_changed')
    check(report['air_key_verified'],'wire_key_not_verified')
    check(report['text_inserted'],'no_insertion')
    check('USBAudio1.0' in routes and not set(routes)-{'idle','USBAudio1.0'},'input_route_unverified')
    check(known_route(report['input_after']) and report['session_after']=='idle','end_not_verified')


def align(board,report,action,events,path,validate):
    before=report['before']['table0']
    change=(action=='apply' and before!=TARGET)
    check(report['host']['saved_input']=='USBAudio1.0' and known_route(report['input_before']),'input_not_ready')
    check(report['session_before']=='idle','session_not_idle')
    check(host()==report['host'],'settings_changed')
    board.read(before)
    check(not events,'unexpected_input')
    if change:
        check(before==ORIGINAL,'unknown_before')
        checkpoint(path,report)
    try:
        if change:
            check(board.session()=='idle' and known_route(first_use.active_input()),'session_not_idle')
            board.heartbeat()
            check(not events,'unexpected_input')
            report['ram_write']='pending'
            board.set_shadow(TARGET)
            report['ram_write']='verified'
        validate()
        check(host()==report['host'],'settings_changed')
        check(board.session()=='idle' and known_route(first_use.active_input()),'session_not_idle')
        expected=TARGET if change else before
        board.read(expected)
        if change:
            check(not set(events)-{'right_option','release'} and 'right_option' in events,'unexpected_input')
            # SAVE writes all four keys. No retry or compensating SAVE after an uncertain outcome.
            report['save']='unknown'
            check(board.query(1,0x53)==b'','save_ack_mismatch')
            report['save']='acknowledged'
        report['after']=board.read(expected)
        report['result']=('saved_and_read_back' if change else
                          'already_aligned' if before==TARGET else 'observed_only')
    finally:
        if change and report['ram_write']!='none' and report['save']=='none':
            report['recovery']='unknown'
            try:
                state=board.read()
                if state['table0']==TARGET:
                    check(board.session()=='idle','recovery_not_idle')
                    board.set_shadow(ORIGINAL)
                report['after']=board.read(ORIGINAL)
                report['recovery']='original_ram_verified'
            except (OSError,Stop):
                report['recovery']='uncertain_do_not_save'


def verify_reboot(report,path,receipt):
    """Separate, one-shot retention check. Never write a key or save in this mode."""
    check(path and receipt,'missing_evidence')
    saved=json.loads(receipt.read_text())
    backup=json.loads(path.read_text())
    check(saved.get('action')=='apply' and saved.get('ok') is True and saved.get('simulation') is False
          and saved.get('save')=='acknowledged' and saved.get('result')=='saved_and_read_back'
          and saved.get('air_key_verified') and saved.get('text_inserted') and saved.get('prefix_intact')
          and saved['before']==backup['before'] and backup['target']==TARGET
          and saved['before']['table0']==ORIGINAL and saved['after']['table0']==TARGET
          and saved['observed_at']==backup['time'],'unverified_save')
    age=time.time()-datetime.datetime.fromisoformat(saved['observed_at']).timestamp()
    check(0<=age<1200,'expired_receipt')
    check(host()==saved['host'],'settings_changed')
    kind,device=hw.endpoint()
    check(kind=='dongle','dongle_only')
    check(first_use.active_input()=='idle','mic_in_use')
    with hw.port(kind,device) as fd:
        events=[]
        before=Board(hw.exchange(fd,True,mode='speak_retention',on_event=events.append))
        report['before']=before.read(TARGET)
        check(report['before']==saved['after'] and before.caps[1]&16,'reboot_not_supported')
        check(before.session()=='idle' and before.uptime>60,'busy_or_recent_boot')
        before.heartbeat()
        check(not events and first_use.active_input()=='idle','mic_in_use')
        report['uptime_before']=before.uptime
        marker=path.with_suffix('.reboot-once')
        with marker.open('x') as f:
            f.write(report['observed_at'])
            f.flush()
            os.fsync(f.fileno())
        report['reboot']='unknown'
        try:
            check(before.query(1,5)==b'','bad_reboot_ack')
            report['reboot']='acknowledged'
        except Stop as err:
            if not str(err).startswith('timeout_'):
                raise
        # New protocol session, same physical receiver port. No replay of REBOOT.
        time.sleep(2.5)
        after=Board(hw.exchange(fd,True,mode='speak_check'))
        after.peer=before.peer
        after.caps=before.caps
        for attempt in range(10):
            try:
                after.heartbeat()
                break
            except Stop as err:
                if str(err) not in ('link_not_ready','timeout_tx_01') or attempt==9:
                    raise
                time.sleep(.6)
        report['uptime_after']=after.uptime
        check(after.uptime<before.uptime,'reboot_not_observed')
        after.read()
        after.subscribe(SUB)
        report['subscription']='active'
        try:
            report['after']=after.read()
            check(report['after']==saved['after'],'table_changed_after_reboot')
        finally:
            after.subscribe(OFF)
            report['subscription']='cleared'
        report['result']='soft_reboot_verified'


def run(report,action,path=None):
    report['host']=host()
    events=[]
    def received(data):
        if len(events)<50:
            events.append(classify(data))
    with testpad(action) as pad:
        report['input_before']=first_use.active_input()
        with link(report,'speak_apply' if action=='apply' else 'speak_check',received) as board:
            if action=='check':
                board.heartbeat()
                report['after']=board.read(report['before']['table0'])
                report['idle_reports']=len(events)
                report['result']='preflight_passed'
            else:
                align(board,report,action,events,path,lambda: trial(board,pad,events,report))
        check(report['subscription']=='cleared','unsubscribe_failed')
        if pad:
            pad.send('done')
            time.sleep(1)


TEMP_SHIFT = ['20 00', *TARGET[1:]]


def compare_code(data):
    if data==bytes([2,6,32,0,0,0,0,0,0,0]):
        return 'right_shift'
    return classify(data)


def compare_result(events):
    if not events or events[-1]!='release':
        return 'no_complete_report'
    pressed=set(events)-{'release'}
    if pressed=={'right_shift'}:
        return 'followed_temporary_key'
    if pressed=={'right_option'}:
        return 'still_right_option'
    return 'other_or_mixed'


def compare_trial(board,pad,events,report):
    check(not events and 'cancel' not in pad.drain(),'unexpected_input')
    pad.send('compare')
    print('READY: SW4 comparison',file=sys.stderr,flush=True)
    start=time.monotonic()
    first=None
    routes=[]
    report['input_observed']=routes
    while time.monotonic()-start<310:
        board.heartbeat()
        pad.drain()
        if events and first is None:
            first=time.monotonic()
            pad.send('received')
        check(len(events)<32,'unexpected_input')
        if first is not None:
            route=first_use.active_input()
            if not routes or routes[-1]!=route:
                routes.append(route)
            elapsed=time.monotonic()-first
            if elapsed>14 or (events[-1]=='release' and elapsed>2 and
                    (events.count('release')>=2 or 'right_option' not in events)):
                break
        time.sleep(.45)
    board.heartbeat()
    report['mac_modifiers']=[e for e in pad.drain() if e in ('shift_up','shift_down','option_down','option_up')]
    pad.send('restoring')


def compare(board,report,events,path,exercise):
    # link() has already read the version, capabilities and wireless identity.
    before=report['before']
    check(before['table0']==TARGET and report['session_before']=='idle','incorrect_start_state')
    check(report['host']==host() and known_route(report['input_before']),'host_changed')
    board.read(TARGET)
    check(board.session()=='idle' and not events,'unexpected_input')
    checkpoint(path,report)
    report['reports']=events
    report['restore']='pending'
    try:
        data=bytes([0,0,32,0])
        report['ram_write']='pending'
        check(board.query(1,0x52,data)==data,'write_echo_mismatch')
        temp=dict(before,table0=TEMP_SHIFT)
        report['temporary']=hw.snapshot('dongle',board.query)
        check(report['temporary']==temp,'temporary_key_not_verified')
        report['ram_write']='verified'
        check(not events,'unexpected_input')
        exercise()
    finally:
        # Includes cancellation, no press, window closed and malformed key reports.
        # The on-device saved configuration is deliberately never modified.
        current=hw.snapshot('dongle',board.query)
        report['at_end_of_trial']=current
        if current==dict(before,table0=TEMP_SHIFT):
            board.set_shadow(TARGET)
        else:
            check(current==before,'conflict_do_not_overwrite')
        report['after']=board.read(TARGET)
        check(report['after']==before,'restore_mismatch')
        report['restore']='original_verified'
    check(current['table0']==TEMP_SHIFT,'temporary_key_lost')
    report['result']=compare_result(events)
    check(report['result'] in ('followed_temporary_key','still_right_option'),'inconclusive_reports')


def run_compare(report,path,ready=False):
    report['host']=host()
    events=[]
    def received(data):
        if len(events)<36:
            events.append(compare_code(data))
    with testpad('compare') as pad:
        # Don't take the serial port or modify RAM while waiting for a person.
        if not ready:
            pad.send('wait')
            print('WAITING: original key unchanged',file=sys.stderr,flush=True)
            start=time.monotonic()
            while 'begin' not in pad.drain():
                check(time.monotonic()-start<900,'not_started')
                time.sleep(.2)
        check(host()==report['host'],'host_changed_while_waiting')
        report['input_before']=first_use.active_input()
        with link(report,'speak_compare',received) as board:
            compare(board,report,events,path,lambda:compare_trial(board,pad,events,report))
        check(report['subscription']=='cleared','unsubscribe_failed')
        check(report['result']==compare_result(events),'late_event')
        pad.send('done')
        time.sleep(.8)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['check','observe','apply','verify-reboot','compare'])
    p.add_argument('--checkpoint',type=Path)
    p.add_argument('--receipt',type=Path)
    p.add_argument('--ready',action='store_true',help='Compare immediately if user already waiting.')
    opts=p.parse_args()
    if opts.action in ('apply','compare') and not opts.checkpoint:
        p.error('use a new private --checkpoint file')
    report={'observed_at':datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
            'action':opts.action,'simulation':False,'ram_write':'none','save':'none'}
    try:
        if opts.action=='compare':
            run_compare(report,opts.checkpoint,opts.ready)
        elif opts.action=='verify-reboot':
            verify_reboot(report,opts.checkpoint,opts.receipt)
        else:
            run(report,opts.action,opts.checkpoint)
        report['ok']=True
    except (Stop,first_use.Blocked) as e:
        report.update(ok=False,error=str(e))
    except (OSError,ValueError,KeyError,http.client.HTTPException,subprocess.SubprocessError) as e:
        report.update(ok=False,error=type(e).__name__,errno=getattr(e,'errno',None))
    print(json.dumps(report,ensure_ascii=False,indent=2),flush=True)
    return int(not report['ok'])


if __name__=='__main__':
    sys.exit(main())
