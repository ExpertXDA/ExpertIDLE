"""Explicit recording and detached replay UI. Heavy data work stays in TraceService."""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
import html
import uuid
import weakref
from PySide6.QtCore import QObject,Signal,Qt,QTimer,QAbstractTableModel,QModelIndex,QSize,Property,QRectF,QPointF,QSignalBlocker
from PySide6.QtGui import QTextCursor,QTextCharFormat,QColor,QPainter,QLinearGradient,QPen
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QBoxLayout,QLabel,QTableView,QTreeWidget,QTreeWidgetItem,
    QSplitter,QLineEdit,QComboBox,QPlainTextEdit,QFileDialog,QMessageBox,QAbstractItemView,QScrollArea,QFrame,QSizePolicy,QHeaderView)
from shiboken6 import isValid
from .design import Button,C,ElidedLabel,MotionSlider,code_font
from .effects import MotionBand
from .materials import GlassCard
from .review import ReviewDialog
from .theme_runtime import T,theme_styles,TSS,theme_rgba
from ..documents import selection_source
from ..trace_service import TraceService,TraceBusy


def value_text(node):
    kind=node['kind']
    if kind=='str':return repr(node['value'][:160])+('…' if node.get('truncated') or len(node['value'])>160 else '')
    if kind=='bytes':return 'bytes '+node['value'][:160]+('…' if node.get('truncated') else '')
    if kind in ('int','float'):return node.get('value',str(node.get('bits',''))+' bits')
    if kind=='complex':return '('+', '.join(node['value'])+')'
    if kind=='none':return 'None'
    if kind=='bool':return 'True' if node['value'] else 'False'
    if kind=='object':return '<'+node['type']+' · снимок недоступен>'
    if kind=='reference':return '↩ #'+str(node['ref'])
    if kind=='omitted':return '… '+node['reason']
    return str(node.get('size',0))+' элементов'+(' · частично' if node.get('truncated') else '')


def event_text(kind):
    return {'line':'Перед выполнением строки','call':'Вход в функцию','return':'Функция вернула результат',
            'exception':'Возникло исключение','stdout':'Программа вывела текст','stderr':'Сообщение об ошибке',
            'opcode':'Внутренний шаг Python'}.get(kind,'Событие выполнения')


class EventTable(QAbstractTableModel):
    def __init__(self,controller):
        super().__init__(controller);self.controller=controller;self.count=0;self.pages=OrderedDict();self.pending=set()
    def rowCount(self,parent=QModelIndex()):return 0 if parent.isValid() else self.count
    def columnCount(self,parent=QModelIndex()):return 0 if parent.isValid() else 4
    def headerData(self,section,orientation,role=Qt.ItemDataRole.DisplayRole):
        if role==Qt.ItemDataRole.DisplayRole:return ('Шаг','Событие','Исходник','Функция')[section] if orientation==Qt.Orientation.Horizontal else section+1
    def data(self,index,role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or role not in (Qt.ItemDataRole.DisplayRole,Qt.ItemDataRole.ToolTipRole):return None
        start=index.row()//64*64;rows=self.pages.get(start)
        if rows is None or index.row()-start>=len(rows):
            if start not in self.pending and len(self.pending)<4:
                if self.controller.ask('page',start=start,count=64,quiet=True):self.pending.add(start)
            return '…' if index.column()==1 else ''
        row=rows[index.row()-start]
        text=(str(row['index']+1),row['event'],row['path']+':'+str(row['line']),row['function'])[index.column()]
        return '<qt>'+html.escape(text)+'</qt>' if role==Qt.ItemDataRole.ToolTipRole else text
    def reset(self):
        self.beginResetModel();self.count=0;self.pages.clear();self.pending.clear();self.endResetModel()
    def grow(self,count):
        if count<self.count:self.reset()
        if count>self.count:
            previous=self.count
            if previous%64:self.pages.pop(previous//64*64,None)
            self.beginInsertRows(QModelIndex(),previous,count-1);self.count=count;self.endInsertRows()
    def receive(self,value):
        start=value['start'];self.pending.discard(start);self.pages[start]=value['rows'];self.pages.move_to_end(start)
        while len(self.pages)>4:self.pages.popitem(last=False)
        if self.count:self.dataChanged.emit(self.index(0,0),self.index(self.count-1,3))


class Values(QTreeWidget):
    motion_effect='trace_locals'
    MAX_MARKS=32

    def __init__(self,motion):
        super().__init__();self.setHeaderLabels(['Имя','Значение','Тип']);self.setColumnWidth(0,125);self.setColumnWidth(2,95)
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)
        self.setAccessibleName('Записанные локальные переменные');self.itemExpanded.connect(self.expand_value);self.used=0
        self.motion=motion;self._frame_id=None;self._phase=1.;self.changed=set()
        self.setAlternatingRowColors(True);self.setUniformRowHeights(True)

    def getPhase(self):return self._phase
    def setPhase(self,value):
        self._phase=value
        if value>=1.:self.changed.clear()
        self.viewport().update()
    phase=Property(float,getPhase,setPhase)

    def stop_marks(self):
        self.motion.cancel(self,b'phase');self.setPhase(1.)

    def clear(self):
        self._frame_id=None;self.stop_marks();super().clear()

    def add_value(self,parent,name,node):
        if self.used>=512:return
        self.used+=1;item=QTreeWidgetItem(parent,[name,value_text(node),node.get('type',node['kind'])]);item.setData(0,Qt.ItemDataRole.UserRole,node)
        if node.get('items'):QTreeWidgetItem(item,['…'])
    def populate(self,values,extra=None,frame_id=None,animate=False):
        previous={}
        if animate and self.isVisible() and frame_id is not None and frame_id==self._frame_id:
            for row in range(min(self.topLevelItemCount(),self.MAX_MARKS)):
                item=self.topLevelItem(row);previous[item.text(0)]=item.text(1)
        self.clear();self.used=0;self._frame_id=frame_id
        for name,node in values.items():self.add_value(self,name,node)
        if extra is not None:self.add_value(self,'return',extra)
        if previous:
            for row in range(min(self.topLevelItemCount(),self.MAX_MARKS)):
                item=self.topLevelItem(row)
                if previous.get(item.text(0))!=item.text(1):self.changed.add(row)
        if self.changed:
            self.setPhase(0.);self.motion.animate(self,b'phase',1.,460)

    def drawRow(self,painter,options,index):
        super().drawRow(painter,options,index)
        if not index.parent().isValid() and index.row() in self.changed:
            rect=QRectF(options.rect).adjusted(2,3,-2,-3)
            shade=theme_rgba('base.violet',round(220*(1.-self._phase)*self.motion.strength()))
            painter.save();painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(shade)
            painter.drawRoundedRect(QRectF(rect.left(),rect.top(),3,rect.height()),1.5,1.5)
            painter.restore()

    def hideEvent(self,event):
        self.stop_marks();super().hideEvent(event)
    def expand_value(self,item):
        node=item.data(0,Qt.ItemDataRole.UserRole)
        if not node or item.data(0,Qt.ItemDataRole.UserRole+1):return
        item.setData(0,Qt.ItemDataRole.UserRole+1,True);item.takeChildren()
        for index,child in enumerate(node.get('items',[])):
            if self.used>=512:QTreeWidgetItem(item,['…','Предел 512 узлов просмотра']);break
            if node['kind']=='dict':name=value_text(child[0]);child=child[1]
            else:name='['+str(index)+']'
            self.add_value(item,name,child)


class Launch(ReviewDialog):
    def __init__(self,controller,snapshot):
        super().__init__(controller.window,'Записать выполнение','Выполняется код выбранного снимка. Внешние файлы, сеть и другие эффекты не откатываются.')
        self.controller=controller;self.snapshot=snapshot;self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.Shape.NoFrame);scroll.setMinimumHeight(180)
        form=QWidget();fields=QVBoxLayout(form);fields.setContentsMargins(0,0,8,0);fields.setSpacing(7);scroll.setWidget(form)
        form.setAutoFillBackground(False);scroll.viewport().setAutoFillBackground(False);self.box.addWidget(scroll,1)
        description=QLabel(snapshot['title']+' · ревизия '+str(snapshot['context']['revision'])+'\nПроект: '+snapshot['root']+'\nPython: '+controller.window.interpreter)
        description.setTextFormat(Qt.TextFormat.PlainText);description.setWordWrap(True);fields.addWidget(description)
        preview=QPlainTextEdit(snapshot['source'][:4000]);preview.setReadOnly(True);preview.setFont(code_font(size=10));preview.setFixedHeight(100);preview.setAccessibleName('Предпросмотр снимка кода');fields.addWidget(preview)
        fields.addWidget(QLabel('Аргументы · один на строку'))
        self.arguments=QPlainTextEdit('\n'.join(snapshot.get('arguments',[])));self.arguments.setFixedHeight(60);self.arguments.setAccessibleName('Аргументы записи');fields.addWidget(self.arguments)
        fields.addWidget(QLabel('Ввод для input() · не сохраняется в историю или настройки'))
        self.stdin=QPlainTextEdit();self.stdin.setFixedHeight(70);self.stdin.setAccessibleName('Ввод для записываемого запуска');fields.addWidget(self.stdin)
        notice=QLabel('Записывается основной поток. До 25 000 событий и 60 с; в Eco — 5 000 событий. При лимите запись станет неполной, программа может продолжить работу. Отмена и предел памяти приёма завершают процесс.');notice.setWordWrap(True);fields.addWidget(notice)
        fields.addStretch(1)
        self.arguments.setPlaceholderText('Например: --verbose');self.stdin.setPlaceholderText('Ответы для input(), по одному на строку')
        for field in (preview,self.arguments,self.stdin):
            theme_styles(field,lambda:TSS('QPlainTextEdit {background:#101622;border:1px solid #303D54;border-radius:7px;padding:7px;}'))
        row=QHBoxLayout();row.addStretch();cancel=Button('Отмена',motion=self.motion);cancel.clicked.connect(self.reject);row.addWidget(cancel)
        run=Button('Выполнить с записью',glyph='play',tone='cyan',motion=self.motion);run.primary=True;run.clicked.connect(self.run);row.addWidget(run);self.box.addLayout(row)
    def run(self):
        args=self.arguments.toPlainText().splitlines();stdin=self.stdin.toPlainText()
        if self.controller.start(self.snapshot,args,stdin):self.accept()


class TraceTimeline(MotionSlider):
    motion_effect='trace_seek'

    def __init__(self,motion):
        super().__init__(motion)
        self._trail=0.
        self.setFixedHeight(40)

    def _changed(self,value):
        # The real thumb always follows the requested step immediately.
        self.setDisplay(float(value))

    def getTrail(self):return self._trail
    def setTrail(self,value):self._trail=value;self.update()
    trail=Property(float,getTrail,setTrail)

    def move_to(self,index,previous,animate):
        baseline=self._trail if (id(self),b'trail') in self.motion.active else float(previous)
        self.motion.cancel(self,b'trail')
        with QSignalBlocker(self):self.setValue(index)
        self.setDisplay(float(index))
        if animate and previous>=0 and previous!=index:
            self.setTrail(baseline);self.motion.animate(self,b'trail',float(index),270)
        else:self.setTrail(float(index))

    def paintEvent(self,event):
        super().paintEvent(event)
        if self.maximum()==self.minimum():return
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        left=12.;width=max(1.,self.width()-24.);y=self.height()/2+12
        p.setPen(QPen(theme_rgba('base.cyan',90),1))
        ticks=8 if self.width()>480 else 4
        for i in range(ticks+1):
            x=left+width*i/ticks;p.drawLine(QPointF(x,y),QPointF(x,y+3))
        if self._trail!=self.value():
            def at(value):
                ratio=(value-self.minimum())/max(1,self.maximum()-self.minimum())
                ratio=max(0.,min(1.,ratio))
                if self.layoutDirection()==Qt.LayoutDirection.RightToLeft:ratio=1.-ratio
                return left+width*ratio
            a,b=sorted((at(self._trail),at(self.value())))
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(theme_rgba('base.violet',round(215*self.motion.strength())))
            p.drawRoundedRect(QRectF(a,y-3,max(1.,b-a),3),1.5,1.5)
        p.end()

    def hideEvent(self,event):
        self.move_to(self.value(),-1,False);super().hideEvent(event)


class TraceStory(GlassCard):
    motion_effect='trace_step'

    def __init__(self,motion):
        super().__init__(motion=motion,raised=True)
        self._phase=1.;self.tone='base.cyan'

    def getPhase(self):return self._phase
    def setPhase(self,value):self._phase=value;self.update()
    phase=Property(float,getPhase,setPhase)

    def accent(self,kind,animate):
        self.tone={'call':'base.violet','exception':'base.pink','stderr':'base.pink',
                   'return':'base.green'}.get(kind,'base.cyan')
        self.motion.cancel(self,b'phase');self.setPhase(0. if animate else 1.)
        if animate:self.motion.animate(self,b'phase',1.,340)

    def paintEvent(self,event):
        super().paintEvent(event)
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen);p.setBrush(theme_rgba(self.tone,205))
        p.drawRoundedRect(QRectF(3.,16.,3.,max(12.,self.height()-32.)),1.5,1.5)
        if self._phase<1.:
            width=max(1.,self.width()-26.);center=13.+width*self._phase
            shine=QLinearGradient(center-130.,0.,center+130.,0.)
            shine.setColorAt(0.,theme_rgba(self.tone,0))
            shine.setColorAt(.5,theme_rgba(self.tone,round(56*(1.-self._phase)*self.motion.strength())))
            shine.setColorAt(1.,theme_rgba(self.tone,0))
            p.setBrush(shine);p.drawRoundedRect(QRectF(8.,7.,self.width()-16.,self.height()-14.),8.,8.)
        p.end()

    def hideEvent(self,event):
        self.motion.cancel(self,b'phase');self.setPhase(1.);super().hideEvent(event)


class History(QWidget):
    def minimumSizeHint(self):return super().minimumSizeHint().expandedTo(QSize(640,0))
    def sizeHint(self):return QSize(1000,480)
    def __init__(self,controller):
        super().__init__();self.controller=controller;self.current=-1;self.motion=controller.window.motion
        self.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Ignored)
        box=QVBoxLayout(self);self.box=box;box.setContentsMargins(12,8,12,8);box.setSpacing(7)
        self.notice=QLabel('Запиши запуск, чтобы посмотреть шаги, переменные и вывод.');self.notice.setObjectName('subtitle')
        self.notice.setWordWrap(True);self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Maximum);box.addWidget(self.notice)
        row=QHBoxLayout();self.record_controls=row
        for text,callback in [('Записать запуск…',controller.prepare),('Повторить',controller.repeat),('Остановить',controller.cancel)]:
            record=text=='Записать запуск…'
            button=Button(text,glyph='play' if record else None,small=True,motion=self.motion)
            button.primary=record;button.clicked.connect(callback);row.addWidget(button)
        row.addStretch();self.details_button=Button('Открыть подробности',glyph='chevron',tone='violet',small=True,motion=controller.window.motion);self.details_button.clicked.connect(self.toggle_details);row.addWidget(self.details_button);box.addLayout(row)
        self.story=TraceStory(self.motion);story=QVBoxLayout(self.story);story.setContentsMargins(18,9,16,9);story.setSpacing(4)
        self.story.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Maximum)
        self.story_title=QLabel('История пока пуста');self.story_title.setWordWrap(True)
        theme_styles(self.story_title,lambda:f"color:{T('base.white')};font-size:16px;font-weight:650;")
        story.addWidget(self.story_title)
        self.story_where=QLabel('Нажми «Записать запуск…» — ExpertIDLE сохранит шаги, переменные и вывод.');self.story_where.setTextFormat(Qt.TextFormat.PlainText);self.story_where.setWordWrap(True);story.addWidget(self.story_where)
        self.story_hint=QLabel('Потом можно листать выполнение как видео, не запуская код снова.');self.story_hint.setObjectName('subtitle');self.story_hint.setWordWrap(True);story.addWidget(self.story_hint)
        self.story.setAccessibleName('Краткое объяснение выбранного шага Time Travel')
        box.addWidget(self.story)
        self.replay_controls=QBoxLayout(QBoxLayout.Direction.TopToBottom)
        timeline=QHBoxLayout();timeline.setContentsMargins(0,0,0,0)
        self.slider=TraceTimeline(self.motion);self.slider.setAccessibleName('Шаг записанной истории')
        self.slider.setRange(0,0);self.slider.valueChanged.connect(self.select);timeline.addWidget(self.slider,1)
        self.counter=QLabel('0 / 0');self.counter.setMinimumWidth(75);self.counter.setFixedHeight(31);self.counter.setAlignment(Qt.AlignmentFlag.AlignCenter)
        theme_styles(self.counter,lambda:f"color:{T('base.white')};background:{T('base.panel')};"
                     f"border:1px solid {T('base.line')};border-radius:7px;padding:5px 8px;")
        timeline.addWidget(self.counter);self.replay_controls.addLayout(timeline,1)
        transport=QHBoxLayout()
        for title,callback in [('Первый',lambda:self.select(0)),('Назад',lambda:self.select(self.current-1)),('Вперёд',lambda:self.select(self.current+1)),('Последний',lambda:self.select(controller.model.count-1))]:
            button=Button(title,small=True,motion=controller.window.motion);button.setAccessibleName('История: '+title);button.clicked.connect(callback);transport.addWidget(button)
        self.play=Button('Просмотр',small=True,motion=self.motion);self.play.setAccessibleName('Автопросмотр истории')
        self.play.setMinimumWidth(82);self.play.clicked.connect(self.toggle_play);transport.addWidget(self.play)
        self.speed=QComboBox();self.speed.addItems(['1×','2×','5×']);self.speed.currentIndexChanged.connect(self.rate);transport.addWidget(self.speed)
        transport.addStretch();self.replay_controls.addLayout(transport)
        box.addLayout(self.replay_controls)
        self.advanced=QFrame();advanced_box=QVBoxLayout(self.advanced);advanced_box.setContentsMargins(0,5,0,0);advanced_box.setSpacing(7)
        self.details_band=MotionBand(self.motion,'trace_details',360);advanced_box.addWidget(self.details_band)
        tools=QHBoxLayout()
        for text,callback in [('Открыть запись…',controller.import_file),('Экспортировать…',controller.export_file),('Удалить историю',controller.clear)]:
            button=Button(text,small=True,motion=controller.window.motion);button.clicked.connect(callback);tools.addWidget(button)
        self.search=QLineEdit();self.search.setPlaceholderText('Поиск по файлу, функции или событию');self.search.setMaxLength(512)
        self.search.returnPressed.connect(controller.find_next);tools.addWidget(self.search,1);advanced_box.addLayout(tools)
        split=QSplitter();self.table=QTableView();self.table.setModel(controller.model);self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection);self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide();self.table.setColumnWidth(0,60);self.table.setColumnWidth(1,90);self.table.setColumnWidth(2,240)
        self.table.setShowGrid(False);self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setStretchLastSection(True);self.table.setAccessibleName('События записанного выполнения')
        self.table.selectionModel().currentRowChanged.connect(lambda current,previous:self.select(current.row()));split.addWidget(self.table)
        details=QWidget();v=QVBoxLayout(details);v.setContentsMargins(6,0,0,0)
        self.position=ElidedLabel('Выбери шаг — здесь появятся точное место, стек и значения.')
        self.position.setTextFormat(Qt.TextFormat.PlainText);self.position.setObjectName('subtitle');v.addWidget(self.position)
        frame_row=QHBoxLayout();self.stack=QComboBox();self.stack.setAccessibleName('Записанный стек вызовов');self.stack.currentIndexChanged.connect(controller.frame_changed);frame_row.addWidget(self.stack,1)
        source=Button('Снимок',glyph='code',tone='violet',small=True,motion=controller.window.motion);source.setToolTip('Открыть сохранённый исходник · только чтение');source.setAccessibleName('Открыть сохранённый исходник');source.clicked.connect(controller.source);frame_row.addWidget(source);v.addLayout(frame_row)
        self.values=Values(self.motion);v.addWidget(self.values,1)
        split.addWidget(details);split.setSizes([550,450]);advanced_box.addWidget(split,1)
        box.addWidget(self.advanced);box.addStretch(1);self.advanced.hide()
        self.timer=QTimer(self);self.timer.setInterval(200);self.timer.timeout.connect(self.tick)
    def toggle_details(self):
        visible=not self.advanced.isVisible();self.advanced.setVisible(visible)
        self.box.setStretchFactor(self.advanced,int(visible));self.box.setStretch(self.box.count()-1,int(not visible))
        self.update_density()
        dock=getattr(self.controller,'dock',None)
        if dock is not None:
            target=min(520,max(420,self.controller.window.height()-160)) if visible else 270
            self.controller.window.resizeDocks([dock],[target],Qt.Orientation.Vertical)
        self.details_button.setText('Скрыть подробности' if visible else 'Открыть подробности')
        self.details_button.setAccessibleName(self.details_button.text())
        if visible:
            QTimer.singleShot(0,self.sync_table)
            self.details_band.play()
    def update_density(self):
        detailed=not self.advanced.isHidden()
        compact=detailed and self.height()<515
        one_row=compact and self.width()>=900
        if one_row!=(self.record_controls.indexOf(self.notice)>=0):
            if one_row:
                self.box.removeWidget(self.notice)
                self.record_controls.insertWidget(3,self.notice,1)
            else:
                self.record_controls.removeWidget(self.notice)
                self.box.insertWidget(0,self.notice)
        self.box.setSpacing(4 if one_row else 7)
        self.advanced.layout().setSpacing(4 if one_row else 7)
        self.replay_controls.setDirection(QBoxLayout.Direction.LeftToRight if one_row else QBoxLayout.Direction.TopToBottom)
        self.story.layout().setContentsMargins(18,5 if one_row else 9,16,5 if one_row else 9)
        self.story_where.setVisible(not detailed)
        self.story_hint.setVisible(not detailed)
        self.position.setVisible(not compact)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'position'):
            self.update_density()
            if self.advanced.isVisible() and self.current>=0:QTimer.singleShot(0,self.sync_table)
    def rate(self):self.timer.setInterval((200,100,40)[self.speed.currentIndex()])
    def stop_play(self):self.timer.stop();self.play.setText('Просмотр')
    def toggle_play(self):
        if self.timer.isActive():self.stop_play()
        elif self.controller.model.count:self.timer.start();self.play.setText('Пауза')
    def tick(self):
        if self.current+1>=self.controller.model.count:self.stop_play()
        else:self.select(self.current+1)
    def select(self,index):
        if not 0<=index<self.controller.model.count:return
        previous=self.current;self.current=index
        self.slider.move_to(index,previous,self.animate_step())
        self.counter.setText(f'{index+1} / {self.controller.model.count}')
        if self.advanced.isVisible():self.sync_table()
        self.controller.select(index)
    def sync_table(self):
        if self.current<0 or not self.advanced.isVisible():return
        index=self.controller.model.index(self.current,0)
        with QSignalBlocker(self.table.selectionModel()):self.table.setCurrentIndex(index)
        self.table.scrollTo(index)
    def animate_step(self):
        return (self.isVisible() and not self.motion.suspended and bool(self.motion.strength())
                and not self.slider.isSliderDown() and not self.timer.isActive())
    def hideEvent(self,event):self.stop_play();super().hideEvent(event)


class TraceHistory(QObject):
    ready=Signal()
    def __init__(self,window):
        super().__init__(window);self.window=window;self.closed=False;self.running=False;self._stopping=False;self.run_id=None;self.origin=None;self.context={}
        self.requests={};self.generation=0;self.last=None;self.dialog=None;self.snapshot_dialog=None;self.view=None;self.wanted=None;self.select_request=None;self.summary={}
        self._poll_timer=QTimer(self)
        self._poll_timer.setSingleShot(True)
        self._poll_timer.setInterval(30)
        self._poll_timer.timeout.connect(self.poll)
        self.service=TraceService(notify=self.ready.emit)
        self.ready.connect(self.schedule_poll,Qt.ConnectionType.QueuedConnection)
        self.model=EventTable(self);self.panel=History(self)
        self.dock=window.dock('trace','Time Travel',self.panel,Qt.DockWidgetArea.BottomDockWidgetArea)
        self.dock.visibilityChanged.connect(self.visibility_changed)
        window.tabifiedDockWidgetActivated.connect(self.dock_activated)
        window.tabifyDockWidget(window.docks['console'],self.dock);self.dock.hide()
    def visibility_changed(self,visible):
        if not self.closed and not visible:self.panel.stop_play()
    def dock_activated(self,dock):
        if not self.closed and dock is not self.dock and self.dock in self.window.tabifiedDockWidgets(dock):self.panel.stop_play()
    def show(self):
        first=self.dock.isHidden();self.dock.show();self.dock.raise_()
        if first:self.window.resizeDocks([self.dock],[min(470,max(325,self.window.height()//2+45))],Qt.Orientation.Vertical)
    def ask(self,action,quiet=False,**payload):
        if self.closed:return None
        try:identity=self.service.submit(action,**({'run_id':self.run_id} if action in ('page','select','source','search','hotspots','insights') else {}),**payload)
        except (RuntimeError,ValueError) as exc:
            if not quiet:self.panel.notice.setText(str(exc))
            return None
        self.requests[identity]=(action,self.generation,payload);return identity
    def prepare(self,*,selection=False):
        if self.running:self.show();return
        if self.window.debug or self.window.kernel.state in ('busy','input','starting'):
            self.window.error('Заверши текущую отладку или выполнение перед записью.');return
        editor=self.window.editor()
        if editor is None:return
        root=Path(self.window.project).resolve();path=editor.model.file.path
        if path is not None:
            path=path.resolve()
            if not path.is_relative_to(root):root=path.parent
        else:path=root/('__unsaved_'+editor.model.identity[:12]+'.py')
        source=editor.model.text
        if selection:
            cursor=editor.textCursor()
            if not cursor.hasSelection():self.window.message('Выдели код для записи.');return
            line=editor.document().findBlock(cursor.selectionStart()).blockNumber()+1
            source=selection_source(cursor.selectedText().replace('\u2029','\n'),line)
        snapshot={'source':source,'path':str(path),'root':str(root),'title':editor.model.title+(' · выделение' if selection else ' · текущий буфер'),
            'context':{'document_id':editor.model.identity,'revision':editor.revision,'arguments':list(self.window.data['run_arguments'])},
            'arguments':list(self.window.data['run_arguments']),'editor':weakref.ref(editor)}
        self.open_launch(snapshot)
    def open_launch(self,snapshot):
        if self.dialog is not None and isValid(self.dialog):self.dialog.raise_();return
        self.dialog=Launch(self,snapshot);self.dialog.finished.connect(lambda *_:setattr(self,'dialog',None));self.dialog.show()
    def repeat(self):
        if self.last is None:self.prepare()
        elif not self.running:self.open_launch(self.last)
    def start(self,snapshot,args,stdin):
        if self.running or self.window.debug or self.window.kernel.state in ('busy','input','starting'):return False
        self.clear_marks();self.reset_view()
        self.generation+=1;self.run_id=uuid.uuid4().hex;self.origin=snapshot['editor'];self.context=dict(snapshot['context'])
        self.context['arguments']=args;self.model.reset();self.panel.current=-1;self.view=None;self.wanted=None;self.select_request=None
        identity=self.ask('start',run_id=self.run_id,source=snapshot['source'],path=snapshot['path'],root=snapshot['root'],
            context=self.context,arguments=args,stdin=stdin,interpreter=self.window.interpreter,eco=self.window.motion.economy)
        if identity is None:return False
        self.last={**snapshot,'arguments':list(args),'context':dict(self.context)};self.running=True;self._stopping=False
        self.window.run_button.set_busy(True);self.window.state_label.set_state('recording','Выполняется код · запись')
        self.panel.notice.setText('Выполняется код · запись основного потока…');self.show();return True
    def cancel(self):
        if self.running:self.ask('cancel');self.panel.notice.setText('Останавливаем записываемый процесс…')
    def clear(self):
        self._stopping=self.running;self.generation+=1;self.ask('clear');self.run_id=None;self.origin=None;self.context={}
        self.model.reset();self.reset_view()
        if self.dialog is not None and isValid(self.dialog):self.dialog.reject()
        self.wanted=None;self.select_request=None;self.last=None;self.clear_marks();self.panel.notice.setText('История удалена из памяти.')
        if not self._stopping:self.running=False;self.window.run_button.set_busy(False)
    def reset_view(self):
        self.panel.stop_play();self.panel.current=-1;self.panel.values.clear();self.panel.stack.clear();self.view=None;self.summary={}
        with QSignalBlocker(self.panel.slider):self.panel.slider.setRange(0,0)
        self.panel.slider.move_to(0,-1,False);self.panel.counter.setText('0 / 0')
        self.panel.story.accent('',False)
        if self.window._algorithm_visualizer is not None:self.window._algorithm_visualizer.clear()
        self.panel.position.setText('Выбери шаг. line = состояние перед выполнением строки.')
        self.panel.story_title.setText('История пока пуста')
        self.panel.story_where.setText('Нажми «Записать запуск…» — ExpertIDLE сохранит шаги, переменные и вывод.')
        self.panel.story_hint.setText('Потом можно листать выполнение как видео, не запуская код снова.')
        if self.snapshot_dialog is not None and isValid(self.snapshot_dialog):self.snapshot_dialog.close()
        self.snapshot_dialog=None
    def select(self,index,frame_id=None):
        self.wanted=(index,frame_id);self.pump_selection()
    def pump_selection(self):
        if self.select_request is None and self.wanted is not None and self.run_id is not None:
            index,frame=self.wanted;extra={} if frame is None else {'frame_id':frame}
            self.select_request=self.ask('select',index=index,**extra)
    def frame_changed(self,index):
        if self.view is not None and index>=0:self.select(self.panel.current,self.panel.stack.itemData(index))
    def source(self):
        path=self.view['event']['path'] if self.view is not None else self.context.get('path')
        if path:self.ask('source',path=path)
    def open_insight(self,editor,index):
        if (self.run_id is None or self.origin is None or self.origin() is not editor
                or editor.insight_run_id!=self.run_id or editor.revision!=self.context.get('revision')):return
        self.show();self.panel.select(index)
    def find_next(self):
        if self.run_id is not None:self.ask('search',query=self.panel.search.text(),start=max(0,self.panel.current+1),limit=1)
    def import_file(self):
        if self.running:self.panel.notice.setText('Сначала останови текущую запись.');return
        path,_=QFileDialog.getOpenFileName(self.window,'Открыть историю выполнения','','История ExpertIDLE (*.eidtrace)')
        if path:
            self.generation+=1;self.clear_marks();self.origin=None;self.model.pending.clear();self.model.pages.clear();self.ask('import',path=path);self.show()
    def export_file(self):
        if self.running or self.run_id is None:self.panel.notice.setText('Сначала заверши запись.');return
        result=QMessageBox.warning(self.window,'Приватные значения','Запись может содержать пароли, токены и другие личные данные из переменных и аргументов. Сохранить её в файл?',QMessageBox.StandardButton.Save|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)
        if result!=QMessageBox.StandardButton.Save:return
        path,_=QFileDialog.getSaveFileName(self.window,'Экспорт истории','','История ExpertIDLE (*.eidtrace)')
        if path:self.ask('save',path=path,allow_private=True,replace=True)
    def clear_marks(self):
        for editor in self.window.editors():
            editor._trace_line=None;editor.trace_hotspots={};editor.trace_revision=-1;editor.clear_insights();editor.update_selections();editor.minimap.overview.markers_changed()
    def document_changed(self,editor):
        if self.origin is not None and self.origin() is editor:
            editor._trace_line=None;editor.update_selections();self.panel.notice.setText('Исходник изменён · значения относятся к сохранённому снимку запуска.')
    def editor_closed(self,editor):
        if self.origin is not None and self.origin() is editor:self.clear();self.last=None
    def schedule_poll(self):
        if self.closed:return
        if not self.running:
            self.poll()
        elif not self._poll_timer.isActive():
            self._poll_timer.start()
    def poll(self):
        if self.closed:return
        responses,state=self.service.drain()
        for response in responses:
            route=self.requests.pop(response['id'],None)
            if route is None or route[1]!=self.generation:continue
            action,_,payload=route
            if response.get('error'):
                self.panel.notice.setText(response['error'])
                if action=='start':self.running=False
                if action=='page':self.model.pending.discard(payload['start'])
                if response['id']==self.select_request:self.select_request=None
                continue
            value=response.get('value')
            if action=='import':
                self.run_id=value['run_id'];self.model.reset();self.reset_view();self.wanted=None;self.select_request=None
            elif action=='page':self.model.receive(value)
            elif action=='select':
                self.select_request=None
                requested=(payload['index'],payload.get('frame_id'))
                if requested==self.wanted:self.present(value);self.wanted=None
                self.pump_selection()
            elif action=='source':self.show_source(value)
            elif action=='search':
                if value:self.panel.select(value[0]);self.panel.table.scrollTo(self.model.index(value[0],0))
                elif payload['start']:self.ask('search',query=payload['query'],start=0,limit=1)
                else:self.panel.notice.setText('Совпадений в записанных событиях нет.')
            elif action=='hotspots':
                editor=self.origin() if self.origin is not None else None
                if editor is not None and isValid(editor) and editor.revision==self.context.get('revision'):
                    editor.trace_revision=editor.revision;editor.trace_hotspots=value;editor.minimap.overview.markers_changed()
            elif action=='insights':
                editor=self.origin() if self.origin is not None else None
                if editor is not None and isValid(editor) and editor.revision==self.context.get('revision'):
                    editor.set_insights(self.run_id,self.context['revision'],value['badges'])
                    if value.get('omitted'):self.panel.notice.setText(self.panel.notice.text()+f" · ещё {value['omitted']} строк свёрнуто")
            elif action=='save':self.panel.notice.setText('Запись экспортирована. Файл содержит приватные значения.')
        if state is not None and state['status']=='empty' and self.run_id is None and self._stopping:
            # clear is an asynchronous stop; don't enable another execution
            # mode until the owned process tree has actually exited.
            if self.service.stats()['worker']['active']==0:
                self._stopping=False;self.running=False;self.window.run_button.set_busy(False);self.window.state_label.set_state('ready','Готово')
        if state is not None and state['run_id']==self.run_id and self.run_id is not None:
            self.summary=state.get('summary',self.summary)
            self.running=state['status']=='recording';self.context.update(state.get('context',{}));self.model.grow(state['count'])
            self.panel.slider.setMaximum(max(0,state['count']-1));self.panel.counter.setText(f'{max(0,self.panel.current+1)} / {state["count"]}')
            status_label={'completed':'Запись завершена','loaded':'Открыта сохранённая история','error':'Ошибка выполнения','cancelled':'Запись отменена'}.get(state['status'],'История выполнения')
            self.panel.notice.setText(('Выполняется код · запись…' if self.running else status_label)+(' · неполная: '+str(state['reason']) if state['partial'] else ''))
            origin=self.origin() if self.origin is not None else None
            if origin is not None and isValid(origin) and origin.revision!=self.context.get('revision'):
                self.panel.notice.setText(self.panel.notice.text()+' · исходник изменён')
            if not self.running:
                self.window.run_button.set_busy(False);self.window.state_label.set_state('warning' if state['status']=='error' else 'ready',status_label)
                for stream in ('stdout','stderr'):
                    if state.get(stream):self.window.console.output.append(state[stream],'error' if stream=='stderr' else 'stdout')
                summary=state.get('summary',{});exception=summary.get('exception')
                if exception:
                    args=exception.get('arguments',{}).get('items',[])
                    text=exception['type']+(': '+', '.join(value_text(node) for node in args[:3]) if args else '')
                    frames=exception.get('frames',[])
                    if frames:text+='\n'+'\n'.join('  '+frame['path']+':'+str(frame['line'])+' · '+frame['function'] for frame in frames)
                    elif exception.get('syntax_line'):text+=' · строка '+str(exception['syntax_line'])
                    self.window.console.output.append('\n[Запись] '+text+'\n','error')
                if state.get('error'):self.window.console.output.append('\n[Запись] '+state['error']['message']+'\n','error')
                if summary.get('program_status')=='exited':self.window.console.output.append('\n[Запись] SystemExit: '+value_text(summary['exit'])+'\n','error')
                if self.model.count and self.panel.current<0:self.panel.select(self.model.count-1)
                path=self.context.get('path')
                if path and self.origin is not None:
                    self.ask('hotspots',path=path);self.ask('insights',path=path)
    def present(self,value):
        self.view=value;event=value['event'];self.panel.position.setText(f"{event['path']}:{event['line']} · {event['function']} · {event['event']} · поток {event['thread_id']}"+(' · приостановка' if event.get('suspended') else ''))
        self.panel.story_title.setText(f"Шаг {value['index']+1}: {event_text(event['event'])}")
        self.panel.story_where.setText(f"{event['function']}() · строка {event['line']} · {Path(event['path']).name}")
        local_count=len(event.get('locals',{}).get('values',{}));stack_count=len(value.get('stack',[]))
        self.panel.story_hint.setText(f"Переменные {local_count}  ·  Кадры стека {stack_count}")
        animate=self.panel.animate_step()
        self.panel.story.accent(event['event'],animate and self.window.motion.enabled('trace_step'))
        self.panel.stack.setToolTip('<qt>'+html.escape(self.panel.position.text())+'</qt>')
        self.panel.position.setToolTip(self.panel.stack.toolTip())
        self.panel.stack.blockSignals(True);self.panel.stack.clear()
        for row in value['stack']:self.panel.stack.addItem(f"{row['function']} · {row['path']}:{row['line']}",row['frame_id'])
        selected=next((i for i,row in enumerate(value['stack']) if row['frame_id']==event['frame_id']),0);self.panel.stack.setCurrentIndex(selected);self.panel.stack.blockSignals(False)
        self.panel.values.populate(event['locals']['values'],event.get('return'),event['frame_id'],
                                   animate and self.window.motion.enabled('trace_locals'))
        editor=self.origin() if self.origin is not None else None
        if editor is not None and isValid(editor) and editor.revision==self.context.get('revision') and event['path']==self.context.get('path'):
            editor._trace_line=event['line'];editor.update_selections()
        if self.window._algorithm_visualizer is not None:
            self.window._algorithm_visualizer.set_snapshot(self.run_id,value['index'],event,value['stack'])
    def show_source(self,value):
        if value['source'] is None:self.panel.notice.setText('Для этого файла снимок исходника не записан. Текущий файл автоматически не подставляется.');return
        if self.snapshot_dialog is not None and isValid(self.snapshot_dialog):self.snapshot_dialog.close()
        dialog=ReviewDialog(self.window,'Исходник записи',value['path']+' · только чтение · текущий файл не изменяется');dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        edit=QPlainTextEdit(value['source']);edit.setReadOnly(True);edit.setFont(code_font(size=11));edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap);edit.setAccessibleName('Сохранённый исходник записи');dialog.box.addWidget(edit,1)
        if self.view is not None:
            block=edit.document().findBlockByNumber(max(0,self.view['event']['line']-1));cursor=QTextCursor(block);edit.setTextCursor(cursor);edit.centerCursor()
        elif self.summary.get('exception',{}).get('syntax_line'):
            block=edit.document().findBlockByNumber(max(0,self.summary['exception']['syntax_line']-1));edit.setTextCursor(QTextCursor(block));edit.centerCursor()
        self.snapshot_dialog=dialog;dialog.show()
    def dispose(self):
        if self.closed:return
        self.closed=True;self._poll_timer.stop();self.panel.stop_play()
        for dialog in (self.dialog,self.snapshot_dialog):
            if dialog is not None and isValid(dialog):dialog.close()
        self.service.close();self.requests.clear();self.last=None;self.view=None
