"""Agent entry point for a reviewed, pinned release. No package installation implied."""
from pathlib import Path
import hashlib
import json
import sys
import install


def run():
    files=install.inventory(install.SOURCE)
    install.validate_source_resources(files)
    manifest=Path(__file__).with_name('agent-files.json')
    if manifest.exists() or manifest.is_symlink():
        actual={'skills/micnow-lab/'+n:hashlib.sha256(b).hexdigest() for n,b in files.items()}
        if json.loads(install.read_regular_file(manifest))!=actual:
            raise install.InstallError('package mismatch')
    sys.path.insert(0,str(install.SOURCE/'scripts'))
    from onboard import main
    return main()


if __name__=='__main__':
    try:
        sys.exit(run())
    except (install.InstallError,OSError,ValueError):
        sys.exit('MicNow package verification failed. Keep the previous installation.')
