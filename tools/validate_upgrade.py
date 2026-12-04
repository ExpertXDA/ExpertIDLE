"""Exercise real release archives and update state on a temporary filesystem.
This does NOT execute Windows GUI/venv/registration; that gate is separate.
"""
from pathlib import Path
import argparse
import hashlib
import json
import platform
import sys
import tempfile
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from expertidle.distribution import extract_archive,stage_release,activate,rollback,load_state,verify_directory,inspect_archive

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--old',required=True,type=Path);ap.add_argument('--new',required=True,type=Path);ap.add_argument('--report',required=True,type=Path);args=ap.parse_args()
    checks=[]
    with tempfile.TemporaryDirectory(prefix='ExpertIDLE-upgrade-') as td:
        root=Path(td);installed=root/'installed';profile=root/'profile';profile.mkdir()
        data={'settings.json':'{"font_size":17,"qt_layouts":{"custom":"saved"}}','recovery-a.json':'{"unsaved":"print(42)"}','console-session.json':'{"schema":1,"history":["x=42"],"draft":"for i in range(3):\\n    "}','outside-project/main.py':'print("не изменять")\n'}
        for name,text in data.items():
            file=profile/name;file.parent.mkdir(parents=True,exist_ok=True);file.write_text(text,encoding='utf-8')
        def snapshot():return {p.relative_to(profile).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in profile.rglob('*') if p.is_file()}
        before=snapshot();old=extract_archive(args.old,root/'old');new=extract_archive(args.new,root/'new');checks.append('Both real archives verified and extracted by manifest/SHA-256')
        runtime=installed/'runtimes'/'fixture';runtime.mkdir(parents=True)
        # Establish install marker before adding the stand-in runtime directory.
        runtime.rmdir();runtime.parent.rmdir();installed.rmdir()
        _,old_release=stage_release(root/'old',installed);runtime.mkdir(parents=True)
        old_entry={'version':old['version'],'release':old_release.relative_to(installed).as_posix(),'runtime':'runtimes/fixture','base_python':sys.executable}
        activate(installed,old_entry);assert load_state(installed)['version']==old['version']
        _,new_release=stage_release(root/'new',installed)
        new_entry={**old_entry,'version':new['version'],'release':new_release.relative_to(installed).as_posix()}
        activate(installed,new_entry);assert load_state(installed)['version']==new['version'];checks.append(f"Activation switches {old['version']} -> {new['version']} and retains previous entry")
        assert snapshot()==before;checks.append('Settings, recovery, shell history/draft and external project bytes unchanged')
        verify_directory(old_release);verify_directory(new_release);checks.append('Both installed release payloads still pass hash verification')
        rollback(installed);assert load_state(installed)['version']==old['version'];assert snapshot()==before;checks.append(f"Rollback restores {old['version']} without changing user data")
        rollback(installed);assert load_state(installed)['version']==new['version'];checks.append(f"Return to {new['version']} after rollback succeeds")
        _,same=stage_release(root/'new',installed);assert same==new_release;checks.append('Reapplying identical release is idempotent')
    report={'status':'PASS','from':old['version'],'to':new['version'],'checks':checks,'scope':'Actual update archives + filesystem core on '+platform.platform()+'; fixture runtime directory, no dependency install, GUI or registration.','windows_end_to_end':'NOT_RUN','computer_use':False}
    args.report.parent.mkdir(parents=True,exist_ok=True);args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');print(json.dumps(report,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
