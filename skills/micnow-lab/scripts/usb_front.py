"""USB equivalent of the MicNow 1.9.0 Demo three-key Dongle experiment."""
import argparse
import contextlib
import errno
import json
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import termios
import time

from front_keys import Front, BASE, ABC, now, store, hw, skill, check, Stop, identity


def usb_target():
    # Match both the physical socket and the device, retain neither in logs.
    kind,path=hw.endpoint()
    check(kind=='usb','usb_only')
    tree=subprocess.check_output(['/usr/sbin/ioreg','-r','-c','IOUSBHostDevice','-w0','-l'],
                                 stderr=subprocess.DEVNULL,timeout=6).decode('utf8','replace')
    check(hw.discover(tree)==(kind,path),'device_changed')
    for node in re.split(r'^\+-o ',tree,flags=re.M):
        if '"IOCalloutDevice" = "'+path+'"' not in node:
            continue
        props=dict(re.findall(r'^\s*\|\s+"([^"]+)" = (.*)$',node,re.M))
        loc=props.get('locationID','')
        sn=props.get('USB Serial Number','').strip('"')
        check(props.get('idVendor')=='13908' and props.get('idProduct')=='19797'
              and loc.isdigit() and int(loc)>0 and len(sn)>=4,'identity_missing')
        return path,(loc+'|'+sn).encode()
    raise Stop('device_changed')


@contextlib.contextmanager
def reader():
    with tempfile.TemporaryDirectory(prefix='micnow-cdc-') as tmp:
        exe=Path(tmp)/'read_line'
        subprocess.run(['/usr/bin/clang','-Wno-deprecated-declarations',
                        str(Path(__file__).with_name('read_line.c')),'-framework','IOKit',
                        '-framework','CoreFoundation','-o',str(exe)],check=True,
                        timeout=40,capture_output=True)
        def read():
            x=subprocess.run([str(exe)],timeout=6,capture_output=True)
            check(x.returncode==0 and x.stdout.strip()==b'CDC GET_LINE_CODING 115200 8 0 0',
                  'cdc_get_failed')
        yield read


class Body(skill.Board):
    def query(self,dst,cmd,data=b''):
        check(dst==1,'usb_tx_only')
        return super().query(dst,cmd,data)

    def heartbeat(self):
        self.query(1,1)


class Direct(Front):
    transport='usb'
    channel=1
    event_field='device'

    def __init__(self,folder,report,read):
        super().__init__(None,folder,report)
        self.read_line=read
        self.expected=None
        self.ports=contextlib.ExitStack()

    def close(self):
        try:
            self.ports.close()
        except (OSError,termios.error) as e:
            if not e.args or e.args[0] not in (errno.ENXIO,errno.ENODEV,errno.EIO):
                raise
        finally:
            self.fd=None

    def verify(self):
        path,token=usb_target()
        if self.expected is not None:
            check(token==self.expected,'different_device')
        return path,token

    def connect(self,mode):
        old=self.b
        def ask(dst,cmd,data=b''):
            if cmd in (0x52,0x53,5):
                self.verify()
            return wire(dst,cmd,data)
        wire=hw.exchange(self.fd,False,mode=mode,on_event=self.event)
        self.b=Body(ask)
        if old:
            self.b.caps=old.caps
            if self.fd is not None and getattr(self,'keep_uptime',False):
                self.b.uptime=old.uptime

    def opened(self,mode,stage,wait):
        self.close()
        deadline=time.monotonic()+wait
        while True:
            try:
                path,token=self.verify()
                self.fd=self.ports.enter_context(hw.port('usb',path))
                check(self.verify()==(path,token),'device_changed')
                self.expected=token
                break
            except (Stop,OSError) as e:
                self.close()
                transient=(isinstance(e,Stop) and str(e) in ('no_device','port_unknown','invalid_port','port_busy')
                           or isinstance(e,OSError) and e.errno in (errno.ENOENT,errno.ENXIO,errno.EBUSY))
                if not transient or time.monotonic()>=deadline:
                    raise
                time.sleep(.55)
        self.keep_uptime=False
        self.connect(mode)
        note={'stage':stage,'at':now(),'line_query':False}
        self.r.setdefault('connections',[]).append(note)
        time.sleep(.45)
        try:
            self.b.heartbeat()
            note['first_ping']='ok'
        except Stop as e:
            if str(e)!='timeout_tx_01':
                raise
            note['first_ping']='timeout'
            self.verify()
            self.read_line()
            note['line_query']=True
            time.sleep(.45)
            self.b.heartbeat()
        note['uptime']=self.b.uptime
        self.keep_uptime=True

    def start(self,previous):
        self.r['host']=skill.host()
        prior=json.loads((previous/'outcome.json').read_text())
        check(prior['action']=='front_abc_comparison' and prior['ok'] is True
              and prior['simulation'] is False and prior['restored']=='saved_reboot_verified'
              and prior['before']==prior['after'] and prior['after']['transport']=='dongle'
              and prior['after']['table0']==BASE and prior['test']['post_boot']==ABC
              and prior['after']['profile']==0 and prior['after']['tx']=='1.1.0','prior_mismatch')
        self.opened('sw4_saved_observe','open',5)
        self.r['before']=self.snapshot(BASE)
        self.wait_idle(6)
        check(self.b.uptime>=30,'recent_restart')
        salt=secrets.token_hex(16)
        store(self.dir/'original.json',{'observed_at':now(),'before':self.r['before'],
              'restore_table':BASE,'only_test_table':ABC,'salt':salt,
              'target_check':identity(salt,self.expected)})
        self.r['backup']=True

    def fresh(self,mode):
        backup=json.loads((self.dir/'original.json').read_text())
        check(backup['before']==self.r['before'] and backup['restore_table']==BASE
              and backup['only_test_table']==ABC and
              identity(backup['salt'],self.expected)==backup['target_check'],'bad_backup')
        if mode=='front_restore':
            self.opened(mode,'before_restore',24)
        else:
            self.verify()
            self.connect(mode)
            self.b.heartbeat()

    def restart(self,which,target):
        phase=self.r[which]
        check(phase.get('save')=='acknowledged' and 'reboot' not in phase,'reboot_out_of_order')
        self.wait_idle(25 if which=='restore' else 6)
        self.snapshot(target)
        for _ in range(14):
            if self.b.uptime>=12: break
            time.sleep(1)
            self.b.heartbeat()
        check(self.b.uptime>=12,'uptime_too_short')
        self.wait_idle(5)
        self.verify()
        phase['uptime_before']=self.b.uptime
        store(self.dir/(which+'-boot.json'),{'at':now(),'uptime':self.b.uptime})
        phase['reboot']='unconfirmed'
        try:
            check(self.b.query(1,5)==b'','bad_reboot_ack')
            phase['reboot']='acknowledged'
        except Stop as e:
            if str(e) not in ('timeout_tx_05','disconnected'):
                raise
        except OSError as e:
            if e.errno not in (errno.ENXIO,errno.EIO,errno.ENODEV):
                raise
        self.close()
        time.sleep(2.4)
        self.opened('sw4_saved_observe',which+'_boot',30)
        phase['uptime_after']=self.b.uptime
        check(self.b.uptime<phase['uptime_before'],'restart_not_observed')
        phase['post_boot']=self.snapshot(target)['table0']
        phase['same_target']=True
        phase['verified_at']=now()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--prior-dongle',type=Path,required=True)
    p.add_argument('--run-dir',type=Path,required=True)
    p.add_argument('--confirm-usb-abc-save-reboot-restore',action='store_true',required=True)
    opts=p.parse_args()
    folder=opts.run_dir
    folder.mkdir(mode=0o700,exist_ok=False)
    r={'started':now(),'simulation':False,'ok':False,'action':'usb_front_abc_comparison'}
    def interrupt(sig,frame):
        signal.signal(signal.SIGTERM,signal.SIG_IGN)
        signal.signal(signal.SIGINT,signal.SIG_IGN)
        raise Stop('interrupted')
    signal.signal(signal.SIGINT,interrupt)
    signal.signal(signal.SIGTERM,interrupt)
    try:
        with reader() as read,skill.testpad('front_usb') as pad:
            test=Direct(folder,r,read)
            test.guard_signal=True
            try:
                test.compare(pad,opts.prior_dongle)
            finally:
                test.close()
            r['ok']=True
            pad.send('done')
            time.sleep(1.3)
    except Exception as err:
        r['error']=str(err) if isinstance(err,(Stop,skill.first_use.Blocked)) else type(err).__name__
    r['finished']=now()
    store(folder/'outcome.json',r)
    print(json.dumps({k:r[k] for k in ('ok','error','result','restored','recovery_error','after','connections')
                       if k in r},ensure_ascii=False),flush=True)
    return int(not r['ok'])


if __name__=='__main__':
    sys.exit(main())
