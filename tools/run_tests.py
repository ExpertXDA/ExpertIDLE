"""Repeatable local tests; BLOCKED is not a successful GUI run."""
from __future__ import annotations
import argparse
import importlib.util
import json
import os
from pathlib import Path
import platform
import sys
import time
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

class Results(unittest.TextTestResult):
    def __init__(self,*args,**kwargs):super().__init__(*args,**kwargs);self.records=[];self.starts={}
    def startTest(self,test):self.starts[test.id()]=time.perf_counter();super().startTest(test)
    def record(self,test,status,reason=''):
        started=self.starts.pop(test.id(),None)
        self.records.append({'id':test.id(),'status':status,'seconds':round(time.perf_counter()-started,4) if started is not None else None,'reason':reason})
    def addSuccess(self,test):super().addSuccess(test);self.record(test,'PASS')
    def addSkip(self,test,reason):super().addSkip(test,reason);self.record(test,'NOT_RUN',reason)
    def addFailure(self,test,err):super().addFailure(test,err);self.record(test,'FAIL',str(err[1]))
    def addError(self,test,err):super().addError(test,err);self.record(test,'ERROR',str(err[1]))


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--gui',action='store_true')
    parser.add_argument('--output',type=Path,default=ROOT/'verification'/'local')
    parser.add_argument('--module',action='append',help='Run only these unittest modules/classes; repeatable.')
    args=parser.parse_args()
    directory=args.output;directory.mkdir(parents=True,exist_ok=True)
    modules=['tests.test_storage','tests.test_kernel','tests.test_v3_core','tests.test_debug_protocol','tests.test_distribution','tests.test_console_logic','tests.test_shell_worker','tests.test_visual_core','tests.test_workbench','tests.test_windows_visual','tests.test_single_setup','tests.test_navigation_core','tests.test_qt14_native_host','tests.test_installer_recovery']
    blocked=args.gui and importlib.util.find_spec('PySide6') is None
    font_report=None;app=None
    if args.gui and not blocked:
        os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
        from tools.offscreen_display import configure,configure_fonts
        configure(directory)
        from PySide6.QtWidgets import QApplication
        app=QApplication.instance() or QApplication([])
        font_report=configure_fonts()
    if args.gui and not blocked:modules.extend(['tests.test_qt_ui','tests.test_qt_design','tests.test_qt_shell_visual','tests.test_qt_visual_experience','tests.test_qt_workbench','tests.test_qt_materials','tests.test_qt_windows_visual','tests.test_qt_hotfix_motion','tests.test_qt_interactions','tests.test_qt10_help_presets','tests.test_qt11_identity_personalization','tests.test_qt12_transitions','tests.test_qt13_navigation_tree','tests.test_qt14_workflow','tests.test_preview2_visual_stability'])
    if args.module:modules=args.module
    else:
        modules.extend(['tests.test_lifecycle','tests.test_worker_protocol','tests.test_worker_manager','tests.test_snippets','tests.test_code_actions','tests.test_minimap','tests.test_trace_values','tests.test_trace_recorder','tests.test_trace_execution','tests.test_trace_data','tests.test_trace_archive','tests.test_trace_service'])
        if args.gui and not blocked:modules.extend(['tests.test_welcome','tests.test_qt_snippets','tests.test_qt_code_actions','tests.test_qt_minimap','tests.test_qt_trace_history'])
    suite=unittest.defaultTestLoader.loadTestsFromNames(modules)
    with (directory/'tests.log').open('w',encoding='utf-8') as output:
        result=unittest.TextTestRunner(stream=output,verbosity=2,resultclass=Results).run(suite)
    report={'python':sys.version,'platform':platform.platform(),'tests_run':result.testsRun,'success':result.wasSuccessful(),
        'qt_status':'BLOCKED' if blocked else ('TESTED' if args.gui else 'NOT_RUN'),
        'qt_reason':'PySide6 unavailable' if blocked else '',
        'qt_backend':app.platformName() if app else None,'fonts':font_report,
        'cases':result.records,'computer_use':False,'time':time.strftime('%Y-%m-%dT%H:%M:%S%z')}
    (directory/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print((directory/'tests.log').read_text(encoding='utf-8'))
    if blocked:print('Qt GUI: BLOCKED (PySide6 not installed). Core success does NOT validate the UI.')
    print('Report:',directory/'results.json')
    return 1 if not result.wasSuccessful() else 2 if blocked else 0

if __name__=='__main__':raise SystemExit(main())
