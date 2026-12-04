"""Standalone stdlib-only interpreter worker; never imports GUI modules.

The authenticated loopback socket transports control and ordinary Python I/O.
OS-level stdout/stderr remain real pipes, captured separately by the parent.
This is process isolation for responsiveness, NOT a security sandbox.
"""
from __future__ import annotations
import argparse
import ast
import __future__
import linecache
import queue
import _thread
import builtins
import code
import codecs
import importlib
import io
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time
import traceback
import types
from inspection import Inspector
from shell_assist import complete, calltip


class Channel:
    def __init__(self, sock: socket.socket):
        self.sock = sock
        self.lock = threading.RLock()

    def send(self, event: dict) -> None:
        data = (json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8", "replace")
        with self.lock:
            try:
                self.sock.sendall(data)
            except OSError:
                os._exit(0)  # Parent disappeared; do not leave an orphan worker.


class BinaryOutput(io.RawIOBase):
    def __init__(self, output):
        self.output = output
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")

    def write(self, value):
        value = bytes(value)
        text = self.decoder.decode(value)
        if text:
            self.output.write(text)
        return len(value)

    def writable(self):
        return True

    def fileno(self):
        return self.output.fileno()


class Output(io.TextIOBase):
    def __init__(self, channel: Channel, kind: str, original):
        self.channel, self.kind, self.original = channel, kind, original
        self.binary = BinaryOutput(self)

    @property
    def encoding(self):
        return "utf-8"

    @property
    def errors(self):
        return "replace"

    @property
    def buffer(self):
        return self.binary

    def write(self, text):
        if not isinstance(text, str):
            raise TypeError("write() argument must be str")
        for offset in range(0, len(text), 8192):
            self.channel.send({"type": self.kind, "text": text[offset:offset + 8192]})
        return len(text)

    def flush(self):
        pass

    def fileno(self):
        return self.original.fileno()

    def writable(self):
        return True

    def isatty(self):
        return False


class Input:
    def __init__(self, channel: Channel, original):
        self.channel, self.original = channel, original
        self._buffer = None

    def _read(self, method, *args):
        self.channel.send({"type": "state", "state": "input"})
        try:
            return getattr(self.original, method)(*args)
        finally:
            self.channel.send({"type": "state", "state": "busy"})

    def read(self, *args):
        return self._read("read", *args)

    def readline(self, *args):
        return self._read("readline", *args)

    def readlines(self, *args):
        return self._read("readlines", *args)

    @property
    def buffer(self):
        if self._buffer is None:
            self._buffer = Input(self.channel, self.original.buffer)
        return self._buffer

    def __iter__(self):
        return self

    def __next__(self):
        value = self.readline()
        if not value:
            raise StopIteration
        return value

    def __getattr__(self, key):
        return getattr(self.original, key)


class ShellConsole(code.InteractiveConsole):
    """Keep CPython displayhook, tracebacks, future flags and a real namespace."""
    def __init__(self, namespace):
        super().__init__(namespace)
        self.failed = False
        self.serial = 0
        self.future_flags = 0
        self.sources = []
        self.error_location = None

    def showsyntaxerror(self, filename=None):
        self.failed = True
        error = sys.exception()
        if isinstance(error, SyntaxError):
            self.error_location = {'path': error.filename, 'line': error.lineno or 1}
        super().showsyntaxerror(filename)

    def showtraceback(self):
        self.failed = True
        tb = sys.exc_info()[2]
        while tb and tb.tb_next:
            tb = tb.tb_next
        if tb:
            self.error_location = {'path': tb.tb_frame.f_code.co_filename, 'line': tb.tb_lineno}
        super().showtraceback()

    def cell(self, source):
        self.serial += 1
        filename = '<console-%d>' % self.serial
        linecache.cache[filename] = (len(source), None, source.splitlines(True), filename)
        self.sources.append(filename)
        while len(self.sources) > 256:
            linecache.cache.pop(self.sources.pop(0), None)
        try:
            tree = compile(source, filename, 'exec', ast.PyCF_ONLY_AST | self.future_flags, dont_inherit=True)
            compiled = compile(ast.Interactive(body=tree.body), filename, 'single', self.future_flags, dont_inherit=True)
            for feature in __future__.all_feature_names:
                flag = getattr(__future__, feature).compiler_flag
                if compiled.co_flags & flag:
                    self.future_flags |= flag
        except (SyntaxError, OverflowError, ValueError):
            self.showsyntaxerror(filename)
            return
        self.runcode(compiled)


def new_console() -> ShellConsole:
    module = types.ModuleType('__main__')
    module.__dict__.update(__builtins__=builtins, __package__=None, __spec__=None)
    sys.modules['__main__'] = module
    return ShellConsole(module.__dict__)


def serve(port: int, token: str) -> None:
    # A detached launcher or POSIX background job may inherit SIG_IGN for SIGINT.
    # The interactive worker must install its own interrupt handler.
    import signal
    signal.signal(signal.SIGINT, signal.default_int_handler)
    sock = socket.create_connection(("127.0.0.1", port), timeout=8)
    sock.settimeout(None)
    channel = Channel(sock)
    original_out, original_err, original_in = sys.stdout, sys.stderr, sys.stdin
    sys.stdout = Output(channel, "stdout", original_out)
    sys.stderr = Output(channel, "stderr", original_err)
    sys.stdin = Input(channel, original_in)
    sys.displayhook = sys.__displayhook__
    console = new_console()
    inspector = Inspector()
    sys.path[0] = os.getcwd()
    channel.send({"type": "hello", "token": token, "version": sys.version.split()[0],
                  "executable": sys.executable, "cwd": os.getcwd()})
    reader = sock.makefile("rb")
    commands = queue.Queue(maxsize=64)
    executing = threading.Event()
    def receive_commands():
        try:
            for raw in reader:
                if len(raw) > 4 * 1024 * 1024:
                    break
                command = json.loads(raw)
                if command.get('op') == 'interrupt':
                    if executing.is_set():
                        _thread.interrupt_main()
                else:
                    commands.put(command)
        except (OSError, ValueError):
            pass
        finally:
            commands.put({'op': 'shutdown'})
    threading.Thread(target=receive_commands, name='ExpertIDLE-control', daemon=True).start()
    try:
        while True:
            command = commands.get()
            op = command.get("op")
            if op == "shutdown":
                break
            if op == "inspect":
                try:
                    result = inspector.children(command.get("handle"), command.get("offset",0))
                    channel.send({"type":"variables", "request":command.get("request"), **result})
                except BaseException as exc:
                    channel.send({"type":"variables", "request":command.get("request"), "items":[], "error":str(exc)})
                continue
            if op == "namespace":
                channel.send({"type":"namespace", "items":inspector.namespace(console.locals)})
                continue
            if op == 'assist':
                response = {'type':'assist', 'request':command.get('request'),
                            'source':command.get('source',''), 'cursor':command.get('cursor',0)}
                try:
                    response['items'] = complete(response['source'], response['cursor'], console.locals)
                    response['tip'] = calltip(response['source'], response['cursor'], console.locals)
                except Exception:
                    response.update(items=[], tip='')
                channel.send(response)
                continue
            if op not in {"run", "console", "exec", "cell"}:
                channel.send({"type": "error", "text": "Неизвестная команда интерпретатора."})
                continue
            channel.send({"type": "state", "state": "busy"})
            started = time.monotonic()
            more, ok, leave = False, True, False
            console.failed = False
            console.error_location = None
            executing.set()
            try:
                if op == "run":
                    path = Path(command["path"]).resolve()
                    os.chdir(path.parent)
                    sys.path[0] = str(path.parent)
                    sys.argv = [str(path)] + list(command.get("args", []))
                    importlib.invalidate_caches()
                    console = new_console()
                    console.locals["__file__"] = str(path)
                    console.locals["__cached__"] = None
                    source = path.read_bytes()
                    exec(compile(source, str(path), "exec"), console.locals)
                elif op == "exec":
                    exec(compile(command["source"], "<выделение>", "exec"), console.locals)
                elif op == 'cell':
                    console.resetbuffer()
                    console.cell(command['source'])
                    ok = not console.failed
                else:
                    for line in command["source"].split("\n"):
                        more = console.push(line)
                    ok = not console.failed
            except SystemExit as exc:
                if op=='cell':
                    print('Сеанс Python завершён.')
                else:
                    print(f"SystemExit({exc.code!r})", file=sys.stderr if exc.code else sys.stdout)
                console.resetbuffer()
                ok = exc.code in (None, 0)
                leave = op == 'cell'
            except BaseException as exc:
                ok = False
                trace = exc.__traceback__
                traceback.print_exception(type(exc), exc, trace.tb_next if trace else None)
                last = trace
                while last and last.tb_next:
                    last = last.tb_next
                if last:
                    console.error_location = {'path':last.tb_frame.f_code.co_filename, 'line':last.tb_lineno}
                sys.last_exc = exc
                sys.last_type, sys.last_value, sys.last_traceback = type(exc), exc, trace
                console.resetbuffer()
            finally:
                executing.clear()
                # A script may replace sys streams. Restore them for the next command.
                sys.stdout = Output(channel, "stdout", original_out)
                sys.stderr = Output(channel, "stderr", original_err)
                sys.stdin = Input(channel, original_in)
                sys.displayhook = sys.__displayhook__
            channel.send({"type": "state", "state": "ready", "more": more, "ok": ok,
                          "elapsed": time.monotonic() - started, "location": console.error_location})
            if not more:
                channel.send({"type":"namespace", "items":inspector.namespace(console.locals)})
            if leave:
                break
    finally:
        sys.stdout, sys.stderr, sys.stdin = original_out, original_err, original_in
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        sock.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", required=True, type=int)
    args = parser.parse_args()
    serve(args.port, os.environ.pop("EXPERTIDLE_SESSION_TOKEN"))
