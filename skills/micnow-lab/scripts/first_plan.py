"""One local profile across Agent hosts. Never use a second store on session failure."""
from datetime import datetime, timezone
import json
import os
import stat
from pathlib import Path
import tempfile
import first_use as legacy
from voice_apps import require, parse
from host_inspection import read_regular


def pointer(explicit):
    if explicit is not None:
        return explicit
    file=Path.cwd()/legacy.SHARED
    return file if file.exists() or file.is_symlink() else None


def workbuddy_session(home):
    """Resolve only the current host's explicit MicNow registration. Never run its command."""
    file=home/'.workbuddy/mcp.json'
    try:
        meta=file.lstat()
    except FileNotFoundError:
        return None
    require(file.resolve()==file and stat.S_ISREG(meta.st_mode) and meta.st_uid==os.getuid()
            and not (meta.st_mode & 0o022),'unsafe_registration')
    settings=parse(read_regular(file))
    servers=settings.get('mcpServers',{})
    require(isinstance(servers,dict),'invalid_registration')
    if 'micnow-local' not in servers:
        return None
    entry=servers['micnow-local']
    require(isinstance(entry,dict) and not entry.get('disabled') and entry.get('enabled',True) is True,
            'inactive_registration')
    args=entry.get('args')
    require(isinstance(args,list) and all(isinstance(a,str) for a in args)
            and args.count('--session-file')==1 and '--connection' not in args
            and any(Path(a).name=='control_mcp.py' for a in args),'unknown_registration')
    session=Path(args[args.index('--session-file')+1])
    require(session.is_absolute() and session.name=='session.json' and '..' not in session.parts
            and session.resolve()==session,'invalid_session')
    meta=session.lstat()
    require(meta.st_uid==os.getuid() and not meta.st_mode & 0o022 and stat.S_ISREG(meta.st_mode),
            'unsafe_session')
    return session


def shared(session):
    request=legacy.shared_service(session)
    before=request('status',{})
    require(not before['dashboard']['editing'],'draft_present')
    require(before['initialized'],'uninitialized_shared')
    return dict(legacy.summary(before),source='shared',result='preserved')


def profile(home, session, create=None):
    if session is not None:
        return shared(session)
    folder=home/legacy.PRIVATE
    file=folder/'local-config.json'
    require(folder.resolve()==folder,'unsafe_config_root')
    if create is None and not folder.exists():
        return None
    with legacy.locked(folder):
        if file.is_symlink():
            raise ValueError('unsafe_plan')
        result='preserved'
        if not file.exists():
            if create is None:
                return None
            # Same preset document as standalone.mjs. Bootstrap needs only Python.
            source=Path(__file__).with_name('initial-plan.mjs').read_text(encoding='utf8')
            defaults=parse(source.split('export const presets = ',1)[1].strip().removesuffix(';'))
            doc={'context':{'device_id':'loo1-main','platform':'macos','profile_id':'global'},
                 'speak':create,'profiles':{'global':{'name':'全局','keys':defaults['defaults']}},
                 'library':defaults['library'],'catalog':defaults['catalog']}
            contents=dict(format='micnow-local-config/1',document=doc,history=[],revision=1,
                          last_result=None,updated_at=datetime.now(timezone.utc).isoformat(),source='agent')
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                stage=Path(tmp)/'init'
                with stage.open('xb') as out:
                    os.fchmod(out.fileno(),0o600)
                    out.write(json.dumps(contents,ensure_ascii=False).encode())
                    out.flush()
                    os.fsync(out.fileno())
                os.link(stage,file)  # atomic create only
            require(parse(read_regular(file))==contents,'readback_conflict')
            result='verified_local'
        data=parse(read_regular(file))
        require(data['format']=='micnow-local-config/1' and type(data['revision']) is int
                and data['revision']>0 and data['document']['context']['platform']=='macos'
                and isinstance(data['history'],list),'unsupported_plan')
        return dict(legacy.summary(dict(data, dashboard={'synchronized':False})),
                    source='standalone',result=result)
