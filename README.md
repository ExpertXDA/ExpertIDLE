# ExpertIDLE

ExpertIDLE is a local Python IDE built with Qt. Its workspace includes a code editor, an interactive Python console, a terminal, a debugger, and Time Travel for inspecting recorded execution.

Developed by **ExpertX_DA**. Licensed under [Apache 2.0](LICENSE.txt).

## Install on Windows

Download an x64 installer from [GitHub Releases](https://github.com/ExpertXDA/ExpertIDLE/releases/latest).

| File | Use |
| --- | --- |
| `Setup-Offline.exe` | Installs with the bundled CPython and dependencies. |
| `Setup-Online.exe` | Downloads missing runtime components during setup. |
| `.eidupdate` | Updates an existing installation from the Help menu. |
| `Sources.zip` and `SHA256.txt` | Source archive and checksums for the release assets. |

Both installers manage a private runtime. A system-wide Python installation is optional. [Installation, updates, and rollback](docs/INSTALLATION.md)

## Use the workspace

- **F5** runs the current Python file with the selected interpreter.
- **Ctrl+J** opens the Python console. **Ctrl+Enter** submits a multiline cell.
- **Ctrl+F5** starts the debugger. The Debug menu can also record a run for Time Travel, where you can inspect steps, stack frames, and values.
- **Ctrl+Shift+P** opens the command palette. **Ctrl+,** opens settings, including themes and reduced motion. **F1** opens help.

ExpertIDLE stores unsaved buffers in a separate local recovery profile. When restoring a session it asks before reopening a path from that profile. You can reopen saved text as a draft. Use Save to write edits to the source file.

## Run from source

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py examples/hello.py
```

On Linux, use `python3` to create the environment and run `.venv/bin/python`. The source configuration supports CPython 3.11–3.14 and has a separate experimental [3.15 requirements file](requirements-py315.txt). [Dependencies and licenses](docs/DEPENDENCIES.md)

## Development

[Build and contribution guide](CONTRIBUTING.md) · [Architecture](docs/ARCHITECTURE.md) · [Acceptance checks](docs/ACCEPTANCE.md) · [Changelog](CHANGELOG.md)

## Code signing policy

See the [code signing policy](docs/CODE_SIGNING.md) and [privacy policy](docs/PRIVACY.md). Project credits are in [NOTICE](NOTICE). Bundled dependencies retain their own licenses.
