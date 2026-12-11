# Install ExpertIDLE

## Windows x64

| File | Purpose |
| --- | --- |
| `Setup-Offline.exe` | Installs from a bundled CPython 3.13 runtime and dependency wheels. |
| `Setup-Online.exe` | Fetches missing components from Python.org and PyPI. |
| `.eidupdate` | Updates an existing installation. |
| `Sources.zip` | Contains the source code, documentation, and build tools. |
| `SHA256.txt` | Lists checksums for the release assets. |

Both installers use a private runtime and install under your user account, normally at `%LOCALAPPDATA%\Programs\ExpertIDLE`. Setup detects registered installations and lets you select an existing one. See the [code signing policy](CODE_SIGNING.md) for installer signatures.

## Update and roll back

1. Save your work. Open **Help → Install update…**, select the `.eidupdate` file, and confirm closing the app for installation.
2. To switch back, choose **Help → Roll back to the previous version…**. Rollback switches the installed application and runtime while preserving your profile and project files.

An update is a ZIP archive with a `release.json` manifest and per-file SHA-256 hashes. Download packages from a trusted source, such as the [official releases](https://github.com/ExpertXDA/ExpertIDLE/releases). To migrate a preview installation, run a current Setup EXE and select the existing installation.

## Profile, projects, and logs

On Windows the profile is usually in `%LOCALAPPDATA%\ExpertIDLE`. On Linux it is in `${XDG_CONFIG_HOME:-~/.config}/expertidle`. Use `EXPERTIDLE_CONFIG_DIR` to choose another directory, for example when testing.

Recovery snapshots store buffer text locally. At startup, allow access only to saved paths you recognize. If you decline, ExpertIDLE can reopen the saved text as a draft. Open **Help → Open log folder** for diagnostics.

Keep projects outside the installation directory. Uninstall preserves the separate profile and removes files inside the installation directory.

On Linux, run `python run.py` from your virtual environment. For a file-based installation use `python windows/install_worker.py --package <package> --destination <installation-directory> --status <json>`. See the [build guide](../CONTRIBUTING.md) to create the Windows EXEs.
