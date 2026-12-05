"""Threaded process supervision. No GUI toolkit is imported by this module."""
from __future__ import annotations
import codecs
from concurrent.futures import ThreadPoolExecutor
import hmac
import json
import os
from pathlib import Path
import queue
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
from .process_owner import spawn_owned


def default_interpreter() -> str:
    executable = os.environ.get("EXPERTIDLE_PYTHON", sys.executable)
    if os.name == "nt" and Path(executable).name.lower() == "pythonw.exe":
        executable = str(Path(executable).with_name("python.exe"))
    return executable


class Kernel:
    def __init__(self):
        self.events: queue.Queue[tuple[int, dict]] = queue.Queue(maxsize=256)
        self.generation = 0
        self.process: subprocess.Popen | None = None
        self.connection: socket.socket | None = None
        self.server: socket.socket | None = None
        self.lock = threading.Lock()
        self.connection_lock = threading.Lock()
        self.state = "offline"
        self.eof_sent = False
        self.started_at = 0.0
        self.threads = []

    def _emit(self, generation: int, event: dict) -> None:
        while generation == self.generation:
            try:
                self.events.put((generation, event), timeout=.2)
                return
            except queue.Full:
                continue

    def start(self, interpreter: str, cwd: Path) -> None:
        self.stop()
        self._start(interpreter, cwd)

    def _start(self, interpreter: str, cwd: Path) -> None:
        generation = self.generation
        token = secrets.token_hex(32)
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(4)
        server.settimeout(.5)
        self.server = server
        env = os.environ.copy()
        env.update(EXPERTIDLE_SESSION_TOKEN=token, PYTHONIOENCODING="utf-8",
                   PYTHONUNBUFFERED="1", PYTHON_COLORS="0")
        worker = Path(__file__).with_name("worker.py")
        kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
        try:
            process = spawn_owned([interpreter, "-u", "-X", "utf8", str(worker),
                                        "--port", str(server.getsockname()[1])],
                                       cwd=str(cwd), env=env, stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs)
        except OSError:
            server.close()
            self.server = None
            self.state = "offline"
            raise
        self.process, self.eof_sent = process, False
        self.state, self.started_at = "starting", time.monotonic()
        def launch(target,args):
            thread=threading.Thread(target=target,args=args,daemon=True)
            self.threads.append(thread);thread.start()
        launch(self._accept,(generation,server,token))
        for kind, stream in (("stdout", process.stdout), ("stderr", process.stderr)):
            launch(self._pipe,(generation,stream,kind))
        launch(self._wait,(generation,process,tuple(self.threads)))

    def _accept(self, generation, server, token):
        deadline = time.monotonic() + 10
        try:
            while generation == self.generation and time.monotonic() < deadline:
                try:
                    conn, _ = server.accept()
                except socket.timeout:
                    continue
                conn.settimeout(2)
                reader = conn.makefile("rb")
                try:
                    raw = reader.readline(65536)
                    hello = json.loads(raw)
                    if not (hello.get("type") == "hello" and isinstance(hello.get("token"), str)
                            and hmac.compare_digest(hello["token"], token)):
                        reader.close(); conn.close(); continue
                except (OSError, ValueError):
                    reader.close(); conn.close(); continue
                conn.settimeout(None)
                with self.connection_lock:
                    if generation != self.generation:
                        reader.close(); conn.close(); return
                    self.connection = conn
                hello.pop("token", None)
                self._emit(generation, hello)
                try:
                    for raw in reader:
                        if len(raw) > 4 * 1024 * 1024:
                            raise ValueError("Слишком большое сообщение интерпретатора")
                        event = json.loads(raw)
                        if not isinstance(event, dict):
                            raise ValueError("Некорректное сообщение интерпретатора")
                        self._emit(generation, event)
                finally:
                    reader.close(); conn.close()
                return
            if generation == self.generation:
                self._emit(generation, {"type": "error", "text": "Интерпретатор не подключился за 10 секунд. Проверь путь к Python."})
                if self.process:
                    self.process.kill()
        except (OSError, ValueError) as exc:
            if generation == self.generation:
                self._emit(generation, {"type": "error", "text": str(exc)})
        finally:
            server.close()

    def _pipe(self, generation, stream, kind):
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        try:
            while True:
                data = stream.read1(8192)
                if not data:
                    break
                text = decoder.decode(data)
                if text:
                    self._emit(generation, {"type": kind, "text": text})
            tail = decoder.decode(b"", final=True)
            if tail:
                self._emit(generation, {"type": kind, "text": tail})
        except (OSError, ValueError):
            pass
        finally:
            stream.close()

    def _wait(self, generation, process, readers):
        result = process.wait()
        # Give the readers a chance to deliver the last traceback before exit.
        # A child may still hold a pipe open, so this must have a deadline.
        deadline = time.monotonic() + .5
        for reader in readers:
            reader.join(timeout=max(0, deadline - time.monotonic()))
        self._emit(generation, {"type": "exit", "code": result})

    def drain(self, limit: int = 80, output_limit: int | None = None) -> list[dict]:
        result = []
        output_size = 0
        for _ in range(limit):
            try:
                generation, event = self.events.get_nowait()
            except queue.Empty:
                break
            if generation == self.generation:
                if event["type"] == "hello":
                    self.state = "ready"
                elif event["type"] == "state":
                    self.state = event["state"]
                elif event["type"] in {"exit", "error"}:
                    self.state = "offline"
                result.append(event)
                if event['type'] in {'stdout', 'stderr'} and output_limit is not None:
                    output_size += len(event.get('text', ''))
                    if output_size >= output_limit:
                        break
        return result

    def send(self, command: dict) -> None:
        self._send(command)
        if command.get("op") not in {"inspect", "namespace", "assist", "interrupt"}: self.state = "busy"

    def _send(self, command: dict) -> None:
        connection = self.connection
        if connection is None:
            raise RuntimeError("Интерпретатор ещё не подключён.")
        raw = (json.dumps(command, ensure_ascii=False) + "\n").encode("utf-8")
        with self.lock:
            connection.sendall(raw)

    def interrupt(self) -> bool:
        """Interrupt Python without throwing away the namespace.

        Windows control messages interrupt Python bytecode; a native call may
        only release afterwards. Force-stop remains a separate explicit action.
        """
        if not self.process or self.process.poll() is not None:
            return False
        if self.state not in ('busy', 'input'):
            return False
        if os.name != 'nt':
            self.process.send_signal(signal.SIGINT)
        else:
            self.send({'op':'interrupt'})
            if self.state == 'input':
                # Wake the pipe reader so it can observe pending KeyboardInterrupt.
                self.write_input('')
        return True

    def write_input(self, text: str) -> None:
        if self.eof_sent or self.process is None or self.process.stdin is None:
            raise RuntimeError("Поток ввода закрыт. Перезапусти консоль.")
        self.process.stdin.write((text + "\n").encode("utf-8"))
        self.process.stdin.flush()

    def send_eof(self) -> None:
        if self.process and self.process.stdin and not self.process.stdin.closed:
            self.process.stdin.close()
        self.eof_sent = True

    def stop(self) -> None:
        with self.connection_lock:
            self.generation += 1  # Readers from the previous worker cannot update the new session.
            connection, server, process = self.connection, self.server, self.process
            self.connection = self.server = self.process = None
        self.state = "offline"
        for stream in (connection, server):
            if stream is not None:
                try:
                    stream.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                stream.close()
        if process is not None:
            if getattr(process,'_expert_owner',None) is not None:
                from .process_owner import finish_owned
                finish_owned(process)
            elif os.name == "nt" and process.poll() is None:
                try:
                    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   timeout=3, creationflags=subprocess.CREATE_NO_WINDOW)
                except (OSError, subprocess.TimeoutExpired):
                    process.kill()
            elif os.name != "nt":
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
            if process.poll() is None:
                process.kill()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
            if process.stdin and not process.stdin.closed:
                try:
                    process.stdin.close()
                except OSError:
                    pass
        deadline=time.monotonic()+3
        for thread in self.threads:
            if thread is not threading.current_thread():thread.join(timeout=max(0,deadline-time.monotonic()))
        self.threads=[]
        while True:
            try:
                self.events.get_nowait()
            except queue.Empty:
                break


class BackgroundKernel:
    """UI-side session handle. Blocking lifecycle and writes use separate lanes."""

    def __init__(self):
        self._kernel = Kernel()
        self._lifecycle = ThreadPoolExecutor(max_workers=1, thread_name_prefix='ExpertIDLE-session')
        self._writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix='ExpertIDLE-input')
        self._write_slots = threading.BoundedSemaphore(32)

    @property
    def state(self):
        return self._kernel.state

    @state.setter
    def state(self, value):
        self._kernel.state = value

    @property
    def process(self):
        return self._kernel.process

    @property
    def threads(self):
        return self._kernel.threads

    def start(self, interpreter: str, cwd: Path):
        self.stop()
        self.state = 'starting'
        self._lifecycle.submit(self._start, self._kernel, interpreter, cwd)

    def _start(self, kernel, interpreter, cwd):
        if kernel is not self._kernel:
            return
        try:
            kernel._start(interpreter, cwd)
        except (OSError, RuntimeError, ValueError) as exc:
            kernel._emit(kernel.generation, {'type': 'error', 'text': f'Не удалось запустить Python: {exc}\n'})

    def stop(self):
        old = self._kernel
        self._kernel = Kernel()
        if old.state != 'offline' or old.process is not None:
            self._lifecycle.submit(self._stop, old)

    @staticmethod
    def _stop(kernel):
        try:
            kernel.stop()
        except (OSError, subprocess.SubprocessError):
            # An already exited worker or a process-tree cleanup timeout must
            # never prevent the next session from starting.
            import logging
            logging.getLogger(__name__).exception('Failed to finish the Python worker')

    def close(self):
        self.stop()
        self._lifecycle.shutdown(wait=False)
        self._writer.shutdown(wait=False)

    def drain(self):
        return self._kernel.drain(limit=32, output_limit=16_384)

    def _write(self, method, *args):
        if not self._write_slots.acquire(blocking=False):
            raise RuntimeError('Очередь команд Python заполнена.')
        kernel = self._kernel
        generation = kernel.generation

        def write():
            try:
                if kernel is self._kernel:
                    method(*args)
            except (OSError, RuntimeError, ValueError) as exc:
                if kernel is self._kernel:
                    kernel._emit(generation, {'type': 'write_error', 'text': f'{exc}\n'})
            finally:
                self._write_slots.release()

        self._writer.submit(write)

    def send(self, command):
        self._write(self._kernel._send, command)
        if command.get('op') not in {'inspect', 'namespace', 'assist', 'interrupt'}:
            self.state = 'busy'

    def interrupt(self):
        if self.state not in ('busy', 'input') or self.process is None:
            return False
        self._write(self._kernel.interrupt)
        return True

    def write_input(self, text):
        self._write(self._kernel.write_input, text)

    def send_eof(self):
        self._write(self._kernel.send_eof)
