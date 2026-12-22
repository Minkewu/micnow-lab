"""One-shot, foreground Mac setup from a reviewed MicNow release. No permanent installation."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from zipfile import BadZipFile

import fetch_micnow as distribution


def acquire(root, dest, commit=None):
    # A clone needs no second download. A reviewed standalone copy of the
    # launcher and fetcher may use a full commit and the fixed HTTPS origin.
    if (root/'.git').exists():
        sha=subprocess.check_output(['git','-C',str(root),'rev-parse','HEAD'],
                                    timeout=10,stderr=subprocess.DEVNULL,text=True).strip()
        if commit is not None and commit!=sha:
            raise ValueError('checkout changed')
        read=distribution.checkout_reader(root,sha)
    elif commit:
        sha=commit
        read=distribution.get
    else:
        raise ValueError('pinned source required')
    result=distribution.fetch(distribution.REPO,sha,dest,read)
    return sha,result['version']


def run(args):
    start=monotonic()
    with TemporaryDirectory(prefix='micnow-run-') as tmp:
        dest=Path(tmp)/'package'
        commit,version=acquire(Path(__file__).resolve().parent,dest,args.commit)
        verified=monotonic()
        cmd=[sys.executable,'-B',str(dest/'micnow-lab/micnow.py'),'--agent',args.agent]
        # Keep the caller's project as cwd. Pass fixed arguments without a shell.
        if args.apply:
            cmd.extend(['--apply','--prepare-app'])
        if args.input:
            cmd.extend(['--input',args.input])
        if args.session_file:
            cmd.extend(['--session-file',str(args.session_file)])
        if args.protect_app:
            cmd.append('--protect-app')
        proc=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
        if proc.returncode not in (0,2):
            raise RuntimeError('entry failed')
        result=json.loads(proc.stdout)
        if (not isinstance(result,dict) or not isinstance(result.get('pending'),list)
                or bool(result['pending'])!=(proc.returncode==2)):
            raise RuntimeError('invalid receipt')
        result['release']={'commit':commit,'version':version}
        result['timing_ms']={'verify':round((verified-start)*1000),
                             'onboard':round((monotonic()-verified)*1000)}
        return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--agent',required=True,choices=('codex','claude-code','claude','workbuddy','local'))
    p.add_argument('--apply',action='store_true',help='Configure when requested. Default is inspection only.')
    p.add_argument('--protect-app',action='store_true')
    p.add_argument('--session-file',type=Path)
    p.add_argument('--input')
    p.add_argument('--commit',help='Full reviewed GitHub commit for a standalone download')
    args=p.parse_args()
    os.umask(0o077)
    try:
        result=run(args)
    except (OSError,ValueError,KeyError,TypeError,RuntimeError,BadZipFile,subprocess.SubprocessError):
        result=dict(stage='blocked',pending=['verify_package_or_check_receipt'],next_action='review')
    print(json.dumps(result,ensure_ascii=False,separators=(',',':')))
    return 2 if result['pending'] else 0


if __name__=='__main__':
    sys.exit(main())
