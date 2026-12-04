"""Assemble current-run summaries only from actual machine-readable evidence."""
from pathlib import Path
import collections, hashlib, json, platform, sys, shutil
ROOT=Path(__file__).resolve().parents[1]

def main():
    evidence=ROOT/'verification/qt9';evidence.mkdir(parents=True,exist_ok=True)
    result=json.loads((ROOT/'verification/local/results.json').read_text())
    if not result['success']:raise RuntimeError('Cannot publish successful report from failed run')
    for f in ('results.json','tests.log'):shutil.copy2(ROOT/'verification/local'/f,evidence/f)
    modules=collections.Counter('.'.join(c['id'].split('.')[:2]) for c in result['cases'])
    suite=[]
    for scale in (1,1.25,1.5,1.75,2,2.5):
        data=json.loads((evidence/f'dpi-{scale:g}/report.json').read_text());suite.append(data)
        if data['status']!='CAPTURED' or data['errors']:raise RuntimeError(f'Bad DPI scenario {scale}')
    (evidence/'visual-suite.json').write_text(json.dumps({'status':'CAPTURED','scenarios':suite,'images':sum(len(x['shots']) for x in suite),'scope':'Qt offscreen renders, not native physical-monitor/DWM evidence'},ensure_ascii=False,indent=2))
    platform_data={'platform':platform.platform(),'python':sys.version,'qt_backend':'offscreen','windows_exe':'NOT_RUN','powershell_wpf':'NOT_RUN','registry':'NOT_RUN','windows_update_rollback':'NOT_RUN','dwm_physical_dpi':'NOT_RUN','conpty':'NOT_RUN','python315':'NOT_RUN','presented_fps':'NOT_RUN','digital_signature':False,'computer_use':False}
    (evidence/'native-platform-status.json').write_text(json.dumps(platform_data,ensure_ascii=False,indent=2))
    code={}
    for folder in ('expertidle','windows','tools','tests'):
        for p in (ROOT/folder).rglob('*'):
            if p.is_file() and p.suffix in {'.py','.pyw','.c','.cs','.ps1','.xaml','.in'} and not any(v in p.parts for v in ('build','build-single','__pycache__')):code[p.relative_to(ROOT).as_posix()]=hashlib.sha256(p.read_bytes()).hexdigest()
    (evidence/'source-code-sha256.json').write_text(json.dumps(code,indent=2))
    print(json.dumps({'tests':result['tests_run'],'modules':modules,'images':sum(len(x['shots']) for x in suite)},indent=2))
if __name__=='__main__':main()
