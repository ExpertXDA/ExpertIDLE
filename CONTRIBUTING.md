# Contributing to ExpertIDLE

Create a virtual environment and install the dependencies from the [README](README.md). Install `requirements-test.txt` as well for image exports and Windows builds.

```sh
python -m pip install -r requirements-test.txt
python -m compileall -q run.py expertidle windows tools
python -m unittest tests.test_storage tests.test_distribution
```

Run Qt checks with `python tools/run_tests.py --gui`. Add `--module <name>` to target the area you changed. See the [acceptance matrix](docs/ACCEPTANCE.md) for checks that require a Windows desktop.

## Windows x64 builds

Install MSVC Build Tools or clang with lld-link. Build the native launchers before packaging the Online installer, update, and sources.

```sh
python tools/build_windows_launchers.py
python tools/build_release.py --out dist --online-only
```

To build both installers, replace `--online-only` with `--runtime-input <directory>`. The directory must contain `python.zip` and a `wheelhouse/` of the pinned Windows x64 wheels. The build checks them against `windows/managed-python.json` and `requirements-windows-managed.txt`. Consult the [dependency terms](docs/DEPENDENCIES.md) before distributing an Offline installer.

Use a new version number when the distributed payload changes. Test storage, recovery, and execution changes with a temporary profile. Record the commit and environment for acceptance checks.

For releases, follow the [first-run checklist](docs/FIRST_RUN.md) and [code signing policy](docs/CODE_SIGNING.md).
