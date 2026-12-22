"""Foreground voice acceptance. No raw text, clipboard, key injection or audio retained."""
import sys
import time
import subprocess

import audio_inputs
from speak19 import testpad, Stop


class Trial:
    def __init__(self,default):
        self.default=default
        self.active=0
        self.idle=0
        self.entered=False
        self.failure=None

    def sample(self,audio,events):
        if 'backspace' in events or 'prefix_changed' in events:
            self.failure='prefix_changed'
        if audio['default']!=self.default or not audio['unique_receiver']:
            self.failure='connection_changed'
        if audio['active']=='dongle':
            self.active+=1
            self.idle=0
        elif audio['active']=='idle':
            if self.active:
                self.idle+=1
        else:
            self.failure='wrong_or_unknown_route'
        for event in events:
            if event=='inserted':
                if not self.active and not self.failure:
                    self.failure='text_before_voice'
                self.entered=True
            if event=='prefix':
                self.entered=False

    def report(self):
        valid=self.active>=2 and self.idle>=3 and self.entered
        return dict(status=self.failure or ('verified' if valid else 'incomplete'),
                    receiver_samples=self.active,input_stopped=self.idle>=3,
                    text_inserted=self.entered,physical_key_source='unverified')


def trial(app,mode,default):
    check=Trial(default)
    try:
        with testpad('onboard') as pad:
            if audio_inputs.read(app.clients)['active']!='idle':
                return dict(status='not_idle')
            pad.send('voice_'+mode)
            print('MicNow · 试说窗口已就绪',file=sys.stderr,flush=True)
            start=time.monotonic()
            while time.monotonic()-start<120:
                events=pad.drain()
                check.sample(audio_inputs.read(app.clients),events)
                events.clear()
                if check.idle==3:
                    pad.send('voice_wait')
                if check.failure or check.idle>100 or (check.idle>=5 and check.entered):
                    break
                time.sleep(.1)
            pad.send('voice_end')
            time.sleep(1.1)
    except (Stop,OSError,subprocess.SubprocessError):
        check.failure='cancelled_or_window_unavailable'
    return check.report()
