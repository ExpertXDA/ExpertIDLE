"""Build the update package, source archive, and Windows installers."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from expertidle import __version__
from expertidle.distribution import MANIFEST, inspect_archive, sha256
from expertidle.storage import atomic_write

PROJECT_FILES = (
    'LICENSE.txt', 'NOTICE', 'README.md', 'CHANGELOG.md',
    'licenses/GPL-3.0-only.txt', 'licenses/LGPL-3.0-only.txt',
    'requirements.txt', 'requirements-py315.txt', 'requirements-windows-managed.txt',
    'run.py', 'docs/INSTALLATION.md', 'docs/DEPENDENCIES.md',
    'docs/CODE_SIGNING.md', 'docs/PRIVACY.md',
)
WINDOWS_RUNTIME = (
    'windows/ExpertIDLE.exe', 'windows/ExpertIDLE.SetupHost.exe',
    'windows/discovery.ps1', 'windows/host_probe.py', 'windows/install_worker.py',
    'windows/launch.pyw', 'windows/local_bootstrap.ps1', 'windows/managed-python.json',
    'windows/runtime_host.py', 'windows/setup.ps1', 'windows/setup_discover.ps1',
    'windows/setup_provision.ps1', 'windows/setup_python_probe.py',
    'windows/uninstall_cleanup.py', 'windows/update_ui.py',
)
DEVELOPER_FILES = (
    '.gitattributes', '.gitignore', 'CONTRIBUTING.md', 'SECURITY.md',
    '.github/workflows/windows-release.yml', '.github/signpath/windows-installers.xml',
    'requirements-test.txt', 'bootstrap.py', 'diagnostics.py',
    'DIAGNOSTICS.cmd', 'INSTALL.cmd', 'RUN_TESTS.cmd', 'SETUP_ExpertIDLE.cmd',
    'START.sh', 'START_ExpertIDLE.cmd', 'VISUAL_CHECK.cmd', 'WINDOWS_VISUAL_CHECK.cmd',
    'docs/ACCEPTANCE.md', 'docs/ARCHITECTURE.md', 'docs/FIRST_RUN.md',
    'docs/TRACE_FORMAT.md', 'docs/WORKER_PROTOCOL.md',
    'docs/trace-schema.json', 'docs/trace-archive-schema.json',
)


def collect(folder, suffixes, *, excluded=()):
    return {
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / folder).rglob('*')
        if path.is_file() and path.suffix in suffixes
        and not set(path.relative_to(ROOT / folder).parts).intersection(excluded)
    }


def application_files():
    return (
        set(PROJECT_FILES)
        | collect('expertidle', {'.py', '.json'}, excluded={'__pycache__'})
        | collect('assets', {'.ico', '.png', '.svg', '.json'})
        | collect('examples', {'.py'})
    )


def payload():
    return application_files() | set(WINDOWS_RUNTIME)


def source_files():
    windows = collect(
        'windows', {'.c', '.h', '.py', '.pyw', '.cs', '.xaml', '.ps1', '.in', '.json', '.manifest'},
        excluded={'build', 'build-native', 'build-msvc', 'build-single', '__pycache__'},
    )
    return (
        application_files() | set(DEVELOPER_FILES) | windows
        | collect('tests', {'.c', '.py', '.json', '.txt'}, excluded={'__pycache__'})
        | collect('tools', {'.py', '.ps1'}, excluded={'__pycache__'})
        | collect('docs/legacy-wpf', {'.md', '.cs'})
    )


def fingerprint(names):
    results = {}
    for name in sorted(names):
        path = ROOT / name
        if path.is_symlink() or path.resolve() != path or not path.is_file():
            raise ValueError(f'Missing or linked release input: {name}')
        results[name] = sha256(path)
    return results


def write_zip(path, files, extra, *, prefix=''):
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in files:
            archive.write(ROOT / name, prefix + name)
        for name, value in extra.items():
            archive.writestr(prefix + name, json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=ROOT / 'dist')
    parser.add_argument('--runtime-input', type=Path, help='Build both installers using the offline runtime inputs.')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--skip-exe', action='store_true', help='Build the two archives only.')
    mode.add_argument('--online-only', action='store_true', help='Build the Online installer without an offline bundle.')
    args = parser.parse_args()
    if args.runtime_input is not None and (args.skip_exe or args.online_only):
        parser.error('--runtime-input builds both installers')
    args.out.mkdir(parents=True, exist_ok=True)

    installed = fingerprint(payload())
    source = fingerprint(source_files())
    info = {
        'schema': 1, 'product': 'ExpertIDLE', 'version': __version__,
        'requires_python': '>=3.11,<3.16', 'platform': 'windows-x64',
        'channel': 'preview' if '-' in __version__ else 'stable', 'files': installed,
    }
    stem = f'ExpertIDLE-{__version__}'
    update = args.out / f'{stem}.eidupdate'
    write_zip(update, installed, {MANIFEST: info})
    inspect_archive(update)
    # The local recovery launcher consumes the same manifest as the installer.
    atomic_write(ROOT / MANIFEST, (json.dumps(info, ensure_ascii=False, indent=2) + '\n').encode())

    sources = args.out / f'{stem}-Sources.zip'
    write_zip(sources, source, {'SOURCE-MANIFEST.json': source}, prefix=f'{stem}/')

    outputs = [update, sources]
    if not args.skip_exe:
        from tools.build_single_installer import build
        from tools.inspect_installer import inspect

        if args.runtime_input:
            flavors = ('online', 'offline')
        elif args.online_only:
            flavors = ('online',)
        else:
            flavors = ('legacy',)
        for flavor in flavors:
            suffix = '' if flavor == 'legacy' else f'-{flavor.capitalize()}'
            installer = args.out / f'{stem}-Setup{suffix}.exe'
            build(update, installer, mode=flavor, inputs=args.runtime_input)
            inspect(installer, update)
            outputs.append(installer)

    checksums = {path.name: sha256(path) for path in outputs}
    (args.out / f'{stem}-SHA256.txt').write_text(
        ''.join(f'{digest}  {name}\n' for name, digest in checksums.items()), encoding='ascii'
    )
    print(json.dumps({
        'files': [str(path) for path in outputs],
        'payload_files': len(installed), 'source_files': len(source), 'sha256': checksums,
    }, indent=2))


if __name__ == '__main__':
    main()
