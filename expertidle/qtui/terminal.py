"""Terminal pane, shell lifecycle, and visible-cell rendering."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Property, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QApplication, QAbstractScrollArea, QHBoxLayout, QMessageBox, QVBoxLayout, QWidget

from ..processes import ProcessSession
from ..terminal_screen import Screen
from .design import Button, C, ElidedLabel, blend, code_font
from .effects import SessionStatus, TrafficBand
from .theme_runtime import T, theme_rgba


class TerminalCanvas(QAbstractScrollArea):
    outputReceived = Signal()
    KEY_SEQUENCES = {
        Qt.Key.Key_Return: '\r',
        Qt.Key.Key_Enter: '\r',
        Qt.Key.Key_Backspace: '\x7f',
        Qt.Key.Key_Tab: '\t',
        Qt.Key.Key_Escape: '\x1b',
        Qt.Key.Key_Up: '\x1b[A',
        Qt.Key.Key_Down: '\x1b[B',
        Qt.Key.Key_Right: '\x1b[C',
        Qt.Key.Key_Left: '\x1b[D',
        Qt.Key.Key_Home: '\x1b[H',
        Qt.Key.Key_End: '\x1b[F',
        Qt.Key.Key_Delete: '\x1b[3~',
        Qt.Key.Key_PageUp: '\x1b[5~',
        Qt.Key.Key_PageDown: '\x1b[6~',
    }

    def __init__(self, parent=None, motion=None):
        super().__init__(parent)
        self.screen = Screen()
        self.session = None
        self.selection = None
        self.selection_end = None
        self.motion = motion
        self._cursor_pulse = 0.
        self._cursor_dirty = QRect()
        from .living import OutputFlow

        self.flow = OutputFlow(self, motion)
        self.setFont(code_font(size=12))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.viewport().setMouseTracking(True)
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
    def keyPressEvent(self, event):
        modifiers = event.modifiers()
        ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        key = event.key()
        if ctrl and shift and key == Qt.Key.Key_C:
            self.copy()
            return
        if shift and (key == Qt.Key.Key_Insert or (ctrl and key == Qt.Key.Key_V)):
            self.paste()
            return
        if ctrl and key == Qt.Key.Key_C:
            if self.session:
                self.session.interrupt()
            return
        if ctrl and Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
            self.send(chr(int(key) - int(Qt.Key.Key_A) + 1))
        elif key in self.KEY_SEQUENCES:
            if self.session and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.pulse_cursor()
            self.send(self.KEY_SEQUENCES[key])
        elif event.text():
            self.send(event.text())
        event.accept()
    def cell_at(self,point):
        cw,ch=self.cell_size();return (max(0,int((point.y()-5)/ch))+self.verticalScrollBar().value(),max(0,min(self.screen.cols-1,int((point.x()-8)/cw))))
    def mousePressEvent(self,event):
        self.setFocus();self.selection=self.cell_at(event.position());self.selection_end=self.selection;self.viewport().update()
    def mouseMoveEvent(self,event):
        if event.buttons()&Qt.MouseButton.LeftButton:self.selection_end=self.cell_at(event.position());self.viewport().update()


class Terminal(QWidget):
    def __init__(self,motion,parent=None):
        super().__init__(parent);self.motion=motion
        box=QVBoxLayout(self);box.setContentsMargins(10,10,10,10);box.setSpacing(7)
        row=QHBoxLayout()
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
