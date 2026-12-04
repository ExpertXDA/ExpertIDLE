"""Variable inspector and command palette widgets."""
from __future__ import annotations

import re

from PySide6.QtCore import Property, QPoint, QRect, QRectF, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QStyle, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from .design import Button, C, icon
from .theme_runtime import T, TSS, theme_rgba, theme_styles


def layout(widget,margin=8,vertical=True):
    box = QVBoxLayout(widget) if vertical else QHBoxLayout(widget)
    box.setContentsMargins(margin, margin, margin, margin)
    box.setSpacing(7)
    return box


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
