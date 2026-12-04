"""Real Qt overview/layer/tooltip captures, with isolated profiles and no execution."""
from __future__ import annotations
import argparse,json,math,os,sys,tempfile,time,traceback
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--scale',type=float,default=1)
    parser.add_argument('--theme',default='Expert Night');parser.add_argument('--motion',choices=('reduced','ultra'),default='reduced')
    parser.add_argument('--backend',choices=('offscreen','windows'),default='offscreen')
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    os.environ.update(QT_QPA_PLATFORM=args.backend,QT_SCALE_FACTOR=str(args.scale))
    from tools.offscreen_display import configure,configure_fonts
    if args.backend=='offscreen':configure(args.output,args.scale)
    from PySide6.QtWidgets import QApplication,QToolTip
    from PySide6.QtCore import QCoreApplication,QEvent,QEventLoop,QTimer,QPoint,QRect
    from PySide6.QtGui import QTextCursor
    from PySide6.QtTest import QTest
    app=QApplication([]);fonts=configure_fonts();errors=[]
    def exception(kind,value,tb):
        errors.append(''.join(traceback.format_exception(kind,value,tb)));sys.__excepthook__(kind,value,tb)
    sys.excepthook=exception
    from expertidle.storage import Settings
    from expertidle.documents import Document
    from expertidle.qtui.design import apply_style
    from expertidle.qtui.window import Window
    from expertidle.syntax import spans
    from expertidle.minimap_index import LAYERS,geometry,line_at
    from expertidle.qtui.minimap import GROUPS,COLORS
    from expertidle.qtui.theme_runtime import T
    apply_style(app)
    def wait(ms):
        loop=QEventLoop();QTimer.singleShot(ms,loop.quit);loop.exec()
    def until(predicate,seconds=10):
        end=time.monotonic()+seconds;loop=QEventLoop();timer=QTimer();timer.setInterval(15)
        timer.timeout.connect(lambda:loop.quit() if predicate() or time.monotonic()>=end else None)
        if not predicate():timer.start();loop.exec();timer.stop()
        if not predicate():raise RuntimeError('Qt probe state timeout: '+str(errors))
    with tempfile.TemporaryDirectory(prefix='ExpertIDLE overview capture ') as directory:
        settings=Settings(Path(directory)/'profile');settings.data.update(theme=args.theme,reduced_motion=args.motion=='reduced',interpreter=sys.executable)
        window=Window(settings,restore=False);window.resize(1460,960);window.show();window.activateWindow();window.window_transition.settle();captures=[]
        def capture(widget,name):
            wait(1600);widget.grab().save(str(args.output/(name+'.png')));captures.append(name+'.png')
        try:
            head=['# Поиск по отсортированному списку','from bisect import bisect_left','',
                  'def find_item(values, target):','    position = bisect_left(values, target)',
                  '    if position < len(values):','        return position','    return -1','',
                  'values = [2, 5, 8, 13, 21]','result = find_item(values, 13)','',
                  'if result >= 0','    print("Найдено:", result)','','# Дальше — строки большого тестового документа.']
            source='\n'.join(head+[f'value_{i} = {i} * 2' for i in range(5000)])
            editor=window.add_document(Document(text=source,title='minimap_demo.py'));editor.analysis_timer.stop()
            diagnostics=[{'line':13,'column':0,'end_column':14,'severity':'error','code':'E001','message':'Ожидалось «:» после if'},
                         {'line':11,'column':0,'end_column':6,'severity':'warning','code':'W101','message':'Пример предупреждения'}]
            diagnostics +=[{'line':line,'column':0,'end_column':5,'severity':'warning' if line%2 else 'error','code':'W101','message':'Тестовый маркер большого документа'} for line in range(800,1000)]
            editor.set_analysis({'revision':editor.revision,'items':diagnostics,'spans':spans(source)})
            editor.breakpoints={6:{'verified':True},3000:{'verified':True}};editor.anchor_breakpoints()
            editor.execution_line=6;editor.update_selections()
            editor.set_git_markers({**{line:'modified' for line in range(20,4800,13)},2:'deleted',4:'added',900:'added',901:'deleted'})
            editor.bookmarks={3000};editor.trace_revision=editor.revision;editor.trace_hotspots={6:17,3000:1250}
            editor.set_search_ranges([(editor.document().findBlockByNumber(line).position(),editor.document().findBlockByNumber(line).position()+5) for line in range(50,4800,23)])
            state=editor.minimap.overview;state.markers_changed()
            until(lambda:state.code is not None and state.counts is not None and state.current is None and not state.timer.isActive())
            if state.error:raise RuntimeError(state.error)
            plot,bins=geometry(editor.minimap.height(),editor.document().blockCount(),editor.minimap.devicePixelRatioF())
            physical_checks=[];n=editor.document().blockCount();dpr=state.image.devicePixelRatio()
            for kind,line in [('error',900),('warning',901),('search',51),('breakpoint',6),('debug',6),('git_added',900),('git_deleted',901),('git_modified',20),('bookmark',3000),('trace',3000)]:
                index=LAYERS.index(kind);bucket=(line-1)*state.bins//n
                lane=next(i for i,(_,_,kinds) in enumerate(GROUPS) if kind in kinds)
                active=[LAYERS.index(k) for k in GROUPS[lane][2] if state.counts[LAYERS.index(k)*state.bins+bucket]]
                lane_width=3 if GROUPS[lane][0]=='git' else 2
                part=active.index(index);x=(64+lane*3+(part+.5)*lane_width/len(active))*dpr;y=(6+bucket*plot/state.bins+.5)*dpr
                expected=T(COLORS[index]).lower();found=[]
                for py in range(max(0,math.floor(y)-2),min(state.image.height(),math.floor(y)+3)):
                    for px in range(max(0,math.floor(x)-1),min(state.image.width(),math.floor(x)+2)):
                        if state.image.pixelColor(px,py).alpha() and state.image.pixelColor(px,py).name().lower()==expected:found.append([px,py])
                physical_checks.append({'kind':kind,'line':line,'bucket':bucket,'expected_color':expected,'expected_physical_point':[x,y],'matching_pixels':found,'matched':bool(found)})
            capture(window,'overview');capture(editor.minimap,'map')
            y=round(6+(900-1)*plot/editor.document().blockCount());point=QPoint(70,y)
            QTest.mouseMove(editor.minimap,point);state.hover_at(point)
            until(lambda:QToolTip.isVisible() and QToolTip.text().startswith('<b>Строка'))
            wait(1600)
            tooltip=next(widget for widget in app.topLevelWidgets() if widget.isVisible() and widget.metaObject().className()=='QTipLabel')
            tooltip_rect=QRect(tooltip.mapToGlobal(QPoint(0,0)),tooltip.size());tooltip_fits=tooltip.screen().availableGeometry().contains(tooltip_rect)
            # Tooltips are temporary native Qt widgets. Capture while they are
            # actually visible rather than composing one onto a root screenshot.
            tooltip.grab().save(str(args.output/'tooltip.png'));captures.append('tooltip.png');QToolTip.hideText()
            def menu_capture():
                menu=QApplication.activePopupWidget()
                if menu is None:errors.append('Missing layers menu');return
                menu.grab().save(str(args.output/'layers.png'));captures.append('layers.png');menu.close()
            QTimer.singleShot(1600,menu_capture);state.menu(editor.minimap.mapToGlobal(QPoint(40,30)))
            original=(editor.textCursor().position(),editor.textCursor().anchor(),editor.revision)
            checks=[];n=editor.document().blockCount()
            for fraction in (0,.25,.5,.75,1):
                y=6+plot*fraction;editor.minimap.move_to(y);wait(30)
                visible=[b.blockNumber()+1 for b,top,height in editor.visible_blocks()];target=line_at(y,editor.minimap.height(),n)
                checks.append({'fraction':fraction,'target':target,'visible':[visible[0],visible[-1]],'target_visible':visible[0]<=target<=visible[-1]})
            totals={kind:sum(state.counts[i*state.bins:(i+1)*state.bins]) for i,kind in enumerate(LAYERS)}
            report={'backend':app.platformName(),'theme':args.theme,'motion':args.motion,'scale':args.scale,'dpr':editor.minimap.devicePixelRatioF(),
                'fonts':fonts,'captures':captures,'bins':state.bins,'lines':n,'totals':totals,'click_checks':checks,'tooltip_within_screen':tooltip_fits,
                'physical_marker_checks':physical_checks,
                'cursor_revision_preserved':original==(editor.textCursor().position(),editor.textCursor().anchor(),editor.revision),
                'kernel_started':window.kernel.process is not None,'qt_errors':errors,'source_launch':True,'capture_wait_floor_ms':1600,
                'desktop':'Virtualized logical 1920x1200 at each DPR' if args.backend=='offscreen' else 'Windows current monitor',
                'dwm':'NOT_RUN','physical_mixed_dpi':'NOT_RUN','trace_bookmark_data':'Static fixture input; does not establish a completed trace/bookmark feature.'}
            (args.output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            if errors or not tooltip_fits or report['kernel_started'] or not report['cursor_revision_preserved'] or not all(c['target_visible'] for c in checks) or not all(c['matched'] for c in physical_checks):raise RuntimeError(str(report))
        finally:
            window.shutdown();window.hide();window.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);app.processEvents()
        if errors:
            (args.output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            raise RuntimeError('Qt errors during capture/cleanup: '+str(errors))
    print(json.dumps({'output':str(args.output),'captures':len(captures),'backend':app.platformName()}));return 0

if __name__=='__main__':raise SystemExit(main())
