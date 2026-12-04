"""Create the EXE installer, local update, and a separate source archive.

Compact installation payloads contain no video dumps or Python/Qt runtimes.
The source archive contains every maintained source and build/test script, but
no executable binaries, wheels, bundled font files or personal profiles.
"""
from __future__ import annotations
import argparse,hashlib,json,sys,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from expertidle import __version__
from expertidle.distribution import verify_directory,inspect_archive


def verification_dir() -> Path:
    return ROOT/'verification'/'installer-ui'


def payload():
    roots=['expertidle','windows','assets','examples','tests','tools','docs']
    allowed={'.py','.pyw','.ps1','.cs','.xaml','.c','.exe','.svg','.ico','.png','.md','.txt','.json','.in','.manifest','.h'}
    paths=[]
    for name in roots:
        for p in (ROOT/name).rglob('*'):
            if p.is_file() and p.suffix in allowed and not any(part in ('__pycache__','build','build-single','build-native','legacy-wpf') for part in p.relative_to(ROOT).parts):paths.append(p)
    paths.extend(p for p in ROOT.iterdir() if p.is_file() and p.name not in ('release.json','MANIFEST.sha256') and p.suffix in ('.py','.exe','.md','.txt','.cmd','.sh'))
    paths.append(ROOT/'verification/REPORT.md')
    verdir=verification_dir()
    for name in ('results.json','tests.log','visual-suite.json','motion-benchmark.json','update-validation.json','native-platform-status.json','visual-review.json','source-code-sha256.json','tested-runtime-sha256.json','first-run-lifecycle.json','linux-native-host-proof.json','formatter-probe.json','evidence-summary.json','diagnosis.json','precompiled-host-check.json','runtime-integrity.json','acceptance.json','paint-adapter-report.json','first-paint-state.json'):
        p=verdir/name
        if p.is_file():paths.append(p)
    return sorted(set(paths))


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--out',type=Path,default=ROOT.parent);ap.add_argument('--skip-exe',action='store_true');ap.add_argument('--runtime-input',type=Path);a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    paths=payload();files={p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    info={'schema':1,'product':'ExpertIDLE','version':__version__,'requires_python':'>=3.11,<3.16','platform':'windows-x64','channel':'preview','files':files}
    (ROOT/'release.json').write_text(json.dumps(info,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');verify_directory(ROOT)
    update=a.out/f'ExpertIDLE-{__version__}.eidupdate'
    with zipfile.ZipFile(update,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for p in [*paths,ROOT/'release.json']:z.write(p,p.relative_to(ROOT).as_posix())
    inspect_archive(update)
    source=a.out/f'ExpertIDLE-{__version__}-Sources.zip'
    source_files=[p for p in paths if p.suffix.lower() not in ('.exe','.dll','.whl','.pyd','.ttf','.otf','.woff','.woff2')]
    # Diagnostic history belongs in the developer archive, not the installer.
    history_dir=verification_dir()/'history'
    if history_dir.exists():
        source_files+=sorted(p for p in history_dir.glob('*') if p.is_file() and p.suffix in ('.log','.json') and not any(word in p.name for word in ('build','package','upgrade')))
    source_files+=sorted(p for p in (ROOT/'docs/legacy-wpf').rglob('*') if p.is_file())
    source_files=sorted(set(source_files))
    with zipfile.ZipFile(source,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for p in source_files:z.write(p,'ExpertIDLE-'+__version__+'/'+p.relative_to(ROOT).as_posix())
        z.writestr('ExpertIDLE-'+__version__+'/SOURCE-MANIFEST.json',json.dumps({p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in source_files},ensure_ascii=False,indent=2))
    outputs=[update,source]
    if not a.skip_exe:
        from tools.build_single_installer import build
        from tools.inspect_installer import inspect
        flavors = ('online','offline') if a.runtime_input else ('legacy',)
        installers = []
        for flavor in flavors:
            suffix = '' if flavor == 'legacy' else '-'+flavor.capitalize()
            exe = a.out/f'ExpertIDLE-{__version__}-Setup{suffix}.exe'
            build(update,exe,mode=flavor,inputs=a.runtime_input)
            inspect(exe,update)
            installers.append(exe)
        outputs[:0] = installers
    checksums={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in outputs}
    (a.out/f'ExpertIDLE-{__version__}-SHA256.txt').write_text('\n'.join(v+'  '+k for k,v in checksums.items())+'\n')
    print(json.dumps({'outputs':[str(p) for p in outputs],'payload_files':len(files),'source_files':len(source_files),'sha256':checksums},indent=2))

if __name__=='__main__':main()
