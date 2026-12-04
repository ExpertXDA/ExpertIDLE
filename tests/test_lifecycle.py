"""Actual worker cleanup and side-effect-free inspection regressions."""
from pathlib import Path
import os
import sys
import tempfile
import time
import unittest

from expertidle.analysis_service import AnalysisService
from expertidle.gitservice import GitService
from expertidle.inspection import Inspector, preview
from expertidle.processes import ProcessSession
from expertidle.shell_assist import calltip
from expertidle.workbench_service import WorkbenchService


class LifecycleTests(unittest.TestCase):
    def test_idle_services_close_their_threads_and_reject_new_work(self):
        analysis, workbench, git = AnalysisService(), WorkbenchService(), GitService()
        try:
            for service in (analysis, workbench, git):
                self.assertIsNone(service.thread.ident, 'Constructing a service must not start its worker.')
                service.close()
                self.assertFalse(service.thread.is_alive())
            with self.assertRaises(RuntimeError):analysis.request('diagnose', 'x=1')
            with self.assertRaises(RuntimeError):workbench.submit('search', source='x', needle='x')
            with self.assertRaises(RuntimeError):git.submit('status', Path.cwd())
        finally:
            for service in (analysis, workbench, git):service.close()

    def test_analysis_close_waits_for_actual_process_exit(self):
        service = AnalysisService()
        try:
            service.request('diagnose', 'x=1\n' * 50000)
            end = time.monotonic() + 4
            while service.process is None and service.thread.is_alive() and time.monotonic() < end:
                time.sleep(.005)
            process = service.process
            self.assertIsNotNone(process)
            service.close()
            self.assertFalse(service.thread.is_alive())
            self.assertIsNotNone(process.poll())
        finally:service.close()

    def test_git_close_releases_project_immediately(self):
        with tempfile.TemporaryDirectory(prefix='ExpertIDLE Git lifecycle ') as directory:
            root = Path(directory)
            GitService.command(root, 'init', '-q')
            for _ in range(15):
                service = GitService()
                try:
                    service.submit('status', root)
                    time.sleep(.005)
                    service.close()
                    self.assertFalse(service.thread.is_alive())
                finally:service.close()
            # TemporaryDirectory cleanup is part of this real Windows scenario.

    def test_workbench_close_waits_for_regex_process(self):
        service = WorkbenchService()
        try:
            service.submit('search', source='a' * 100000 + '!', needle='(a+)+$', options={'regex': True})
            end = time.monotonic() + 4
            while service.process is None and time.monotonic() < end:time.sleep(.005)
            process = service.process
            self.assertIsNotNone(process)
            service.close()
            self.assertFalse(service.thread.is_alive())
            self.assertIsNotNone(process.poll())
        finally:service.close()

    @unittest.skipUnless(os.name == 'nt', 'Real Windows ConPTY transport lifecycle')
    def test_conpty_natural_exit_closes_owned_sockets(self):
        session = ProcessSession()
        try:
            session.start([sys.executable, '-u', '-c', 'print("finished")'])
            self.assertEqual(session.backend, 'ConPTY')
            pty = session.pty
            end = time.monotonic() + 8
            events = []
            while not any(e['type'] == 'exit' for e in events) and time.monotonic() < end:
                events.extend(session.drain());time.sleep(.01)
            self.assertTrue(any(e['type'] == 'exit' for e in events))
            session.close()
            self.assertEqual(pty.fileobj.fileno(), -1)
            self.assertEqual(pty._server.fileno(), -1)
        finally:session.close()


class InspectionSideEffects(unittest.TestCase):
    def test_unknown_metaclass_equality_is_never_called(self):
        hits = []
        class TrapMeta(type):
            def __eq__(cls, other):
                hits.append('equality')
                return False
        class Trap(metaclass=TrapMeta):
            def __repr__(self):
                hits.append('repr')
                raise AssertionError('repr called')
        value = Trap()
        self.assertEqual(preview(value), '<Trap object>')
        inspector = Inspector()
        self.assertIsNone(inspector.item('trap', value)['handle'])
        self.assertEqual(calltip('trap(', 5, {'trap': value}), '')
        self.assertEqual(hits, [])


if __name__ == '__main__':unittest.main()
