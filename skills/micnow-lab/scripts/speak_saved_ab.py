"""Authorized Mac SW4 persisted A/B test. Two exact states, automatic restoration."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import secrets
import signal
import sys
import time

import receiver19 as hw
import speak19 as skill
from receiver19 import Stop
from speak19 import check, TARGET as OPTION, TEMP_SHIFT as SHIFT


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec='seconds')


def identity(token,peer):
    # A different random salt for each local test. Never store the pairing address.
    return hashlib.sha256(bytes.fromhex(token)+peer).hexdigest()


def store(path,data):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as f:
        json.dump(data,f,ensure_ascii=False,indent=2)
        f.flush()
        os.fsync(f.fileno())


class Cycle:
    def __init__(self,fd,dir,report):
        self.fd,self.dir,self.r=fd,dir,report
        self.events=[]
        self.b=None
        self.dirty=False
        self.save_started=False
        self.armed=False
        self.collecting=False

    def event(self,data):
        if len(self.events)<40:
            key=skill.compare_code(data)
            self.events.append(key)
            if self.collecting:
                # A later heartbeat can time out. Keep each classified event
                # independently, without storing raw packets or general typing.
                item={'at':now(),'report':key,'last_uptime':self.b.uptime}
                self.r.setdefault('timeline',[]).append(item)
                try:
                    store(self.dir/('key-%02d.json'%len(self.events)),item)
                except OSError:
                    self.r['timeline_storage_error']=True

    def connect(self,mode):
        old=self.b
        self.b=skill.Board(hw.exchange(self.fd,True,mode=mode,on_event=self.event))
        if old:
            self.b.peer,self.b.caps=old.peer,old.caps

    def snapshot(self,expected=None):
        state=hw.snapshot('dongle',self.b.query)
        check(state['tx']=='1.1.0' and state['receiver']=='0.2.1','firmware_mismatch')
        check(state['table0'] in (OPTION,SHIFT),'unexpected_keys')
        if expected is not None:
            check(state['table0']==expected,'wrong_table')
        check(self.b.caps[1]&16 and self.b.caps[14]&4,'missing_capability')
        return state

    def backup(self):
        state=self.snapshot(OPTION)
        self.r['before']=state
        salt=secrets.token_hex(16)
        store(self.dir/'original.json',{'observed_at':now(),'before':state,
              'restore_table':OPTION,'only_test_table':SHIFT,'salt':salt,
              'target_check':identity(salt,self.b.peer)})
        self.r['backup']=True

    def wait_idle(self,seconds):
        deadline=time.monotonic()+seconds
        while True:
            self.b.heartbeat()
            if self.b.session()=='idle' and skill.first_use.active_input()=='idle':
                return
            check(time.monotonic()<deadline,'input_busy')
            time.sleep(.7)

    def write(self,which,target,do_save):
        phase=self.r.setdefault(which,{})
        before=self.snapshot()
        current=before['table0']
        check((which=='test' and target==SHIFT and current==OPTION) or
              (which=='restore' and target==OPTION),'transition_not_allowed')
        if which=='test':
            self.wait_idle(4)
            check(not self.events and skill.host()==self.r['host'],'unexpected_activity')
        if current!=target:
            data=bytes([0,0])+bytes.fromhex(target[0])
            self.dirty=True
            phase['write']='sent'
            check(self.b.query(1,0x52,data)==data,'write_echo_mismatch')
            phase['write']='acknowledged'
        phase['shadow']=self.snapshot(target)['table0']
        if do_save:
            self.b.heartbeat()
            if which=='test':
                check(not self.events and self.b.session()=='idle','press_before_ready')
            check('save' not in phase,'duplicate_save')
            store(self.dir/(which+'-save.json'),{'at':now(),'checked':target})
            phase['save']='unknown'
            self.save_started=True
            check(self.b.query(1,0x53)==b'','bad_save_ack')
            phase['save']='acknowledged'
            phase['readback']=self.snapshot(target)['table0']

    def restart(self,which,target):
        phase=self.r[which]
        check(phase.get('save')=='acknowledged' and 'reboot' not in phase,'reboot_out_of_order')
        self.wait_idle(20 if which=='restore' else 4)
        self.snapshot(target)
        # Ensure uptime can distinguish a real reboot from a serial reopen.
        for _ in range(16):
            if self.b.uptime>=12:
                break
            time.sleep(1)
            self.b.heartbeat()
        check(self.b.uptime>=12,'uptime_too_short')
        self.wait_idle(5)
        if which=='test':
            check(not self.events,'press_before_reboot')
        phase['uptime_before']=self.b.uptime
        store(self.dir/(which+'-boot.json'),{'at':now(),'uptime':self.b.uptime})
        phase['reboot']='unconfirmed'
        try:
            check(self.b.query(1,5)==b'','reboot_ack_mismatch')
            phase['reboot']='acknowledged'
        except Stop as err:
            if str(err)!='timeout_tx_05':
                raise
        # Create a new client after reboot; a missing ACK never causes a second reboot.
        time.sleep(2.7)
        self.connect('sw4_saved_observe' if which=='test' else 'speak_check')
        self.rejoin()
        phase['uptime_after']=self.b.uptime
        check(self.b.uptime<phase['uptime_before'],'restart_not_observed')
        phase['post_boot']=self.snapshot(target)['table0']
        phase['same_peer']=True
        phase['verified_at']=now()

    def rejoin(self):
        for attempt in range(12):
            try:
                self.b.query(0,0x33)
                self.b.query(1,1)
                return
            except Stop as err:
                if str(err) not in ('link_not_ready','timeout_tx_01') or attempt==11:
                    raise
                time.sleep(.7)

    def unsubscribe(self):
        if self.armed:
            self.b.subscribe(skill.OFF)
            self.armed=False
            self.r['subscription']='cleared'

    def observe(self,pad):
        check(skill.host()==self.r['host'],'settings_changed')
        check(self.b.session()=='idle' and not self.events,'activity_before_trial')
        self.armed=True
        self.b.subscribe(skill.SUB)
        self.r['subscription']='active'
        self.r['before_press']=self.snapshot(SHIFT)['table0']
        self.r['ready_at']=now()
        store(self.dir/'test-verified.json',self.r)
        self.collecting=True
        try:
            skill.compare_trial(self.b,pad,self.events,self.r)
            self.r['after_press']=self.snapshot(SHIFT)['table0']
            self.unsubscribe()
        finally:
            self.collecting=False
            self.r['reports']=list(self.events)
            self.r['last_uptime']=self.b.uptime
            self.r['observation_end']=now()
        self.r['decision']=skill.compare_result(self.events)
        store(self.dir/'trial.json',self.r)

    def start_writer(self):
        self.connect('sw4_shift_save')

    def start_restore(self):
        # Let the prior TX lease and its sequence cache expire before the new writer.
        time.sleep(4.6)
        self.connect('sw4_option_restore')
        self.rejoin()

    def restore(self):
        # Only a verified same peer and the two complete, recognized tables are eligible.
        backup=json.loads((self.dir/'original.json').read_text())
        check(backup['before']['table0']==backup['restore_table']==OPTION,'bad_snapshot')
        self.start_restore()
        check(identity(backup['salt'],self.b.peer)==backup['target_check'],'different_device')
        self.r['before_restore']=self.snapshot()['table0']
        self.r['before_restore_uptime']=self.b.uptime
        if self.armed:
            self.unsubscribe()
        self.write('restore',OPTION,self.save_started)
        if self.save_started:
            self.restart('restore',OPTION)
        self.r['after']=self.snapshot(OPTION)
        check(self.r['after']==backup['before'],'restore_mismatch')
        self.r['restored']='saved_reboot_verified' if self.save_started else 'ram_verified'
        self.dirty=False

    def run(self,pad):
        self.r['host']=skill.host()
        self.start_writer()
        self.backup()
        self.wait_idle(5)
        check(self.b.uptime>=30,'recent_restart')
        self.b.subscribe(skill.SUB)
        self.armed=True
        self.r['subscription']='active'
        try:
            pad.send('saving')
            self.write('test',SHIFT,True)
            self.unsubscribe()
            self.restart('test',SHIFT)
            self.observe(pad)
        finally:
            if self.dirty:
                if __name__=='__main__' or getattr(self,'guard_signal',False):
                    signal.signal(signal.SIGTERM,signal.SIG_IGN)
                    signal.signal(signal.SIGINT,signal.SIG_IGN)
                self.r['restored']='pending'
                try:
                    try:
                        pad.send('restoring')
                    except OSError:
                        pass
                    self.restore()
                except Exception as err:
                    self.r['recovery_error']=str(err) if isinstance(err,Stop) else type(err).__name__
                    raise
            else:
                self.unsubscribe()
        check(self.r.get('decision') in ('still_right_option','followed_temporary_key'),'inconclusive_trial')


def wait_for_ready(pad):
    pad.send('saved_wait')
    print('WAITING: user readiness, device not opened',file=sys.stderr,flush=True)
    deadline=time.monotonic()+900
    while time.monotonic()<deadline:
        entries=pad.drain()
        if 'begin' in entries:
            focus=[e for e in entries if e in ('focused','unfocused')]
            check(focus and focus[-1]=='focused','pad_not_focused')
            return
        time.sleep(.2)
    raise Stop('not_started')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run-dir',type=Path,required=True)
    p.add_argument('--wait-for-ready',action='store_true')
    p.add_argument('--confirm-save-reboot-and-restore-sw4',action='store_true',required=True)
    opts=p.parse_args()
    folder=opts.run_dir
    folder.mkdir(mode=0o700,exist_ok=False)
    report={'started':now(),'simulation':False,'ok':False,'action':'saved_sw4_comparison'}
    def interrupt(sig,frame):
        signal.signal(signal.SIGTERM,signal.SIG_IGN)
        signal.signal(signal.SIGINT,signal.SIG_IGN)
        raise Stop('interrupted')
    signal.signal(signal.SIGINT,interrupt)
    signal.signal(signal.SIGTERM,interrupt)
    try:
        with skill.testpad('saved_wait' if opts.wait_for_ready else 'compare') as pad:
            if opts.wait_for_ready:
                wait_for_ready(pad)
                report['begin_at']=now()
            kind,path=hw.endpoint()
            check(kind=='dongle','dongle_only')
            with hw.port(kind,path) as fd:
                cycle=Cycle(fd,folder,report)
                cycle.run(pad)
            report['ok']=True
            pad.send('done')
            time.sleep(.9)
    except Exception as err:
        report['error']=str(err) if isinstance(err,(Stop,skill.first_use.Blocked)) else type(err).__name__
    report['finished']=now()
    store(folder/'outcome.json',report)
    print(json.dumps(report,ensure_ascii=False,indent=2),flush=True)
    return int(not report['ok'])


if __name__=='__main__':
    sys.exit(main())
