"""Select a single receiver in the voice app. No system-wide changes or force quits."""
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import time

from voice_apps import parse, require
from host_inspection import read_regular

# Only the chosen app's known settings field is replaced. Keep all unrelated bytes.
def patch(data,path,old,target):
    expected=parse(data)
    parent=expected
    for k in path[:-1]:
        parent=parent[k]
    require(parent[path[-1]]==old,'stale_preference')
    parent[path[-1]]=target
    s=data.decode('utf8')
    import re
    matches=list(re.finditer(json.dumps(path[-1])+r'\s*:\s*',s))
    require(len(matches)==1,'ambiguous_field')
    start=matches[0].end()
    value,end=json.JSONDecoder().raw_decode(s,start)
    require(value==old,'stale_preference')
    result=(s[:start]+json.dumps(target,ensure_ascii=False,separators=(',',':'))+s[end:]).encode()
    require(parse(result)==expected,'unexpected_change')
    return result


def replace(file,before,after,guard):
    meta=file.lstat()
    require(file.resolve()==file and stat.S_ISREG(meta.st_mode) and meta.st_uid==os.getuid()
            and meta.st_nlink==1 and not getattr(meta,'st_flags',0),'unsafe_file')
    with tempfile.TemporaryDirectory(dir=file.parent,prefix='.micnow-') as folder:
        new=Path(folder)/'replacement'
        subprocess.run(['/bin/cp','-p',str(file),str(new)],check=True,timeout=5,capture_output=True)
        require(read_regular(new)==before,'stale_settings')
        with new.open('wb') as f:
            f.write(after)
            f.flush()
            os.fsync(f.fileno())
        require(read_regular(new)==after and new.lstat().st_mode==meta.st_mode,'cannot_stage')
        guard()
        require(file.lstat().st_ino==meta.st_ino and read_regular(file)==before,'concurrent_update')
        os.replace(new,file)


# NSRunningApplication requests a normal termination. No keystrokes or global UI access.
_QUERY = r"""
ObjC.import("AppKit")
function run(argv) {
    const apps = $.NSRunningApplication.runningApplicationsWithBundleIdentifier(argv[0])
    if (Number(apps.count) === 0) return 'closed'
    if (Number(apps.count) !== 1) return 'ambiguous'
    const app = apps.objectAtIndex(0)
    if (ObjC.unwrap(app.bundleURL.path) !== argv[1]) return 'wrong_path'
    if (argv[2] === 'quit') return app.terminate ? 'requested' : 'refused'
    return 'running'
}
"""


class Lifecycle:
    def __init__(self,app):
        self.app=app
        self.path='/Applications/'+app.title+'.app'

    def query(self,op='inspect'):
        result=subprocess.run(['/usr/bin/osascript','-l','JavaScript','-',
                               self.app.bundle,self.path,op],input=_QUERY,text=True,
                              timeout=6,capture_output=True,check=True)
        return result.stdout.strip()

    def running(self):
        status=self.query()
        require(status in ('closed','running'),'unverified_app')
        return status=='running'

    def stop(self):
        require(self.query('quit')=='requested','close_refused')
        self.wait(False)

    def start(self):
        import plistlib
        bundle=plistlib.loads(read_regular(Path(self.path)/'Contents/Info.plist'))
        require(bundle.get('CFBundleIdentifier')==self.app.bundle,'app_identity_changed')
        subprocess.run(['/usr/bin/open','-g',self.path],timeout=12,capture_output=True,check=True)
        self.wait(True)
        time.sleep(2)

    def wait(self,value):
        for _ in range(25):
            if self.running()==value:
                return
            time.sleep(.22)
        raise ValueError('app_transition_timeout')


def select(app,home,report,guard,life=None):
    """guard(running) revalidates link and idle state before quit, replacement and readback."""
    require(report['can_select'] and report['shortcut'],'preference_protected')
    file=app.settings(home)
    life=life or Lifecycle(app)
    initial=read_regular(file)
    path,old,target=app.selection(parse(initial))
    require(old!=target,'already_selected')
    started=life.running()
    changed=False
    stopped=False
    def check_closed():
        guard(False)
        require(not life.running(),'app_reopened')
    def current():
        cur=parse(read_regular(file))
        for name in path:
            cur=cur[name]
        return cur
    try:
        guard(started)
        if started:
            stopped=True
            life.stop()
        raw=read_regular(file)
        require(app.selection(parse(raw))==(path,old,target),'settings_changed')
        require(app.detect(home,app.info(home))==report,'settings_changed')
        replace(file,raw,patch(raw,path,old,target),check_closed)
        changed=True
        require(current()==target,'readback_failed')
        if started:
            life.start()
            stopped=False
        guard(started)
        require(current()==target,'selection_not_kept')
        return 'selected_readback' if started else 'saved_while_closed'
    except (OSError,ValueError,KeyError,IndexError,AttributeError,TypeError,subprocess.SubprocessError):
        if not changed:
            return 'unchanged_recheck'
        # Never overwrite a subsequent user edit. Roll back only our one field.
        try:
            if life.running():
                guard(True,rollback=True)
                stopped=True
                life.stop()
            if current()==old:
                return 'restored'
            raw=read_regular(file)
            def idle():
                require(not life.running(),'reopened')
            replace(file,raw,patch(raw,path,target,old),idle)
            require(current()==old,'rollback_failed')
            return 'restored'
        except (OSError,ValueError,KeyError,IndexError,AttributeError,TypeError,subprocess.SubprocessError):
            return 'recovery_required'
    finally:
        if stopped and not life.running():
            life.start()
