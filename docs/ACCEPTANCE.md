# Acceptance matrix

| Area | Command or procedure | Scope |
| --- | --- | --- |
| Storage, drafts, and tab recovery | `python -m unittest tests.test_storage tests.test_welcome` | Temporary profiles and real Qt snapshot recovery |
| Package structure, integrity, and rollback | `python -m unittest tests.test_distribution` and `python tools/build_release.py` | Package format and contents |
| Profile access and saved-path consent | `python -m unittest tests.test_storage tests.test_v3_core.RecoveryTests tests.test_welcome` | Temporary profiles and source file integrity |
| Git trust and background analysis | `python -m unittest tests.test_workbench tests.test_navigation_core tests.test_qt_workbench` | Local operations and trust controls |
| Process-tree termination | `python -m unittest tests.test_worker_manager tests.test_lifecycle` | Windows Job Objects and Linux processes in separate runs |
| Console and interactive indentation | `python -m unittest tests.test_qt_shell_visual` | Qt console keyboard input |
| Time Travel, console, and ConPTY | `python tools/check_windows_execution_motion.py verification/execution` | Windows child processes and actual Qt frames |
| Clean setup with both installers | `python tools/check_managed_setup.py --help` | Windows launch with disposable installation and profile directories |
| Window material and close transitions | `tools/check_windows_material.py`, `tools/check_windows_dialog_handoff.py` | Qt frame buffers and Win32 window states |

Record the version, environment, and command for each release check. Use `PASS`, `FAIL`, `BLOCKED`, and `NOT_RUN` for individual scenarios. PE validation and an actual Windows installation are separate checks.
