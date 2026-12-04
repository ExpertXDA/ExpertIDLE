"""Verify the shipped managed Python installers using disposable Windows profiles."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.inspect_installer import resources


WORKER_CHECK = """
import sys
from pathlib import Path
package=Path(sys.argv[1])
sys.path.insert(0,str(package))
from windows import install_worker
install_worker.register_windows=lambda *args:None
install_worker.unregister_failed_install=lambda *args:None
sys.argv=[sys.argv[0],*sys.argv[2:]]
raise SystemExit(install_worker.main())
"""


def run(command,env,timeout):
    process=subprocess.run([str(value) for value in command],env=env,encoding='utf-8',
                           errors='replace',capture_output=True,timeout=timeout)
    if process.returncode:
        raise RuntimeError(f'Exit {process.returncode}: {process.stdout} {process.stderr}')
    return process.stdout.strip()


def check(executable):
    with tempfile.TemporaryDirectory(prefix='ExpertIDLE-managed-check-') as name:
        temporary=Path(name)
        profile=temporary/'profile'
        bundle=temporary/'bundled-runtime.zip'
        bootstrap=temporary/'bootstrap.ps1'
        package=temporary/'app'
        destination=temporary/'ExpertIDLE IDE'
        worker=temporary/'worker.ini'
        status=temporary/'status.json'
        cancel=temporary/'cancel.request'
        items=resources(executable)
        mode=items[(10,206,0x409)].decode('ascii')
        (temporary/'update.eidupdate').write_bytes(items[(10,200,0x409)])
        bootstrap.write_bytes(items[(10,201,0x409)])
        if mode=='offline':
            bundle.write_bytes(items[(10,205,0x409)])
        del items
        environment=os.environ.copy()
        system=Path(os.environ['SystemRoot'])/'System32'
        ps_home=system/'WindowsPowerShell/v1.0'
        environment.update(EXPERTIDLE_CONFIG_DIR=str(profile),LOCALAPPDATA=str(temporary/'local'),
                           PATH=str(system),PSMODULEPATH=str(ps_home/'Modules'),PIP_CONFIG_FILE=os.devnull)
        if mode=='offline':
            environment.update(HTTPS_PROXY='http://127.0.0.1:9',HTTP_PROXY='http://127.0.0.1:9',NO_PROXY='')
        powershell=[ps_home/'powershell.exe','-NoProfile',
                    '-NonInteractive','-ExecutionPolicy','Bypass','-File']
        run([*powershell,bootstrap,'-Root',temporary],environment,90)
        args=[*powershell,package/'windows/setup_provision.ps1','-Package',package,
              '-Destination',destination,'-Status',status,'-NativeStatus',worker,
              '-CancelFile',cancel,'-Mode',mode.capitalize(),'-PrepareOnly']
        if mode=='offline':
            args.extend(['-Bundle',bundle])
        python=Path(run(args,environment,180))
        assert python.is_relative_to(profile/'managed-python') and python.is_file()
        version=run([python,'-I','--version'],environment,15)
        install=[python,'-I','-X','utf8','-c',WORKER_CHECK,package,
                 '--package',package,'--destination',destination,'--status',status,
                 '--native-status',worker,'--cancel-file',cancel,'--managed-runtime']
        if mode=='offline':
            wheelhouse=next(temporary.glob('deps-*/wheelhouse'))
            install.extend(['--wheelhouse',wheelhouse])
        try:
            run(install,environment,360)
        except RuntimeError as error:
            log=profile/'install.log'
            detail=log.read_text(encoding='utf-8') if log.exists() else ''
            raise RuntimeError(str(error)+'\n'+detail[-7000:]) from error
        assert json.loads(status.read_text(encoding='utf-8'))['status']=='done'
        host=json.loads((profile/'native-host-check.json').read_text(encoding='utf-8'))
        assert host['status']=='PASS' and Path(host['process_image']).name=='ExpertIDLE.exe'
        assert (destination/'ExpertIDLE.exe').is_file()
        return {'status':'PASS','exe':executable.name,'mode':mode,'python':version,
                'activation':'PASS','native_host':'PASS','windows_registration':'NOT_RUN'}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('installer',type=Path)
    args=parser.parse_args()
    if os.name!='nt':
        parser.error('This check requires Windows.')
    print(json.dumps(check(args.installer),indent=2))


if __name__=='__main__':
    main()
