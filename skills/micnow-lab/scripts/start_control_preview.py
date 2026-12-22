#!/usr/bin/env python3
"""Start the local Web and simulated service together. No installation or login item."""
import argparse
import json
from pathlib import Path
import shutil
import signal
import subprocess
import threading
import time
from serve_device_lab import LabServer

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--web-root',required=True)
    parser.add_argument('--data-dir',required=True)
    parser.add_argument('--port',type=int,default=8775)
    parser.add_argument('--lab-port',type=int,default=8781)
    args=parser.parse_args()
    web=Path(args.web_root).resolve(); data=Path(args.data_dir).absolute()
    node=shutil.which('node')
    if not node or not (web/'scripts/preview-local.mjs').is_file(): parser.error('需要 Node 和独立 Web 工作副本。')
    server=LabServer(port=args.lab_port,skill_data_dir=data)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    stopped=threading.Event()
    signal.signal(signal.SIGTERM,lambda *_:stopped.set())
    signal.signal(signal.SIGINT,lambda *_:stopped.set())
    child=None
    try:
        child=subprocess.Popen([node,str(web/'scripts/preview-local.mjs'),'--port',str(args.port),'--agent-connection',str(server.connection_file)],cwd=web,stdout=subprocess.DEVNULL)
        time.sleep(.5)
        if child.poll() is not None: raise RuntimeError('本地网页未启动，请检查端口是否已占用。')
        session={'preview_url':f'http://127.0.0.1:{args.port}/?lang=zh-CN&setup=agent#speak',
                 'connection_file':str(server.connection_file),'lab_url':server.url,'simulation':True,'pid':__import__('os').getpid(),'web_pid':child.pid}
        (data/'session.json').write_text(json.dumps(session,ensure_ascii=False,indent=2))
        print(json.dumps(session,ensure_ascii=False),flush=True)
        while not stopped.wait(.5):
            if child.poll() is not None: break
    finally:
        if child and child.poll() is None:
            child.terminate()
            try:child.wait(timeout=3)
            except subprocess.TimeoutExpired:child.kill();child.wait()
        server.shutdown();thread.join(2);server.server_close();server.cleanup()

if __name__=='__main__':main()
