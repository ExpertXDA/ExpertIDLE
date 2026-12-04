"""One explicit worker operation over an authenticated private control channel."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import socket
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from expertidle.worker_protocol import (PROTOCOL, ProtocolError, negotiate,
    read_message, request, response, write_message)


class WorkerChannel:
    def __init__(self, original, writer):
        self.original = dict(original, payload={})
        self.writer = writer
        self.finished = False

    def send(self, status, payload=None, *, error=None):
        if self.finished:raise ProtocolError('TERMINAL_RESULT', 'Worker already completed.')
        write_message(self.writer, response(self.original, status, payload=payload, error=error))
        if status in ('completed', 'failed', 'cancelled'):self.finished = True


def dispatch(message, channel):
    if message['kind']=='trace.run':
        from expertidle.trace_execution import execute
        return execute(message['payload'],channel)
    if message['kind'] in ('tests.discover','tests.run'):
        from expertidle.test_execution import dispatch as test_dispatch
        return test_dispatch(message,channel)
    if message['kind'] in ('env.discover','env.venvs','env.create','env.pip_list','env.requirements','env.pip','env.delete'):
        from expertidle.environment_execution import dispatch as environment_dispatch
        return environment_dispatch(message,channel)
    if message['kind'] in ('minimap.index','minimap.markers'):
        from expertidle.minimap_source import read
        from expertidle.minimap_index import index
        payload=message['payload'];source,events=read(payload.get('buffer'))
        return index(source,events,payload.get('lines'),payload.get('bins'),partial=payload['buffer']['partial'],
                     markers_only=message['kind']=='minimap.markers',search=payload.get('search'))
    if message['kind']=='code.verify_file':
        from expertidle.code_edits import verify_file
        return verify_file(message['payload'].get('path'),message['payload'].get('fingerprint'))
    if message['kind'] in ('code.actions','code.rename','code.usages'):
        from expertidle.code_actions import dispatch as static_actions
        return static_actions(message)
    if message['kind'] == 'workspace.paths':
        # Filesystem metadata only. Never parse a project config or import code.
        paths = message['payload'].get('paths')
        if type(paths) is not list or len(paths) > 12 or any(type(p) is not str or len(p) > 4096 or '\0' in p for p in paths):
            raise ProtocolError('INVALID_PATHS', 'Expected at most twelve project paths.')
        for index, path in enumerate(paths):
            try:state = 'available' if Path(path).is_dir() else 'missing'
            except OSError:state = 'unavailable'
            channel.send('partial', {'index': index, 'state': state})
        return {}
    if message['kind'] == 'worker.probe':
        return {'python': sys.version.split()[0], 'executable': sys.executable,
                'pid': os.getpid(), 'protocol': PROTOCOL}
    raise ProtocolError('UNKNOWN_OPERATION', 'Unsupported worker operation.')


def run_worker(handler=dispatch):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, required=True)
    args = parser.parse_args()
    token = os.environ.pop('EXPERTIDLE_WORK_TOKEN', '')
    session = os.environ.pop('EXPERTIDLE_WORK_SESSION', '')
    # An execution worker must not pass another service's credentials to code.
    os.environ.pop('EXPERTIDLE_SESSION_TOKEN', None)
    if not token or not session or not 0 < args.port < 65536:return 2
    with socket.create_connection(('127.0.0.1', args.port), timeout=10) as connection:
        with connection.makefile('rb', buffering=0) as reader, connection.makefile('wb', buffering=0) as writer:
            hello = request('worker.hello', session_id=session, project_id='worker',
                            payload={'token': token, 'protocols': [PROTOCOL]})
            write_message(writer, hello)
            message = read_message(reader)
            if message is None or message['session_id'] != session or 'status' in message:return 2
            negotiate([message['protocol']])
            connection.settimeout(None)
            channel = WorkerChannel(message, writer)
            channel.send('started')
            try:
                result = handler(message, channel)
                if not channel.finished:channel.send('completed', result if result is not None else {})
            except BaseException as exc:
                if channel.finished:return 1
                # Never call arbitrary exception __str__/__repr__ just to show
                # an error. User-program tracebacks are handled by their runner.
                if type(exc) is ProtocolError:
                    code, text = exc.code, str(exc)[:1000]
                else:
                    name = type.__dict__['__name__'].__get__(type(exc), type)
                    code, text = 'OPERATION_FAILED', 'Worker operation failed (' + name[:100] + ').'
                channel.send('failed', error={'code': code, 'message': text})
    return 0


if __name__ == '__main__':raise SystemExit(run_worker())
