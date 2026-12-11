# Dependencies and licenses

Use `requirements.txt` to run from source on CPython 3.11–3.14. Experimental Python 3.15 dependencies are in `requirements-py315.txt`. The Windows installers use a private x64 CPython 3.13 runtime and the wheels pinned by SHA-256 in `requirements-windows-managed.txt`.

| Component | Purpose | Notices |
| --- | --- | --- |
| CPython | Private Windows interpreter | [Python licenses](https://docs.python.org/3.13/license.html) |
| PySide6 Essentials, Shiboken, and Qt modules | Graphical interface and bindings | [Qt for Python licensing](https://doc.qt.io/qtforpython-6/licenses.html) |
| Jedi and Parso | Python analysis and completion | [Jedi](https://pypi.org/project/jedi/0.20.0/), [Parso](https://pypi.org/project/parso/0.8.7/) |
| debugpy | Python debug adapter | [debugpy](https://pypi.org/project/debugpy/1.8.20/) |
| pywinpty | Windows ConPTY integration | [pywinpty](https://pypi.org/project/pywinpty/3.1.2/) |
| Pillow | Development tool for exporting icons and assembling captures | [Pillow](https://pypi.org/project/Pillow/) |

## Qt in the Windows installation

Qt, PySide6 Essentials, and Shiboken 6.10.1 are distributed in their upstream wheels. ExpertIDLE loads the Qt libraries dynamically. The applicable [LGPL-3.0](../licenses/LGPL-3.0-only.txt) and [GPL-3.0](../licenses/GPL-3.0-only.txt) licenses and [third-party notices](https://doc.qt.io/qt-6.10/licenses-used-in-qt.html) cover the corresponding components.

Source code and build instructions are available at these locations.

- [Qt 6.10.1 sources](https://download.qt.io/official_releases/qt/6.10/6.10.1/single/qt-everywhere-src-6.10.1.tar.xz)
- [PySide6 and Shiboken 6.10.1 sources](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.10.1-src/pyside-setup-everywhere-src-6.10.1.tar.xz)
- [Qt for Python build instructions](https://doc.qt.io/qtforpython-6.10/building_from_source/index.html)
- [CPython 3.13.17 sources](https://www.python.org/ftp/python/3.13.17/Python-3.13.17.tar.xz)

To use compatible rebuilt Qt bindings, close ExpertIDLE and locate the active `runtime` directory in `current.json` under the installation directory. Run that runtime's `Scripts\python.exe -m pip install --force-reinstall --no-deps` with the paths to the compatible CPython 3.13 x64 PySide6 Essentials and Shiboken wheels. ExpertIDLE loads the installed libraries on its next start. The ExpertIDLE license allows replacement and reverse engineering to debug modifications to the extent provided by the LGPL.
