"""Animation callback timing on this machine, not compositor/display FPS."""
from pathlib import Path
import json
import math
import os
import platform
import statistics
import sys
import tempfile
import time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from PySide6.QtCore import QEventLoop,QTimer
from PySide6.QtWidgets import QApplication
from expertidle.qtui.design import apply_style
from expertidle.qtui.window import Window
from expertidle.storage import Settings

def main():
    from tools.offscreen_display import configure
    configure(ROOT/"verification/installer-ui",float(os.environ.get("QT_SCALE_FACTOR","1")))
    temp=tempfile.TemporaryDirectory();app=QApplication([]);apply_style(app)
    started=time.perf_counter();w=Window(Settings(Path(temp.name)),restore=False,start_kernel=False);w.resize(1500,980);w.show();app.processEvents()
    construction_ms=(time.perf_counter()-started)*1000
    def loop(ms):
        l=QEventLoop();QTimer.singleShot(ms,l.quit);l.exec()
    loop(1500)
    # Wait for genuine idle: initial diagnostics can finish after the reveal.
    settle_start=time.perf_counter()
    while (w.editor().analysis_timer.isActive() or w.analysis.process is not None or
           not w.analysis.requests.empty() or not w.analysis.results.empty() or w.motion.active):
        if time.perf_counter()-settle_start>12:raise RuntimeError('Background services did not settle before idle measurement')
        loop(25)
    loop(220);settle_seconds=time.perf_counter()-settle_start
    idle_active=len(w.motion.active);cpu=time.process_time();wall=time.perf_counter();loop(2500);elapsed=time.perf_counter()-wall;idle_cpu=(time.process_time()-cpu)/elapsed*100
    w.run_button.set_busy(True);animation=w.motion.active.get((id(w.run_button),b'phase'));ticks=[]
    if animation:animation.valueChanged.connect(lambda *_:ticks.append(time.perf_counter()))
    loop(2000);w.run_button.set_busy(False);intervals=[(b-a)*1000 for a,b in zip(ticks,ticks[1:])]
    if len(intervals)<10:raise RuntimeError('Too few actual animation updates')
    report={'status':'MEASURED','python':sys.version,'platform':platform.platform(),'qt_backend':os.environ.get('QT_QPA_PLATFORM'),'qt':__import__('PySide6').__version__,
        'window_construct_and_first_process_events_ms':construction_ms,'startup_scope':'After QApplication and imports; excludes process launch, imports, installer, warm filesystem uncertainty.',
        'background_quiet_before_idle':True,'extra_settle_seconds':settle_seconds,
        'idle_gui_process_cpu_percent_of_one_core':idle_cpu,'idle_seconds':elapsed,'idle_active_motion_count':idle_active,
        'animation_callback_samples':len(intervals),'callback_median_ms':statistics.median(intervals),'callback_p95_ms':sorted(intervals)[math.ceil(.95*len(intervals))-1],
        'callback_max_ms':max(intervals),'callback_median_rate_hz':1000/statistics.median(intervals),
        'presented_fps':'NOT_MEASURED','windows_performance':'NOT_RUN','notes':['No video encoding or screenshots during timing loop.','Offscreen callback cadence is not screen presentation, input latency, real display refresh or guaranteed 60 FPS.','CPU is GUI process only, not workers; one isolated run, not a performance guarantee.']}
    try:
        import psutil
        p=psutil.Process();report['gui_rss_mib']=p.memory_info().rss/(1024*1024);report['child_processes']=len(p.children(recursive=True))
    except ImportError:report['rss_status']='NOT_RUN: psutil unavailable'
    w.shutdown();w.hide();w.deleteLater();app.processEvents();temp.cleanup()
    target=ROOT/'verification'/'installer-ui'/'motion-benchmark.json';target.parent.mkdir(parents=True,exist_ok=True);target.write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
