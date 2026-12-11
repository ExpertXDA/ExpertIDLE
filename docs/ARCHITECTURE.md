# Architecture

## Startup and the workspace

From source, `run.py` starts the application. On Windows, the installed `ExpertIDLE.exe` loads its private CPython runtime through `Py_Main`. `windows/runtime_host.py` selects the active release's environment and passes it the launch arguments. Qt runs on the main thread.

`expertidle/qtui/window.py` connects commands, tabs, panels, and services. `WorkspaceSession` schedules snapshots and restores tabs. On a clean exit it waits for the drafts to be written before the window's closing transition. `RecoveryStore` validates snapshots and keeps two generations, while `SnapshotService` writes them in order. `documents.py` and `storage.py` handle encodings, on-disk conflicts, and atomic saves.

## Execution and tools

| Subsystem | Boundary |
| --- | --- |
| Python console | `kernel.py` starts a separate interpreter through `worker.py`. Control messages and user output use separate channels. |
| Analysis | `analysis_service.py` and `analysis_worker.py` run outside Qt. Responses are matched to the current buffer revision. |
| Terminal | `qtui/terminal.py` manages the panel and renders visible lines. `processes.py` connects to ConPTY or PTY, and `terminal_screen.py` stores the ANSI screen and scrollback. |
| Debugger | `debugger.py` controls debugpy through DAP. The target program runs in a separate process. |
| Time Travel | `trace_recorder.py` records execution and `trace_service.py` serves event pages and selected frames. The viewer reads the [recording](TRACE_FORMAT.md). |
| Tests, environments, and formatting | `test_service.py`, `environment_service.py`, and `workbench_service.py` execute explicit requests in child processes. |

The window sends work to background components and receives results through queues or Qt signals. The terminal, execution workers, test runner, and Time Travel recorder start on demand. Opening a folder indexes files. Project code runs when you request it.

## Storage and updates

`versions/` contains application releases and `runtimes/` contains their environments. `windows/install_worker.py` prepares a new version. `distribution.py` validates the package and switches `current.json` atomically. Updates preserve user buffers and project files.

See the [trace format](TRACE_FORMAT.md), [installation guide](INSTALLATION.md), and [worker protocol](WORKER_PROTOCOL.md) for format and process details.
