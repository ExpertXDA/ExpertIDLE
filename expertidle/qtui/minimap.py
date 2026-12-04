"""Controller for the existing MiniMap widget: lazy indexing and cached raster."""
from __future__ import annotations
import html
from PySide6.QtCore import QObject,Signal,Qt,QTimer,QPoint,QPointF,QRectF,QRect,QEvent
from PySide6.QtGui import QImage,QPainter,QPen,QColor,QWindow
from PySide6.QtWidgets import QToolTip,QApplication
from shiboken6 import isValid
from .theme_runtime import T,theme_rgba
from ..minimap_index import LAYERS,geometry,line_at,decode

GROUPS=(('diagnostics','Ошибки и предупреждения',('error','warning')),
        ('search','Поиск',('search',)),('breakpoints','Точки останова',('breakpoint',)),
        ('debug','Текущая строка отладки',('debug',)),('git','Изменения Git',('git_added','git_modified','git_deleted')),
        ('bookmarks','Закладки',('bookmark',)),('trace','Нагрузка из записи',('trace',)))
COLORS=('error','base.amber','base.cyan','base.pink','debug.current','git.added','git.modified','git.deleted','base.violet','base.amber')


class Overview(QObject):
    ready=Signal()
    def __init__(self,widget):
        super().__init__(widget);self.widget=widget;self.editor=widget.editor;self.closed=False
        self.project_id='document:'+self.editor.model.identity
        self.manager=None;self.jobs={};self.current=None;self.want_source=True;self.want_markers=True;self.generation=0
        self.code=None;self.counts=None;self.image=None;self.bins=0;self.lines=0;self.partial=False;self.search_partial=False;self.error=''
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(150);self.timer.timeout.connect(self.rebuild)
        self.hover_timer=QTimer(self);self.hover_timer.setSingleShot(True);self.hover_timer.setInterval(240);self.hover_timer.timeout.connect(self.tooltip)
        self.hover=None;self.tip_widget=None;self.tip_text=None;self.tip_original_width=None;self.clamp_timer=None
        self._visibility_window=None;self.ready.connect(self.poll,Qt.ConnectionType.QueuedConnection)
        widget.destroyed.connect(self.dispose)
    def enabled(self):return not self.closed and isValid(self.widget) and self.widget.isVisible() and not self.widget.window().isMinimized()
    def schedule(self):
        if self.enabled():self.timer.start()
    def clear_hover(self):
        self.hover_timer.stop()
        if self.clamp_timer is not None:self.clamp_timer.stop()
        if self.tip_widget is not None and isValid(self.tip_widget):
            self.tip_widget.removeEventFilter(self)
            if self.tip_original_width is not None:self.tip_widget.setMaximumWidth(self.tip_original_width)
        if self.tip_text is not None and QToolTip.text()==self.tip_text:QToolTip.hideText()
        self.tip_widget=None;self.tip_text=None;self.tip_original_width=None
        self.hover=None
    def set_project(self,project_id):
        if project_id!=self.project_id:self.project_id=project_id;self.source_changed()
    def cancel(self):
        self.current=None
        for identity,route in list(self.jobs.items()):
            if self.manager is not None:self.manager.cancel(identity)
            route[0].close()
        self.jobs.clear()
    def source_changed(self):
        if self.closed:return
        self.cancel();self.code=None;self.counts=None;self.image=None;self.want_source=True;self.want_markers=True;self.partial=False;self.search_partial=False
        self.clear_hover()
        self.error='';self.generation+=1;self.schedule();self.widget.update()
    def markers_changed(self):
        if self.closed:return
        self.clear_hover()
        self.generation+=1;self.want_markers=True;self.counts=None;self.search_partial=False;self.make_image();self.schedule()
    def resized(self):
        if self.closed:return
        self.clear_hover()
        self.cancel();self.want_source=True;self.want_markers=True;self.make_image();self.schedule()
    def shown(self):
        handle=self.widget.window().windowHandle()
        if handle is not None and handle is not self._visibility_window:
            if self._visibility_window is not None and isValid(self._visibility_window):self._visibility_window.visibilityChanged.disconnect(self.window_visibility)
            self._visibility_window=handle;handle.visibilityChanged.connect(self.window_visibility)
        self.want_source=True;self.want_markers=True;self.schedule()
    def window_visibility(self,visibility):
        if self.closed:return
        if visibility in (QWindow.Visibility.Hidden,QWindow.Visibility.Minimized):self.hidden()
        elif self.widget.isVisible():
            # QWidget's minimized flag is updated after QWindow's signal.
            # Recheck in the next event-loop turn, without an idle poller.
            self.want_source=True;self.want_markers=True;self.timer.start(0)
    def hidden(self):
        self.timer.stop();self.clear_hover();self.cancel()
        self.code=None;self.counts=None;self.image=None;self.want_source=True;self.want_markers=True
    def events(self):
        e=self.editor;n=e.document().blockCount();result={kind:[] for kind in LAYERS}
        for value in e.diagnostics:
            line=value.get('line');kind='error' if value.get('severity')=='error' else 'warning'
            if type(line) is int and 1<=line<=n:result[kind].append((line,1))
        for a,b in (() if e._map_search_spec else getattr(e,'_map_search_ranges',())):
            block=e.document().findBlock(a)
            if block.isValid():result['search'].append((block.blockNumber()+1,1))
        result['breakpoint']=[(line,1) for line in e.breakpoints if type(line) is int and 1<=line<=n]
        if 1<=e.execution_line<=n:result['debug']=[(e.execution_line,1)]
        if getattr(e,'_git_revision',-1)==e.revision:
            for line,kind in e.git_markers.items():
                if 1<=line<=n and kind in ('added','modified','deleted'):result['git_'+kind].append((line,1))
        result['bookmark']=[(line,1) for line in getattr(e,'bookmarks',()) if type(line) is int and 1<=line<=n]
        if getattr(e,'trace_revision',-1)==e.revision:
            result['trace']=[(line,weight) for line,weight in getattr(e,'trace_hotspots',{}).items()
                             if type(line) is int and 1<=line<=n and type(weight) is int and 1<=weight<=0xffffffff]
        return result
    def rebuild(self):
        if not self.enabled() or self.current is not None:return
        source_job=self.want_source or self.code is None
        search=self.editor._map_search_spec
        n=self.editor.document().blockCount();_,bins=geometry(self.widget.height(),n,self.widget.devicePixelRatioF())
        source=''
        if source_job:
            source=self.editor._source_cache
            if source.count('\n')+1!=n:source=self.editor.document().toRawText().replace('\u2029','\n')
        if search is not None:source=self.editor.document().toRawText().replace('\u2029','\n')
        events=self.events()
        if search is None and n<=512 and len(source)<=16000 and sum(map(len,events.values()))<=256:
            # Small token-free glyph layout is cheaper than starting a Python
            # process. Large files/events always take the owned worker path.
            from ..minimap_index import index,RECORD
            raw=[b''.join(RECORD.pack(*item) for item in events[kind]) for kind in LAYERS]
            result=index(source,raw,n,bins,markers_only=not source_job)
            code,counts=decode(result);self.bins=bins;self.lines=n
            if source_job:self.code=code;self.partial=False
            self.counts=counts;self.search_partial=False;self.want_source=False;self.want_markers=False;self.error='';self.make_image();return
        from ..minimap_source import SourceBuffer
        from ..worker_manager import WorkerManager,WorkerLimits,WorkerBusy
        if self.manager is None:self.manager=WorkerManager(limits=WorkerLimits(max_workers=1,max_tasks=2,max_results=4,timeout_seconds=8),notify=self.ready.emit)
        buffer=None
        try:
            buffer=SourceBuffer(source,events);identity=self.manager.submit('minimap.index' if source_job else 'minimap.markers',
                {'buffer':buffer.description,'lines':n,'bins':bins,'search':search},project_id=self.project_id,document_id=self.editor.model.identity,
                revision=self.editor.revision,latest_key='overview:'+self.editor.model.identity)
        except (OSError,ValueError,RuntimeError,WorkerBusy) as exc:
            if buffer is not None:buffer.close()
            self.error='Обзор недоступен: '+str(exc)[:160];self.widget.update();return
        self.jobs[identity]=(buffer,self.editor.revision,bins,self.generation,source_job,self.project_id);self.current=identity
        self.want_source=False;self.want_markers=False
    def poll(self):
        if self.closed or self.manager is None:return
        for event in self.manager.drain():
            message=event.message
            if message.get('status') not in ('completed','failed','cancelled'):continue
            route=self.jobs.pop(message['request_id'],None)
            if route is None:continue
            buffer,revision,bins,generation,source_job,project_id=route;buffer.close()
            if self.current==message['request_id']:self.current=None
            if not self.enabled() or event.stale or revision!=self.editor.revision or project_id!=self.project_id:continue
            _,current_bins=geometry(self.widget.height(),self.editor.document().blockCount(),self.widget.devicePixelRatioF())
            if bins!=current_bins:continue
            if message['status']!='completed':
                self.error='Обзор не построен: '+message.get('error',{}).get('message','задание отменено')[:160];self.widget.update();continue
            result=message['payload']
            try:code,counts=decode(result)
            except (ValueError,KeyError,TypeError):self.error='Некорректный ответ обзора.';continue
            if result['bins']!=bins or result['lines']!=self.editor.document().blockCount():continue
            self.bins=bins;self.lines=result['lines'];self.error=''
            if source_job:self.code=code;self.partial=result.get('partial',False)
            if generation==self.generation:self.counts=counts;self.search_partial=not result.get('search_complete',True)
            self.make_image()
        if self.want_source or self.want_markers:self.schedule()
    def layers(self):
        value=self.editor.settings.get('minimap_layers',{})
        return value if isinstance(value,dict) else {}
    def layer(self,key):return self.layers().get(key,True) is not False
    def set_layer(self,key,enabled):
        self.clear_hover()
        value=dict(self.layers());value[key]=bool(enabled);self.editor.settings['minimap_layers']=value
        self.make_image();self.widget.layersChanged.emit()
    def make_image(self):
        if self.closed or not isValid(self.widget):return
        self.image=None
        if not self.enabled() or not self.bins or self.code is None:self.widget.update();return
        dpr=self.widget.devicePixelRatioF();plot,_=geometry(self.widget.height(),self.lines,dpr)
        image=QImage(max(1,round(self.widget.width()*dpr)),max(1,round((plot+12)*dpr)),QImage.Format.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(dpr);image.fill(Qt.GlobalColor.transparent);p=QPainter(image)
        if self.layer('code'):
            for bucket in range(self.bins):
                left,right,mask=self.code[bucket*3:bucket*3+3]
                if not mask:continue
                color=T('base.violet') if mask&4 else T('detail.52657d') if mask&1 else T('base.faint')
                p.setPen(QPen(QColor(color),max(.65,min(1.4,plot/self.lines*.5))))
                y=6+(bucket+.5)*plot/self.bins;p.drawLine(QPointF(left,y),QPointF(min(60,right),y))
        if self.counts is not None:
            height=max(1.5,plot/self.bins)
            for lane,(key,title,kinds) in enumerate(GROUPS):
                if not self.layer(key):continue
                indices=[LAYERS.index(kind) for kind in kinds]
                lane_width=3 if key=='git' else 2
                for bucket in range(self.bins):
                    active=[i for i in indices if self.counts[i*self.bins+bucket]]
                    if not active:continue
                    for part,i in enumerate(active):
                        p.fillRect(QRectF(64+lane*3+part*lane_width/len(active),6+bucket*plot/self.bins,lane_width/len(active),height),QColor(T(COLORS[i])))
        p.end();self.image=image;self.widget.update()
    def paint(self,p):
        p.fillRect(self.widget.rect(),theme_rgba('detail.0e1725',120))
        if self.image is not None:p.drawImage(QPointF(0,0),self.image)
        e=self.editor;n=max(1,e.document().blockCount());plot,_=geometry(self.widget.height(),n)
        first=e.firstVisibleBlock().blockNumber();last=first
        for block,top,height in e.visible_blocks():last=block.blockNumber()
        rect=QRectF(2,6+first*plot/n,self.widget.width()-4,max(5,(last-first+1)*plot/n))
        p.fillRect(rect,theme_rgba('base.cyan',20));p.setPen(QPen(QColor(T('detail.416475')),1));p.drawRoundedRect(rect,3,3)
        if self.widget.hasFocus():
            p.setPen(QPen(QColor(T('focus')),1.5));p.drawRoundedRect(QRectF(.75,.75,self.widget.width()-1.5,self.widget.height()-1.5),4,4)
        if self.error or self.partial or self.search_partial:
            p.setPen(QColor(T('base.amber')));p.drawText(QRectF(5,0,74,12),Qt.AlignmentFlag.AlignRight,'!' if self.error else '≈')
        elif self.current is not None or self.timer.isActive():
            p.setPen(QColor(T('base.muted')));p.drawText(QRectF(5,0,74,12),Qt.AlignmentFlag.AlignRight,'…')
    def move_to(self,y):
        e=self.editor;number=line_at(y,self.widget.height(),e.document().blockCount());block=e.document().findBlockByNumber(number-1)
        if block.isValid():
            bar=e.verticalScrollBar();layout=e.document().documentLayout();layout.ensureBlockLayout(block)
            # Wrapped offscreen blocks initially carry estimated visual line
            # counts. Refine after native layout without moving a text cursor
            # or pumping a nested event loop.
            for _ in range(3):
                bar.setValue(block.firstLineNumber()-bar.pageStep()//2)
                visible=[b.blockNumber() for b,top,height in e.visible_blocks()]
                if visible and visible[0]<=number-1<=visible[-1]:break
        self.clear_hover()
    def hover_at(self,point):
        n=self.editor.document().blockCount();number=line_at(point.y(),self.widget.height(),n)
        bucket=min(self.bins-1,(number-1)*self.bins//n) if self.bins else -1
        if self.hover is None or self.hover[0]!=bucket:
            self.hover=(bucket,point,number);self.hover_timer.start()
    def tooltip(self):
        if not self.enabled() or self.hover is None or not self.widget.window().isActiveWindow():return
        bucket,point,number=self.hover;global_point=self.widget.mapToGlobal(point)
        screen=QApplication.screenAt(global_point) or self.widget.screen();area=screen.availableGeometry().adjusted(4,4,-4,-4)
        def elide(value):return self.editor.fontMetrics().elidedText(value,Qt.TextElideMode.ElideRight,max(40,area.width()-45))
        rows=[];block=self.editor.document().findBlockByNumber(max(0,number-3))
        for _ in range(5):
            if not block.isValid():break
            text=block.text();rows.append(elide(str(block.blockNumber()+1).rjust(6)+'  '+text[:48]+('…' if len(text)>48 else '')));block=block.next()
        details=[]
        if self.counts is not None and 0<=bucket<self.bins:
            for key,title,kinds in GROUPS:
                if not self.layer(key):continue
                count=sum(self.counts[LAYERS.index(kind)*self.bins+bucket] for kind in kinds)
                if count:details.append(title+': '+str(count))
        text='<b>Строка '+str(number)+'</b><pre>'+html.escape('\n'.join(rows))+'</pre>'
        if details:text+='<br>'.join(map(html.escape,details))
        if self.layer('diagnostics') and self.bins and 0<=bucket<self.bins:
            n=self.editor.document().blockCount();first=(bucket*n+self.bins-1)//self.bins+1;last=((bucket+1)*n+self.bins-1)//self.bins
            for issue in self.editor.diagnostics_between(first,last,3):
                text+='<br>'+html.escape(elide(str(issue['line'])+' · '+issue.get('code','')+' · '+issue.get('message','')[:100]))
        if self.error:text+='<br>'+html.escape(elide(self.error))
        elif self.partial:text+='<br>'+html.escape(elide('Частичный обзор кода; навигация и маркеры охватывают весь файл.'))
        if self.search_partial:text+='<br>Поиск: частичные данные большого снимка.'
        self.tip_text=text;QToolTip.showText(global_point+QPoint(12,12),text,self.widget)
        # Native QToolTip placement can exceed availableGeometry near a window
        # frame or taskbar. Clamp the actual Qt tooltip using public QWidget
        # APIs after its rich-text layout, rather than composing a fake popup.
        if QToolTip.text()==text:
            for tip in QApplication.topLevelWidgets():
                if tip.windowType()==Qt.WindowType.ToolTip and callable(getattr(tip,'text',None)) and tip.text()==text:
                    if tip is not self.tip_widget:
                        if self.tip_widget is not None and isValid(self.tip_widget):
                            self.tip_widget.removeEventFilter(self)
                            if self.tip_original_width is not None:self.tip_widget.setMaximumWidth(self.tip_original_width)
                        self.tip_original_width=tip.maximumWidth()
                    self.tip_widget=tip;tip.installEventFilter(self)
                    if self.clamp_timer is None:
                        self.clamp_timer=QTimer(self);self.clamp_timer.setSingleShot(True);self.clamp_timer.setInterval(0);self.clamp_timer.timeout.connect(self.clamp_tooltip)
                    self.clamp_tooltip();self.clamp_timer.start()
    def eventFilter(self,obj,event):
        if obj is self.tip_widget and event.type() in (QEvent.Type.Show,QEvent.Type.Move,QEvent.Type.Resize) and self.clamp_timer is not None:
            self.clamp_timer.start()
        return False
    def clamp_tooltip(self):
        tip=self.tip_widget
        if self.closed or tip is None or not isValid(tip) or QToolTip.text()!=self.tip_text or self.hover is None:return
        point=self.widget.mapToGlobal(self.hover[1]);screen=QApplication.screenAt(point) or self.widget.screen()
        area=screen.availableGeometry().adjusted(4,4,-4,-4);tip.setMaximumWidth(area.width());tip.adjustSize()
        actual=QRect(tip.mapToGlobal(QPoint(0,0)),tip.size())
        x=max(area.left(),min(actual.left(),area.right()-actual.width()+1));y=max(area.top(),min(actual.top(),area.bottom()-actual.height()+1))
        if QRect(x,y,actual.width(),actual.height()).adjusted(-4,-4,4,4).contains(point):
            # Clamping a bottom/right popup must not put it under the pointer:
            # that would generate leave/hide before the next hover can reopen.
            for proposed_x,proposed_y in ((x,point.y()-actual.height()-14),(x,point.y()+14),
                                           (point.x()-actual.width()-14,y),(point.x()+14,y)):
                nx=max(area.left(),min(proposed_x,area.right()-actual.width()+1));ny=max(area.top(),min(proposed_y,area.bottom()-actual.height()+1))
                if not QRect(nx,ny,actual.width(),actual.height()).adjusted(-4,-4,4,4).contains(point):x,y=nx,ny;break
        delta=QPoint(x-actual.x(),y-actual.y())
        if not delta.isNull():tip.move(tip.pos()+delta)
    def menu(self,point):
        self.clear_hover()
        from .feedback import MotionMenu
        menu=MotionMenu('Слои миникарты',self.widget,motion=self.editor.motion)
        for key,title in [('code','Обзор кода')]+[(key,title) for key,title,kinds in GROUPS]:
            action=menu.addAction(title);action.setCheckable(True);action.setChecked(self.layer(key));action.toggled.connect(lambda enabled,k=key:self.set_layer(k,enabled))
        menu.addSeparator();menu.addAction('Обновить обзор').triggered.connect(self.source_changed)
        menu.addSeparator();action=menu.addAction('Переместить каретку сюда')
        number=line_at(self.widget.mapFromGlobal(point).y(),self.widget.height(),self.editor.document().blockCount())
        action.triggered.connect(lambda:self.editor.go_to(number))
        try:menu.exec(point)
        finally:menu.deleteLater()
    def dispose(self,*_):
        if self.closed:return
        self.closed=True;self.timer.stop();self.clear_hover();self.cancel()
        if self._visibility_window is not None and isValid(self._visibility_window):
            self._visibility_window.visibilityChanged.disconnect(self.window_visibility)
        self._visibility_window=None
        if self.manager is not None:self.manager.close();self.manager.drain()
        self.code=None;self.counts=None;self.image=None
