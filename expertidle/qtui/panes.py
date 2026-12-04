"""Interactive Qt panes: console, variables, terminal, palette and diagnostics."""
from __future__ import annotations
from .theme_runtime import T, TSS, theme_styles, theme_rgba
import os
import re
from pathlib import Path
from PySide6.QtCore import Qt, Signal, QTimer, QRectF, QPoint, QSize, Property, QRect, QSignalBlocker
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QTextCursor, QTextCharFormat, QKeySequence
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QPlainTextEdit,
    QTreeWidget,QTreeWidgetItem,QListWidget,QListWidgetItem,QDialog,QAbstractScrollArea,
    QApplication,QMessageBox,QGraphicsDropShadowEffect,QGraphicsOpacityEffect,QFrame,QStyledItemDelegate,QStyle,QHeaderView)
from .design import C,Button,ElidedLabel,Motion,blend,icon,code_font
from .effects import SessionStatus,TrafficBand
from ..terminal_screen import Screen
from ..processes import ProcessSession


def layout(widget,margin=8,vertical=True):
    box=QVBoxLayout(widget) if vertical else QHBoxLayout(widget)
    box.setContentsMargins(margin,margin,margin,margin);box.setSpacing(7);return box


from .console import Console, ConsoleInput, Output


class VariableTree(QTreeWidget):
    expandRequested=Signal(object,dict)
    editRequested=Signal(object,dict)
    def __init__(self,parent=None):
        super().__init__(parent);self.setColumnCount(3);self.setHeaderLabels(['Имя','Значение','Тип']);self.setAlternatingRowColors(True)
        self.filter_text='';self.setAnimated(True);self.setIndentation(15)
        from .presentation import VariableDelegate,EmptyState
        self.setItemDelegate(VariableDelegate(self));self.empty=EmptyState(self.viewport(),'variables','Пока нет переменных','Запустите файл или выполните команду в консоли Python.')
        self.setColumnWidth(0,105);self.setColumnWidth(2,83);self.header().setStretchLastSection(False);self.header().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)
        self.itemExpanded.connect(self.expand);self.itemDoubleClicked.connect(lambda item,col:self.editRequested.emit(item,item.data(0,Qt.ItemDataRole.UserRole) or {}))
    def set_items(self,items):
        self.clear();self.add_items(None,items);self.empty.setVisible(not bool(items));self.filter_items(self.filter_text)
    def filter_items(self,text):
        self.filter_text=text.casefold().strip()
        def visit(item):
            own=not self.filter_text or self.filter_text in ' '.join(item.text(c) for c in range(3)).casefold()
            children=[visit(item.child(i)) for i in range(item.childCount())]
            visible=own or any(children);item.setHidden(not visible);return visible
        for i in range(self.topLevelItemCount()):visit(self.topLevelItem(i))
    def add_items(self,parent,items,parent_ref=None):
        for data in items:
            item=QTreeWidgetItem([str(data.get('name','')),str(data.get('value','')),str(data.get('type',''))])
            meta={**data,'parent_ref':parent_ref};item.setData(0,Qt.ItemDataRole.UserRole,meta)
            item.setToolTip(1,str(data.get('value','')))
            if parent:parent.addChild(item)
            else:self.addTopLevelItem(item)
            if data.get('handle') or data.get('variablesReference'):
                item.setForeground(0,QColor(C['cyan']));item.addChild(QTreeWidgetItem(['…']))
    def expand(self,item):
        data=item.data(0,Qt.ItemDataRole.UserRole) or {}
        if data.get('loaded'):return
        if item.childCount():item.takeChildren()
        data['loaded']=True;item.setData(0,Qt.ItemDataRole.UserRole,data);self.expandRequested.emit(item,data)
    def fill(self,item,result):
        try:
            if item.treeWidget() is not self:return
            item.takeChildren();data=item.data(0,Qt.ItemDataRole.UserRole) or {}
            reference=data.get('handle') or data.get('variablesReference')
            self.add_items(item,result.get('items',result.get('variables',[])),reference)
            if result.get('next') is not None:
                more=QTreeWidgetItem(['Ещё 100…']);more.setData(0,Qt.ItemDataRole.UserRole,{'handle':reference,'offset':result['next'],'more':True});item.addChild(more);more.addChild(QTreeWidgetItem(['…']))
            if result.get('stale'):item.addChild(QTreeWidgetItem(['Данные устарели. Обновите список.']))
        except RuntimeError:pass


class TerminalCanvas(QAbstractScrollArea):
    outputReceived=Signal()

    def __init__(self,parent=None,motion=None):
        super().__init__(parent);self.screen=Screen();self.session=None;self.dirty=True;self.selection=None;self.selection_end=None
        self.motion=motion;self._cursor_pulse=0.;self._cursor_dirty=QRect()
        from .living import OutputFlow
        self.flow=OutputFlow(self,motion)
        self.setFont(code_font(size=12));self.setFocusPolicy(Qt.FocusPolicy.StrongFocus);self.viewport().setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.verticalScrollBar().valueChanged.connect(lambda *_:self.viewport().update())
    def cell_size(self):
        metrics=QFontMetricsF(self.font());return metrics.horizontalAdvance('M'),metrics.height()+2
    def attach(self,session):self.session=session;self.resize_terminal()
    def feed(self,text):
        self.flow.finish()
        old_history=len(self.screen.history)
        bar=self.verticalScrollBar();follow=bar.value()>=bar.maximum();self.screen.feed(text)
        bar.setRange(0,len(self.screen.history));bar.setPageStep(self.screen.rows)
        if follow:bar.setValue(bar.maximum())
        rows=range(len(self.screen.history)+max(0,self.screen.row-text.count('\n')),len(self.screen.history)+self.screen.row+1)
        self.flow.notify(rows,text,stable=follow and old_history==len(self.screen.history) and '\x1b' not in text and '\r' not in text and '\b' not in text)
        if self.screen.alternate is None and '\n' in text:self.outputReceived.emit()
        if self.screen.alternate is not None and self._cursor_pulse:self.stop_cursor_pulse()
        self.viewport().update()
    def resize_terminal(self):
        w,h=self.cell_size();cols=max(20,int((self.viewport().width()-16)/w));rows=max(5,int((self.viewport().height()-10)/h))
        self.screen.resize(cols,rows)
        if self.session:self.session.resize(cols,rows)
    def resizeEvent(self,event):super().resizeEvent(event);self.resize_terminal()
    def cursor_box(self):
        cw,ch=self.cell_size()
        return QRectF(8+self.screen.col*cw,5+self.screen.row*ch,cw,ch)
    def getPulse(self):return self._cursor_pulse
    def setPulse(self,value):
        self._cursor_pulse=value
        dirty=self.cursor_box().adjusted(-3,-3,3,3).toAlignedRect()
        self.viewport().update(self._cursor_dirty.united(dirty));self._cursor_dirty=dirty
    cursorPulse=Property(float,getPulse,setPulse)
    def pulse_cursor(self):
        if (self.motion is not None and self.isVisible() and not self.motion.suspended and self.motion.strength()
                and self.motion.enabled('terminal_cursor') and self.screen.alternate is None):
            self.motion.cancel(self,b'cursorPulse');self.setPulse(1.)
            self.motion.animate(self,b'cursorPulse',0.,310)
    def stop_cursor_pulse(self):
        if self.motion is not None:self.motion.cancel(self,b'cursorPulse')
        self.setPulse(0.)
    def hideEvent(self,event):
        self.stop_cursor_pulse();super().hideEvent(event)
    def paintEvent(self,event):
        p=QPainter(self.viewport());p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        dirty=event.rect();background=T('terminal.background');foreground=T('terminal.text')
        p.fillRect(dirty,QColor(background))
        normal=self.font();bold_font=QFont(normal);bold_font.setBold(True);p.setFont(normal)
        is_bold=normal.bold()
        cw,ch=self.cell_size();start=self.verticalScrollBar().value()
        baseline=QFontMetricsF(normal).ascent()
        first=max(0,int((dirty.top()-5)//ch)-1)
        stop=min(self.screen.rows,int((dirty.bottom()-5)//ch)+2)
        left=max(0,int((dirty.left()-8)//cw)-1)
        right=max(left,int((dirty.right()-8)//cw)+2)
        selection=None
        if self.selection is not None and self.selection_end is not None:selection=sorted([self.selection,self.selection_end])
        selection_color=QColor(T('detail.30475a'));colors={}
        for y,row in enumerate(self.screen.iter_rows(start+first,start+max(first,stop)),first):
            factor=self.flow.factor(start+y) if selection is None else 1.
            for x in range(left,min(right,len(row))):
                cell=row[x]
                rx,ry=8+x*cw,5+y*ch
                if cell.bg!='bg':p.fillRect(QRectF(rx,ry,cw,ch),QColor(foreground if cell.bg=='fg' else cell.bg))
                if selection and selection[0]<=(start+y,x)<=selection[1]:p.fillRect(QRectF(rx,ry,cw,ch),selection_color)
                if cell.char and cell.char!=' ':
                    color=foreground if cell.fg=='fg' else background if cell.fg=='bg' else cell.fg
                    key=(color,factor)
                    shade=colors.get(key)
                    if shade is None:
                        shade=QColor(color) if factor==1. else blend(background,color,factor)
                        if len(colors)<64:colors[key]=shade
                    if cell.bold!=is_bold:
                        p.setFont(bold_font if cell.bold else normal);is_bold=cell.bold
                    p.setPen(shade);p.drawText(QPoint(int(rx),int(ry+baseline)),cell.char)
        if self.hasFocus() and self.screen.cursor_visible and start==len(self.screen.history):
            rect=self.cursor_box()
            if self._cursor_pulse:
                alpha=int(110*self._cursor_pulse*self.motion.strength())
                p.fillRect(rect.adjusted(-2,-2,2,2),theme_rgba('base.cyan',alpha))
            p.setPen(QPen(QColor(C['cyan']),1.3));p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(rect)
        p.end()
    def send(self,text):
        if self.session:
            try:self.session.write(text)
            except (OSError,RuntimeError) as exc:self.feed('\r\n'+str(exc)+'\r\n')
    def copy(self):
        if self.selection is None or self.selection_end is None:return
        (a,b),(c,d)=sorted([self.selection,self.selection_end])
        text=[]
        for n,row in enumerate(self.screen.iter_rows(a,c+1),a):
            text.append(''.join(x.char for x in row[b if n==a else 0:(d+1) if n==c else None]).rstrip())
        QApplication.clipboard().setText('\n'.join(text))
    def paste(self):
        text=QApplication.clipboard().text().replace('\r\n','\n').replace('\r','\n')
        if '\n' in text or '\x1b' in text:
            answer=QMessageBox.question(self,'Вставка в терминал','Текст содержит переносы строк или управляющие символы. Оболочка может выполнить команды сразу. Вставить?',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
            if answer!=QMessageBox.StandardButton.Yes:return
        text=text.replace('\x1b','')
        if self.screen.bracketed_paste:text='\x1b[200~'+text+'\x1b[201~'
        self.send(text)
    def keyPressEvent(self,event):
        ctrl=bool(event.modifiers()&Qt.KeyboardModifier.ControlModifier);shift=bool(event.modifiers()&Qt.KeyboardModifier.ShiftModifier);key=event.key()
        if ctrl and shift and key==Qt.Key.Key_C:self.copy();return
        if (ctrl and shift and key==Qt.Key.Key_V) or (shift and key==Qt.Key.Key_Insert):self.paste();return
        if ctrl and key==Qt.Key.Key_C:
            if self.session:self.session.interrupt()
            return
        keys={Qt.Key.Key_Return:'\r',Qt.Key.Key_Enter:'\r',Qt.Key.Key_Backspace:'\x7f',Qt.Key.Key_Tab:'\t',Qt.Key.Key_Escape:'\x1b',Qt.Key.Key_Up:'\x1b[A',Qt.Key.Key_Down:'\x1b[B',Qt.Key.Key_Right:'\x1b[C',Qt.Key.Key_Left:'\x1b[D',Qt.Key.Key_Home:'\x1b[H',Qt.Key.Key_End:'\x1b[F',Qt.Key.Key_Delete:'\x1b[3~',Qt.Key.Key_PageUp:'\x1b[5~',Qt.Key.Key_PageDown:'\x1b[6~'}
        if ctrl and Qt.Key.Key_A<=key<=Qt.Key.Key_Z:self.send(chr(int(key)-int(Qt.Key.Key_A)+1))
        elif key in keys:
            if self.session and key in (Qt.Key.Key_Return,Qt.Key.Key_Enter):self.pulse_cursor()
            self.send(keys[key])
        elif event.text():self.send(event.text())
        event.accept()
    def cell_at(self,point):
        cw,ch=self.cell_size();return (max(0,int((point.y()-5)/ch))+self.verticalScrollBar().value(),max(0,min(self.screen.cols-1,int((point.x()-8)/cw))))
    def mousePressEvent(self,event):
        self.setFocus();self.selection=self.cell_at(event.position());self.selection_end=self.selection;self.viewport().update()
    def mouseMoveEvent(self,event):
        if event.buttons()&Qt.MouseButton.LeftButton:self.selection_end=self.cell_at(event.position());self.viewport().update()


class Terminal(QWidget):
    def __init__(self,motion,parent=None):
        super().__init__(parent);self.motion=motion;box=layout(self,10);row=QHBoxLayout()
        self.state=SessionStatus(motion,'terminal_state');self.state.setObjectName('shell_state')
        self.state.setContentsMargins(15,0,0,0);self.state.set_state('offline','Не запущен');row.addWidget(self.state)
        self.info=ElidedLabel('Системная оболочка');self.info.setObjectName('subtitle');row.addWidget(self.info,1)
        copy=Button('Копировать',motion=motion,small=True);row.addWidget(copy)
        self.start_button=Button('Новый терминал',glyph='terminal',tone='cyan',motion=motion,small=True);self.start_button.primary=True;row.addWidget(self.start_button)
        self.stop_button=Button('',glyph='stop',tone='pink',motion=motion,small=True)
        self.stop_button.setAccessibleName('Прервать процесс терминала');self.stop_button.setToolTip('Прервать процесс · Ctrl+C');self.stop_button.setEnabled(False)
        row.addWidget(self.stop_button);box.addLayout(row)
        self.output_band=TrafficBand(motion,'terminal_output');self.output_band.accent='base.violet';box.addWidget(self.output_band)
        self.canvas=TerminalCanvas(motion=motion);box.addWidget(self.canvas,1);copy.clicked.connect(self.canvas.copy)
        self.canvas.outputReceived.connect(lambda:self.output_band.arrived('base.violet'))
        self.canvas.setAccessibleName('Вывод системной оболочки')
        from .presentation import EmptyState
        self.empty=EmptyState(self.canvas.viewport(),'terminal','Терминал ещё не запущен','Нажмите «Новый терминал», чтобы открыть системную оболочку в папке проекта.')
        self.session=None;self.cwd=Path.home();self.start_button.clicked.connect(self.start)
        self.stop_button.clicked.connect(lambda:self.session.interrupt() if self.session else None)
        self.timer=QTimer(self);self.timer.setInterval(30);self.timer.timeout.connect(self.poll)
    def start(self):
        self.close_session();self.session=ProcessSession()
        try:self.session.shell(self.cwd)
        except (OSError,RuntimeError) as exc:
            self.close_session();self.info.setText(str(exc));self.info.setToolTip(str(exc))
            self.state.set_state('warning','Ошибка запуска');return
        self.empty.hide();self.canvas.screen.alternate=None;self.canvas.screen.reset()
        self.canvas.selection=None;self.canvas.selection_end=None
        self.canvas.attach(self.session);self.info.setText(str(self.cwd))
        self.info.setToolTip(f'{self.cwd}\n{self.session.backend}')
        self.state.set_state('ready','Активен');self.stop_button.setEnabled(True);self.timer.start();self.canvas.setFocus()
    def poll(self):
        if self.session:
            for event in self.session.drain():
                if event['type']=='output':self.canvas.feed(event['text'])
                elif event['type']=='exit':
                    code=event.get('code');self.canvas.feed(f"\r\n[Процесс завершён: {code}]\r\n")
                    self.canvas.session=None;self.canvas.stop_cursor_pulse();self.stop_button.setEnabled(False);self.timer.stop()
                    self.state.set_state('offline' if code in (None,0) else 'warning',
                                         'Завершён' if code in (None,0) else f'Код выхода {code}')
    def close_session(self):
        self.timer.stop()
        if self.session:self.session.close();self.session=None
        self.canvas.session=None;self.empty.show();self.stop_button.setEnabled(False)
        self.state.set_state('offline','Не запущен')


class PaletteModes(QFrame):
    motion_effect='palette_mode'

    def __init__(self,motion):
        super().__init__()
        self.motion=motion;self.target=None;self._marker=QRectF()

    def getMarker(self):return self._marker
    def setMarker(self,value):self._marker=value;self.update()
    marker=Property(QRectF,getMarker,setMarker)

    def indicate(self,button,animate=False):
        self.target=button
        x=button.x()+8;y=self.height()-3
        target=QRectF(x,y,max(12,button.width()-16),2)
        if animate and self.isVisible() and not self.motion.suspended and not self._marker.isEmpty():
            self.motion.animate(self,b'marker',target,220)
        else:
            self.motion.cancel(self,b'marker');self.setMarker(target)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if self.target is not None:self.indicate(self.target)

    def showEvent(self,event):
        super().showEvent(event)
        if self.target is not None:self.indicate(self.target)

    def hideEvent(self,event):
        self.motion.cancel(self,b'marker')
        super().hideEvent(event)

    def paintEvent(self,event):
        super().paintEvent(event)
        if self._marker.isEmpty():return
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(T('base.cyan')))
        painter.drawRoundedRect(self._marker,1,1);painter.end()


class CommandDelegate(QStyledItemDelegate):
    def __init__(self,parent=None):
        super().__init__(parent);self._progress=1.;self._focus=1.
    def getProgress(self):return self._progress
    def setProgress(self,value):
        self._progress=value
        if self.parent():self.parent().viewport().update()
    progress=Property(float,getProgress,setProgress)
    def getFocusProgress(self):return self._focus
    def setFocusProgress(self,value):
        self._focus=value
        if self.parent():self.parent().viewport().update()
    focusProgress=Property(float,getFocusProgress,setFocusProgress)
    def sizeHint(self,option,index):return QSize(580,52)
    def paint(self,painter,option,index):
        from PySide6.QtGui import QLinearGradient
        painter.save();painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        selected=bool(option.state&QStyle.StateFlag.State_Selected);r=QRectF(option.rect).adjusted(3,2,-3,-2)
        progress=max(0.,min(1.,self._progress*1.34-min(index.row(),7)*.04))
        painter.setOpacity(.64+.36*progress);r.translate(0,5*(1-progress))
        if selected:
            gradient=QLinearGradient(r.topLeft(),r.topRight());gradient.setColorAt(0,QColor(T('detail.24394b')));gradient.setColorAt(1,QColor(T('detail.29263f')))
            painter.setBrush(gradient);painter.setPen(QPen(QColor(T('detail.536b82')),1));painter.drawRoundedRect(r,9,9)
            height=9.+12.*self._focus
            painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor(C['cyan']))
            painter.drawRoundedRect(QRectF(r.x()+2,r.center().y()-height/2,3,height),1.5,1.5)
        data=index.data(Qt.ItemDataRole.UserRole+1) or {};title=data.get('title','');shortcut=data.get('shortcut','');subtitle=data.get('subtitle','')
        badge=QRectF(r.x()+11,r.center().y()-16,32,32)
        painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor(T('detail.243245') if selected else T('detail.1c2534')));painter.drawRoundedRect(badge,8,8)
        icon(data.get('glyph','chevron'),C['cyan'] if selected else C['muted']).paint(painter,int(badge.x()+7),int(badge.y()+7),18,18)
        font=option.font;painter.setFont(font);metrics=QFontMetricsF(font)
        key_width=min(170,int(metrics.horizontalAdvance(shortcut))+18) if shortcut else 0
        text_rect=r.adjusted(56,0,-key_width-18,0)
        painter.setPen(QColor(C['white'] if selected else T('detail.d4dbef')))
        if subtitle:
            title_rect=QRectF(text_rect.x(),r.y()+5,text_rect.width(),23)
            painter.drawText(title_rect,Qt.AlignmentFlag.AlignVCenter,metrics.elidedText(title,Qt.TextElideMode.ElideMiddle,int(text_rect.width())))
            small=QFont(font);small.setPointSizeF(max(8,font.pointSizeF()-1));painter.setFont(small);painter.setPen(QColor(C['muted']))
            painter.drawText(QRectF(text_rect.x(),r.y()+28,text_rect.width(),18),Qt.AlignmentFlag.AlignVCenter,QFontMetricsF(small).elidedText(subtitle,Qt.TextElideMode.ElideMiddle,int(text_rect.width())))
        else:painter.drawText(text_rect,Qt.AlignmentFlag.AlignVCenter,metrics.elidedText(title,Qt.TextElideMode.ElideMiddle,int(text_rect.width())))
        if shortcut:
            key=QRectF(r.right()-key_width-11,r.center().y()-12,key_width,24)
            painter.setPen(QPen(QColor(T('detail.43536d')),1));painter.setBrush(QColor(T('detail.121c2b')));painter.drawRoundedRect(key,5,5)
            painter.setFont(font);painter.setPen(QColor(C['muted']));painter.drawText(key,Qt.AlignmentFlag.AlignCenter,shortcut)
        painter.restore()


class Palette(QDialog):
    """Keyboard-first command centre, with optional commands/files/settings modes."""
    def __init__(self,parent,motion,title,choices,modes=None):
        super().__init__(parent,Qt.WindowType.Dialog|Qt.WindowType.FramelessWindowHint)
        self.motion=motion;self.choices=list(choices);self.modes=modes or {};self.mode=next(iter(self.modes),'')
        self.setWindowTitle(title);self.setAccessibleName(title);self.setModal(True);self.resize(760,560);self.setMinimumWidth(540)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        from .materials import GlassCard
        outer=layout(self,18);surface=GlassCard(motion=motion,raised=True);surface.setObjectName('command_surface');outer.addWidget(surface)
        theme_styles(surface, lambda: 'QFrame#command_surface{background:transparent;}')
        box=layout(surface,18);box.setSpacing(12)
        heading=QHBoxLayout();caption=QLabel(title.title() if title.isupper() else title);theme_styles(caption,lambda:f"font-size:18px;font-weight:650;color:{T('base.white')};");heading.addWidget(caption,1)
        escape=QLabel('Esc');theme_styles(escape, lambda: TSS('color:#ACB2CD;border:1px solid #3B4961;border-radius:5px;padding:3px 7px;'));heading.addWidget(escape);box.addLayout(heading)
        self.search=QLineEdit();self.search.setObjectName('command_search');self.search.setMinimumHeight(48)
        self.search.setAccessibleName('Поиск в палитре')
        theme_styles(self.search, lambda: TSS('QLineEdit{background:#111A29;border:1px solid #4D6A83;border-radius:10px;padding:11px 10px;font-size:15px;} QLineEdit:focus{border-color:#79DFFF;}'))
        self.search.addAction(icon('search',C['cyan']),QLineEdit.ActionPosition.LeadingPosition);self.search.setClearButtonEnabled(True);box.addWidget(self.search)
        self.mode_buttons={}
        self.mode_strip=None
        if self.modes:
            self.mode_strip=PaletteModes(motion)
            row=QHBoxLayout(self.mode_strip);row.setContentsMargins(0,0,0,6);row.setSpacing(6)
            for label in self.modes:
                button=Button(label,glyph={'Команды':'terminal','Файлы':'folder','Настройки':'settings'}.get(label,'search'),small=True,motion=motion)
                button.setCheckable(True);button.flat=True;button.clicked.connect(lambda checked=False,name=label:self.set_mode(name));row.addWidget(button);self.mode_buttons[label]=button
            row.addStretch();box.addWidget(self.mode_strip)
        self.items=QListWidget();self.items.setMinimumHeight(276);self.items.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.delegate=CommandDelegate(self.items);self.items.setItemDelegate(self.delegate);box.addWidget(self.items,1)
        self.items.setAccessibleName('Результаты палитры')
        theme_styles(self.items, lambda: 'QListWidget{background:transparent;border:0;}')
        footer=QHBoxLayout();hint=QLabel('↑ ↓  Выбрать     Enter  Открыть');hint.setObjectName('subtitle');footer.addWidget(hint,1)
        self.count_label=QLabel();self.count_label.setObjectName('subtitle');footer.addWidget(self.count_label);box.addLayout(footer)
        self.search.textChanged.connect(self.filter);self.search.returnPressed.connect(self.activate);self.items.itemActivated.connect(lambda *_:self.activate())
        self.items.currentRowChanged.connect(self.animate_selection)
        self.search.installEventFilter(self);self._dimmer=None;self._accepted_action=False
        if self.modes:self.set_mode(self.mode)
        else:self.search.setPlaceholderText('Поиск…' if 'файл' in title.lower() else 'Введите название команды…');self.filter('')
    def paintEvent(self,event):
        if not self.motion.enabled('soft_shadows'):return
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        for spread in range(13,0,-2):
            painter.setBrush(theme_rgba('detail.000000', 10))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(18-spread,22-spread,-18+spread,-14+spread),18+spread,18+spread)
        painter.end()
    def set_mode(self,name):
        if name not in self.modes:return
        changed=name!=self.mode
        self.mode=name;choices=self.modes[name];self.choices=list(choices() if callable(choices) else choices)
        for label,button in self.mode_buttons.items():button.setChecked(label==name)
        self.mode_strip.indicate(self.mode_buttons[name],animate=changed)
        self.search.setPlaceholderText({'Файлы':'Введите имя файла…','Настройки':'Найти настройку…'}.get(name,'Что нужно сделать?'))
        self.filter(self.search.text())
        if changed and self.isVisible():self.reveal_results()
        self.search.setFocus()
    def reveal_results(self):
        self.delegate.setProgress(0.)
        self.motion.animate(self.delegate,b'progress',1.,210)
    def animate_selection(self,row):
        item=self.items.item(row)
        if not self.isVisible() or self.motion.suspended or item is None or not item.flags()&Qt.ItemFlag.ItemIsSelectable:return
        self.delegate.setFocusProgress(0.)
        self.motion.animate(self.delegate,b'focusProgress',1.,180)
    def eventFilter(self,obj,event):
        from PySide6.QtCore import QEvent
        if obj is self.search and event.type()==QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Up,Qt.Key.Key_Down):
                self.items.setCurrentRow(max(0,min(self.items.count()-1,self.items.currentRow()+(-1 if event.key()==Qt.Key.Key_Up else 1))))
                self.items.scrollToItem(self.items.currentItem());return True
            if event.key()==Qt.Key.Key_Tab and event.modifiers()&Qt.KeyboardModifier.ControlModifier and self.modes:
                names=list(self.modes);self.set_mode(names[(names.index(self.mode)+1)%len(names)]);return True
        return super().eventFilter(obj,event)
    @staticmethod
    def entry_style(title,mode):
        if mode=='Файлы':return 'file','Файл проекта'
        if mode=='Шаблоны':return 'code','Шаблон Python'
        if mode=='Настройки':return 'settings','Настройки приложения'
        lower=title.lower()
        for words,glyph,subtitle in [(('сохран','файл','вкладк'),'file','Файл'),(('отлад','шаг','точк'),'bug','Отладка'),(('запуст','выполн','консол'),'play','Python'),(('расклад','панел','вид'),'layout','Рабочее пространство'),(('настрой',),'settings','Настройки')]:
            if any(word in lower for word in words):return glyph,subtitle
        return 'chevron',''
    def filter(self,text):
        with QSignalBlocker(self.items):
            self.fill_results(text)
        self.motion.cancel(self.delegate,b'progress');self.delegate.setProgress(1.)
        self.motion.cancel(self.delegate,b'focusProgress');self.delegate.setFocusProgress(1.)
    def fill_results(self,text):
        self.items.clear();words=text.casefold().split();matches=[]
        for title,hint,callback in self.choices:
            hay=(title+' '+hint).casefold()
            if all(word in hay for word in words):matches.append((not title.casefold().startswith(text.casefold()),len(title),title,hint,callback))
        for _,__,title,hint,callback in sorted(matches,key=lambda x:x[:2])[:100]:
            item=QListWidgetItem(title);item.setData(Qt.ItemDataRole.UserRole,callback)
            part=hint.strip().split(' ')[0] if hint.strip() else '';shortcut=part if '+' in part or re.fullmatch(r'F[0-9]+',part) else ''
            glyph,subtitle=self.entry_style(title,self.mode)
            item.setData(Qt.ItemDataRole.UserRole+1,{'title':title,'shortcut':shortcut,'glyph':glyph,'subtitle':subtitle});item.setToolTip(title);self.items.addItem(item)
        self.count_label.setText(f'Найдено: {len(matches)}')
        if not self.items.count():
            item=QListWidgetItem('Ничего не найдено');item.setFlags(Qt.ItemFlag.NoItemFlags)
            item.setData(Qt.ItemDataRole.UserRole+1,{'title':'Ничего не найдено','subtitle':'Измените поисковый запрос.','glyph':'search'});self.items.addItem(item)
        self.items.setCurrentRow(0)
    def activate(self):
        if self._accepted_action:return
        item=self.items.currentItem()
        if item:
            callback=item.data(Qt.ItemDataRole.UserRole)
            if callable(callback):self._accepted_action=True;self.accept();QTimer.singleShot(0,callback)
    def showEvent(self,event):
        super().showEvent(event);parent=self.parentWidget()
        available=parent.screen().availableGeometry();self.resize(min(self.width(),max(540,parent.width()-50)),min(self.height(),available.height()-60))
        origin=parent.mapToGlobal(QPoint(parent.width()//2,90));x=max(available.left()+10,min(origin.x()-self.width()//2,available.right()-self.width()-10));y=max(available.top()+10,min(origin.y(),available.bottom()-self.height()-10))
        target=QRect(QPoint(x,y),self.size());self.setGeometry(target)
        if not self._dimmer:
            from .effects import Backdrop
            self._dimmer=Backdrop(parent,self.motion)
        self.search.setFocus()
        self.reveal_results()
    def _cleanup(self):
        self.motion.cancel(self,b'geometry');self.motion.cancel(self.delegate,b'progress')
        self.motion.cancel(self.delegate,b'focusProgress')
        if self._dimmer:self._dimmer.hide();self._dimmer.deleteLater();self._dimmer=None
    def done(self,result):self._cleanup();super().done(result)
    def hideEvent(self,event):self._cleanup();super().hideEvent(event)
