"""Non-destructive native installer evidence capture, without Computer Use.

Run this on Windows with the exact emitted Setup.exe. It does NOT install, alter
registration, change display settings, or touch the active user's projects.
A separate disposable Windows VM is required for full INS-010/011/022 acceptance.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import time


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--installer',required=True,type=Path)
    p.add_argument('--output',required=True,type=Path)
    args=p.parse_args();args.output=args.output.resolve();args.output.mkdir(parents=True,exist_ok=True)
    result={'schema':1,'platform':platform.platform(),'status':'NOT_RUN','computer_use':False,
            'installation_performed':False,'physical_mixed_dpi':'NOT_RUN','presented_fps':'NOT_RUN',
            'windows_install_update_rollback':'NOT_RUN'}
    target=args.output/'stage0-windows-report.json'
    if os.name!='nt':
        result.update(status='BLOCKED',reason='Requires an actual Windows desktop session. No Windows results inferred from Linux.')
        target.write_text(json.dumps(result,indent=2));return 2
    try:
        exe=args.installer.resolve(strict=True)
        result.update(installer=exe.name,installer_sha256=hashlib.sha256(exe.read_bytes()).hexdigest())
        start=time.monotonic()
        completed=subprocess.run([str(exe),'--self-test',str(args.output)],timeout=150,capture_output=True)
        result.update(exit_code=completed.returncode,elapsed_seconds=round(time.monotonic()-start,3))
        evidence=json.loads((args.output/'native-ui-report.json').read_text(encoding='utf-8'))
        result['native']=evidence
        frames=sorted(args.output.glob('native-*.bmp'))
        result['frames']={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in frames}
        same_pid=evidence.get('pid')==evidence.get('window_pid') and isinstance(evidence.get('pid'),int)
        owned=evidence.get('process_image_name') in ('ExpertIDLE.SetupHost.exe',exe.name)
        good=(completed.returncode==0 and evidence.get('status')=='CAPTURED' and len(frames)==18 and same_pid and owned)
        result.update(status='PASS' if good else 'FAIL',scope='Native process ownership + own-window captures; not installation or artistic acceptance.')
        if not good:result['reason']='Expected 18 own-window captures and measured matching host/window PID.'
    except Exception as exc:
        result.update(status='FAIL',reason=str(exc))
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return 0 if result['status']=='PASS' else 1


if __name__=='__main__':raise SystemExit(main())
