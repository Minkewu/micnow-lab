"""USB-only SW4 saved comparison for the previously verified MicNow TX."""
import argparse
import json
from pathlib import Path
import signal
import sys
import time

from front_keys import decode_key
from speak_saved_ab import Cycle, OPTION, SHIFT, identity, store, now, hw, skill, check, Stop
from usb_front import Direct, reader


class UsbSpeak(Direct):
    def __init__(self,folder,report,read,prior):
        super().__init__(folder,report,read)
        self.prior=Path(prior)

    def start_writer(self):
        r=json.loads((self.prior/'outcome.json').read_text())
        b=json.loads((self.prior/'original.json').read_text())
        check(r['simulation'] is False and r['ok'] is True and r['action']=='usb_front_abc_comparison'
              and r['restored']=='saved_reboot_verified' and r['restore']['same_target']
              and r['before']==r['after']==b['before'] and r['after']['transport']=='usb'
              and r['after']['table0']==r['restore']['post_boot']==b['restore_table']==OPTION,
              'prior_mismatch')
        self.opened('sw4_shift_save','open',6)
        check(identity(b['salt'],self.expected)==b['target_check'],'different_device')
        check(self.snapshot(OPTION)==r['after'],'previous_config_changed')
        self.b.peer=self.expected
        self.r['matched_previous_usb']=True

    def start_restore(self):
        self.opened('sw4_option_restore','before_restore',26)
        self.b.peer=self.expected

    def snapshot(self,expected=None):
        state=hw.snapshot('usb',self.b.query)
        check(state['tx']=='1.1.0' and state['profile']==0,'firmware_or_profile')
        check(state['table0'] in (OPTION,SHIFT),'unexpected_keys')
        if expected is not None:
            check(state['table0']==expected,'wrong_table')
        check(self.b.caps[1]&16 and self.b.caps[1]&8 and self.b.caps[14]&4,'missing_capability')
        return state

    def event(self,data):
        if len(self.events)>=40:
            return
        code=decode_key(data,channel=1)
        key={'40 00':'right_option','20 00':'right_shift','release':'release'}.get(code,'other_report')
        self.events.append(key)
        if self.collecting:
            item={'at':now(),'report':key,'last_uptime':self.b.uptime,
                  'channel':data[0] if data else None,'report_id':data[1] if len(data)>1 else None}
            self.r.setdefault('timeline',[]).append(item)
            try:
                store(self.dir/f'key-{len(self.events):02d}.json',item)
            except OSError:
                self.r['timeline_storage_error']=True

    def observe(self,pad):
        Cycle.observe(self,pad)
        events=self.r['reports']
        check(events in (['right_shift','release'],['right_option','release'],
                         ['right_option','release']*2),'unexpected_reports')

    def restore(self):
        Cycle.restore(self)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--prior-usb',type=Path,required=True)
    p.add_argument('--run-dir',type=Path,required=True)
    p.add_argument('--confirm-usb-sw4-save-reboot-restore',action='store_true',required=True)
    opts=p.parse_args()
    folder=opts.run_dir
    folder.mkdir(mode=0o700,exist_ok=False)
    r={'started':now(),'simulation':False,'ok':False,'action':'usb_saved_sw4_comparison'}
    def interrupt(sig,frame):
        signal.signal(signal.SIGTERM,signal.SIG_IGN)
        signal.signal(signal.SIGINT,signal.SIG_IGN)
        raise Stop('interrupted')
    signal.signal(signal.SIGINT,interrupt)
    signal.signal(signal.SIGTERM,interrupt)
    try:
        with reader() as read,skill.testpad('speak_usb') as pad:
            test=UsbSpeak(folder,r,read,opts.prior_usb)
            test.guard_signal=True
            try:
                test.run(pad)
            finally:
                test.close()
            r['ok']=True
            pad.send('done')
            time.sleep(1.3)
    except Exception as err:
        r['error']=str(err) if isinstance(err,(Stop,skill.first_use.Blocked)) else type(err).__name__
    r['finished']=now()
    store(folder/'outcome.json',r)
    print(json.dumps({k:r[k] for k in ('ok','error','reports','decision','restored','recovery_error',
                 'after','connections','mac_modifiers','input_observed') if k in r},ensure_ascii=False),flush=True)
    return int(not r['ok'])


if __name__=='__main__':
    sys.exit(main())
