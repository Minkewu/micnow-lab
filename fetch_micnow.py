"""Fetch one pinned MicNow release to a new directory. Does not execute or install it."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import stat
import subprocess
import urllib.request
from zipfile import ZipFile, BadZipFile

REPO='https://github.com/Minkewu/micnow-lab'
LIMIT=20*1024*1024


def get(url,limit):
    class FixedOrigin(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*_):
            raise ValueError('redirect')
    with urllib.request.build_opener(FixedOrigin).open(url,timeout=18) as stream:
        data=stream.read(limit+1)
    if len(data)>limit:
        raise ValueError('size limit')
    return data


def checkout_reader(checkout,commit):
    # Only use objects from the specified revision of a fresh, reviewed clone.
    def git(*args):
        return subprocess.run(['git','-C',str(checkout),*args],check=True,timeout=20,
                              capture_output=True).stdout
    remote=git('remote','get-url','origin').decode().strip()
    if (remote not in (REPO,REPO+'.git') or not re.fullmatch('[0-9a-f]{40}',commit)
            or git('rev-parse','HEAD').decode().strip()!=commit):
        raise ValueError('checkout source mismatch')
    base='https://raw.githubusercontent.com/Minkewu/micnow-lab/'+commit+'/'
    def read(url,limit):
        if not url.startswith(base):
            raise ValueError('source mismatch')
        obj=commit+':'+url[len(base):]
        if int(git('cat-file','-s',obj))>limit:
            raise ValueError('size limit')
        return git('cat-file','blob',obj)
    return read


def fetch(link,commit,dest,read=get):
    if link.rstrip('/') not in (REPO,REPO+'.git',REPO+'/tree/codex/mac-first-setup') or not re.fullmatch('[0-9a-f]{40}',commit):
        raise ValueError('require official link and full commit')
    if not dest.parent.is_dir() or dest.exists() or dest.is_symlink():
        raise ValueError('require new directory')
    base='https://raw.githubusercontent.com/Minkewu/micnow-lab/'+commit+'/'
    manifest=json.loads(read(base+'agent-release.json',4096))
    if not isinstance(manifest,dict) or manifest.get('format')!='micnow-agent/1':
        raise ValueError('not an onboarding release')
    version=manifest['version']
    if not re.fullmatch(r'\d+\.\d+\.\d+(?:-local\.\d+)?',version):
        raise ValueError('version')
    filename='MicNow-Agent-'+version+'.zip'
    raw=read(base+'downloads/agent/'+filename,LIMIT)
    if hashlib.sha256(raw).hexdigest()!=manifest['sha256']:
        raise ValueError('digest')
    with ZipFile(io.BytesIO(raw)) as z:
        names=z.namelist()
        if len(names)>100 or len(names)!=len(set(names)) or sum(i.file_size for i in z.infolist())>LIMIT:
            raise ValueError('archive size')
        for item in z.infolist():
            parts=item.filename.split('/')
            if (parts[0]!='micnow-lab' or len(parts)<2 or
                any(part in ('','.','..') or '\\' in part for part in parts)
                or not stat.S_ISREG(item.external_attr>>16)):
                raise ValueError('unsafe archive')
        required=['micnow.py','install.py','agent-files.json','INSTALL.md',
                  'skills/micnow-lab/SKILL.md','skills/micnow-lab/scripts/onboard.py']
        if not all('micnow-lab/'+name in names for name in required):
            raise ValueError('incomplete')
        if ('version: "'+version+'"') not in z.read('micnow-lab/skills/micnow-lab/SKILL.md').decode():
            raise ValueError('version mismatch')
        dest.mkdir(mode=0o700)
        for name in names:
            path=dest/name
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open('xb') as out:
                out.write(z.read(name))
    return {'version':version,'stage':'download_verified','executed':False}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('link')
    parser.add_argument('commit')
    parser.add_argument('dest',type=Path)
    parser.add_argument('--checkout',type=Path,help='Read the pinned package from an official Git clone')
    args=parser.parse_args()
    try:
        read=checkout_reader(args.checkout,args.commit) if args.checkout else get
        print(json.dumps(fetch(args.link,args.commit,args.dest,read)))
    except (OSError,KeyError,TypeError,ValueError,BadZipFile,subprocess.SubprocessError):
        parser.exit(2,'No verified MicNow hardware package. Do not fall back to simulation.\n')
