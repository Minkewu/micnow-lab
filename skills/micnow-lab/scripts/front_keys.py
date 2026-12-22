"""MicNow Demo 1.9.0. Paired Mac Dongle front-key comparison and rollback."""
import argparse
import json
from pathlib import Path
import secrets
import signal
import sys
import time

from speak_saved_ab import Cycle, OPTION, identity, store, now, hw, skill, check, Stop

BASE = OPTION.copy()
ABC = [BASE[0], '00 04','00 05','00 06']
POSITIONS = ['center_large','upper_right','lower_left']


def decode_key(data,channel=2):
    if len(data)!=10 or data[:2]!=bytes([channel,6]) or data[3]!=0 or any(data[5:]):
        return 'other_report'
    if not data[2] and not data[4]:
        return 'release'
    return f'{data[2]:02X} {data[4]:02X}'


def single(row):
    codes=[i['key'] for i in row.get('device',row.get('radio',[]))]
    if len(codes)==2 and codes[1]=='release' and codes[0] not in ('release','other_report'):
        return codes[0]


def outcome(before,after,i):
    a,b=single(before),single(after)
    if not b or not a:
        return 'inconclusive'
    if b==ABC[i]:
        return 'follows' if a!=b else 'no_contrast'
    if b in ABC[1:]:
        return 'other_target'
    return 'unchanged' if a==b else 'different'


def match_prior(folder,peer):
    original=json.loads((folder/'original.json').read_text())
    result=json.loads((folder/'outcome.json').read_text())
    check(result.get('simulation') is False and result.get('ok') is True and
          result.get('restored')=='saved_reboot_verified' and
          original['before']==result['after'] and
          original['restore_table']==result['restore']['post_boot']==BASE and
          identity(original['salt'],peer)==original['target_check'],'prior_mismatch')


class Front(Cycle):
    transport='dongle'
    channel=2
    event_field='radio'
    def __init__(self,fd,folder,report):
        super().__init__(fd,folder,report)
        self.current=None
        self.n=0
        self.attempted=set()
        self.outside=False

    def event(self,data):
        key=decode_key(data,self.channel)
        if self.current is None:
            if key!='release':
                self.outside=True
            return
        self.n+=1
        if self.n>54:
            raise Stop('too_many_events')
        row={'at':now(),'key':key,'uptime':self.b.uptime,'step':self.current['step']}
        row.update(channel=data[0] if data else None,report_id=data[1] if len(data)>1 else None)
        self.current[self.event_field].append(row)
        store(self.dir/f'key-{self.n:02d}.json',row)

    def snapshot(self,expected=None):
        s=hw.snapshot(self.transport,self.b.query)
        check(s['tx']=='1.1.0' and (self.transport=='usb' or s['receiver']=='0.2.1')
              and s['profile']==0,'firmware_or_profile')
        check(self.b.caps[1]&16 and self.b.caps[1]&8 and self.b.caps[14]&4,'missing_capability')
        for i,value in enumerate(s['table0']):
            check(value==BASE[i] or (i in self.attempted and value==ABC[i]),'unexpected_table')
        if expected is not None:
            check(s['table0']==expected,'wrong_table')
        return s

    def start(self,previous):
        self.r['host']=skill.host()
        self.connect('sw4_saved_observe')
        self.r['before']=self.snapshot(BASE)
        match_prior(previous,self.b.peer)
        check(self.b.uptime>=30,'recent_restart')
        self.wait_idle(6)
        salt=secrets.token_hex(16)
        store(self.dir/'original.json',{'observed_at':now(),'before':self.r['before'],
              'restore_table':BASE,'only_test_table':ABC,'salt':salt,
              'target_check':identity(salt,self.b.peer)})
        self.r['backup']=True

    def collect(self,pad,step,limit):
        entries=pad.drain()
        offset=initial=len(entries)
        stream=[]
        row={'step':step,'at':now(),self.event_field:stream,'mac':[]}
        self.r.setdefault('presses',[]).append(row)
        self.current=row
        pad.send('step '+step)
        start=time.monotonic()
        last=None
        notified=False
        count=0
        while True:
            self.b.heartbeat()
            entries=pad.drain()
            new=entries[offset:]
            offset=len(entries)
            row['mac'].extend(item[4:] for item in new if item.startswith('mac='))
            t=time.monotonic()
            check(t<limit,'trial_timeout')
            check(t-start<7 or 'shown' in entries[initial:],'pad_not_shown')
            if 'missed' in new and not stream:
                row['manual_no_signal']=True
                break
            if len(stream)!=count:
                count=len(stream)
                last=t
                if not notified:
                    pad.send('received')
                    notified=True
            if last is not None:
                released=stream[-1]['key']=='release'
                if released and t-last>=1.05:
                    break
                check(t-last<5,'missing_release')
            time.sleep(.14)
        if not notified:
            pad.send('received')
        self.current=None
        row['end']=now()
        row['single']=single(row)
        store(self.dir/(step.replace(' ','-')+'.json'),row)
        return row

    def round(self,pad,which,table):
        check(skill.host()==self.r['host'],'settings_changed')
        self.wait_idle(6)
        self.armed=True
        self.b.subscribe(skill.SUB)
        self.r['subscription']='active'
        phase=self.r.setdefault(which,{})
        phase['before_press']=self.snapshot(table)['table0']
        check(not self.outside,'early_input')
        phase['ready']=now()
        store(self.dir/(which+'-ready.json'),self.r)
        print('READY '+which,flush=True)
        deadline=time.monotonic()+(365 if which=='base' else 245)
        rows=[]
        try:
            for i in range(1,4):
                self.b.heartbeat()
                check(not self.outside,'early_input')
                rows.append(self.collect(pad,which+' '+str(i),deadline))
        finally:
            self.current=None
        phase['after_press']=self.snapshot(table)['table0']
        self.unsubscribe()
        check(not self.outside,'extra_input')
        store(self.dir/(which+'-complete.json'),self.r)
        return rows

    def program(self,which,save,pad=None):
        testing=which=='test'
        table=ABC if testing else BASE
        phase=self.r.setdefault(which,{})
        current=self.snapshot(BASE if testing else None)['table0']
        phase['before']=current.copy()
        phase['writes']=[]
        for i in (1,2,3):
            if current[i]==table[i]:
                continue
            if testing:
                pad.drain()
                check(not self.outside,'unexpected_input')
            self.b.heartbeat()
            self.snapshot(current)
            data=bytes([0,i])+bytes.fromhex(table[i])
            if testing:
                self.attempted.add(i)
                self.dirty=True
            check(self.b.query(1,0x52,data)==data,'write_echo_mismatch')
            current[i]=table[i]
            phase['writes'].append(i)
            self.snapshot(current)
        phase['shadow']=self.snapshot(table)['table0']
        if save:
            if testing:
                pad.drain()
                check(not self.outside and self.b.session()=='idle','unexpected_input')
            check('save' not in phase,'duplicate_save')
            store(self.dir/(which+'-save.json'),{'at':now(),'checked':table})
            phase['save']='unknown'
            self.save_started=True
            check(self.b.query(1,0x53)==b'','bad_save_ack')
            phase['save']='acknowledged'
            phase['readback']=self.snapshot(table)['table0']

    def fresh(self,mode):
        time.sleep(4.6)
        self.connect(mode)
        self.rejoin()
        backup=json.loads((self.dir/'original.json').read_text())
        check(backup['before']==self.r['before'] and backup['restore_table']==BASE and
              backup['only_test_table']==ABC and identity(backup['salt'],self.b.peer)==backup['target_check'],
              'wrong_target')

    def restore(self):
        self.fresh('front_restore')
        self.snapshot()
        self.unsubscribe()
        self.program('restore',self.save_started)
        if self.save_started:
            self.restart('restore',BASE)
        self.r['after']=self.snapshot(BASE)
        check(self.r['after']==self.r['before'],'restore_mismatch')
        self.r['restored']='saved_reboot_verified' if self.save_started else 'ram_verified'
        self.dirty=False

    def compare(self,pad,previous):
        self.start(previous)
        try:
            pre=self.round(pad,'base',BASE)
            check(any(single(row) for row in pre),'no_baseline')
            pad.send('saving')
            self.fresh('front_abc')
            self.wait_idle(6)
            check(skill.host()==self.r['host'],'settings_changed')
            self.program('test',True,pad)
            self.restart('test',ABC)
            post=self.round(pad,'changed',ABC)
            self.r['result']=[{'position':POSITIONS[i],'before':single(pre[i]),
                  'after':single(post[i]),'target':ABC[i+1],'decision':outcome(pre[i],post[i],i+1)}
                  for i in range(3)]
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
                    print('RESTORING',flush=True)
                    self.restore()
                except Exception as err:
                    self.r['recovery_error']=str(err) if isinstance(err,Stop) else type(err).__name__
                    raise
            else:
                self.unsubscribe()
        check(all(r['decision'] not in ('inconclusive','no_contrast') for r in self.r['result']),
              'partial_evidence')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--prior-sw4',type=Path,required=True)
    p.add_argument('--run-dir',type=Path,required=True)
    p.add_argument('--confirm-front-abc-save-reboot-restore',action='store_true',required=True)
    opts=p.parse_args()
    folder=opts.run_dir
    folder.mkdir(mode=0o700,exist_ok=False)
    report={'started':now(),'simulation':False,'ok':False,'action':'front_abc_comparison'}
    def interrupt(sig,frame):
        signal.signal(signal.SIGTERM,signal.SIG_IGN)
        signal.signal(signal.SIGINT,signal.SIG_IGN)
        raise Stop('interrupted')
    signal.signal(signal.SIGINT,interrupt)
    signal.signal(signal.SIGTERM,interrupt)
    try:
        with skill.testpad('front_abc') as pad:
            kind,path=hw.endpoint()
            check(kind=='dongle','dongle_only')
            with hw.port(kind,path) as fd:
                Front(fd,folder,report).compare(pad,opts.prior_sw4)
            report['ok']=True
            pad.send('done')
            time.sleep(1.4)
    except Exception as err:
        report['error']=str(err) if isinstance(err,(Stop,skill.first_use.Blocked)) else type(err).__name__
    report['finished']=now()
    store(folder/'outcome.json',report)
    print(json.dumps({k:report[k] for k in ('ok','error','result','restored','recovery_error','after')
                       if k in report},ensure_ascii=False),flush=True)
    return int(not report['ok'])


if __name__=='__main__':
    sys.exit(main())
