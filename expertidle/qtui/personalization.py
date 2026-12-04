"""Local theme editor and isolated previews. No screen sampling or external code."""
from __future__ import annotations
import copy,json
from pathlib import Path
from PySide6.QtCore import Qt,QRectF,Signal,QSignalBlocker,QSize
from PySide6.QtGui import QColor,QPainter,QPen,QLinearGradient,QFont
from PySide6.QtWidgets import (QDialog,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QListWidget,QListWidgetItem,QPushButton,QComboBox,QFormLayout,QSpinBox,QSlider,QDialogButtonBox,QFileDialog,QMessageBox,QSplitter,QScrollArea,QFrame)
from ..visual_settings import TOKENS,color_profile,validate_color,validate_tokens,theme_json,parse_theme,contrast
from .theme_runtime import T,theme_styles
from .design import Button,app_icon

class ThemePreview(QWidget):
    """A real isolated settings widget, not a screenshot of the editor."""
    def __init__(self,tokens=None,parent=None):
        super().__init__(parent);self.tokens=tokens or color_profile();self.setMinimumSize(240,190)
        self.setAccessibleName('Предпросмотр выбранной темы')
    def set_tokens(self,tokens):self.tokens=dict(tokens);self.update()
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);c=self.tokens
        p.fillRect(self.rect(),QColor(c['base.bg']))
        p.setPen(QPen(QColor(c['base.line']),1));p.setBrush(QColor(c['base.panel']));p.drawRoundedRect(QRectF(self.rect()).adjusted(8,8,-8,-8),12,12)
        p.setFont(QFont(self.font().family(),11));p.setPen(QColor(c['base.white']));p.drawText(20,32,'main.py')
        p.setPen(QPen(QColor(c['base.cyan']),2));p.drawLine(20,42,min(140,self.width()-20),42)
        lines=[('def welcome(name):','syntax.keyword'),('    return "Hello, " + name','syntax.string'),('','editor.text'),('# Python · локальный пример','syntax.comment'),('print(welcome("Expert"))','syntax.builtin')]
        font=QFont('monospace',10);font.setStyleHint(QFont.StyleHint.Monospace);p.setFont(font)
        for i,(text,token) in enumerate(lines):p.setPen(QColor(c[token]));p.drawText(20,68+i*21,text)
        p.setPen(QColor(c['shell.prompt']));p.drawText(20,self.height()-26,'>>> 2 + 2    4');p.end()

class SVPicker(QWidget):
    picked=Signal(QColor)
    def __init__(self,parent=None):super().__init__(parent);self.hue=200;self.saturation=1.;self.value=1.;self.setMinimumSize(180,100);self.setAccessibleName('Насыщенность и яркость цвета')
    def set_color(self,c):self.hue=max(0,c.hsvHue());self.saturation=c.hsvSaturationF();self.value=c.valueF();self.update()
    def paintEvent(self,event):
        p=QPainter(self);g=QLinearGradient(0,0,self.width(),0);g.setColorAt(0,QColor('white'));g.setColorAt(1,QColor.fromHsv(self.hue,255,255));p.fillRect(self.rect(),g)
        v=QLinearGradient(0,0,0,self.height());v.setColorAt(0,QColor(0,0,0,0));v.setColorAt(1,QColor('black'));p.fillRect(self.rect(),v)
        p.setPen(QPen(QColor('white'),2));p.setBrush(Qt.BrushStyle.NoBrush);p.drawEllipse(QRectF(self.saturation*(self.width()-1)-4,(1-self.value)*(self.height()-1)-4,8,8));p.end()
    def choose(self,event):
        self.saturation=max(0.,min(1.,event.position().x()/max(1,self.width()-1)));self.value=1-max(0.,min(1.,event.position().y()/max(1,self.height()-1)))
        self.picked.emit(QColor.fromHsv(self.hue,round(self.saturation*255),round(self.value*255)));self.update()
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:self.choose(event)
    def mouseMoveEvent(self,event):
        if event.buttons()&Qt.MouseButton.LeftButton:self.choose(event)

class ThemeEditor(QDialog):
    def __init__(self,parent,name,tokens):
        super().__init__(parent);self.setWindowTitle('Редактор цветов · ExpertIDLE');self.setWindowIcon(app_icon());self.resize(1000,820);self.setMinimumSize(760,600)
        self.tokens=validate_tokens(copy.deepcopy(tokens));self.base=copy.deepcopy(tokens);self._changing=False;self.undo_stack=[];self.redo_stack=[];self.result_theme=None
        root=QVBoxLayout(self);root.setContentsMargins(22,18,22,18);root.setSpacing(12)
        title=QLabel('Своя тема');theme_styles(title,lambda:'font-size:22px;font-weight:600;');root.addWidget(title)
        self.name=QLineEdit(name);self.name.setMaxLength(80);self.name.setAccessibleName('Название пользовательской темы');root.addWidget(self.name)
        self.search=QLineEdit();self.search.setPlaceholderText('Найти цвет, элемент или группу…');root.addWidget(self.search)
        body=QSplitter();root.addWidget(body,1);self.items=QListWidget();self.items.setMinimumWidth(240);body.addWidget(self.items)
        for key,meta in TOKENS.items():
            item=QListWidgetItem(meta['group']+' · '+meta['label']);item.setData(Qt.ItemDataRole.UserRole,key);item.setSizeHint(QSize(180,34));self.items.addItem(item)
        controls=QWidget();box=QVBoxLayout(controls);scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setMinimumWidth(380);scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);self.color_scroll=scroll;scroll.setFrameShape(QFrame.Shape.NoFrame);scroll.setWidget(controls);scroll.viewport().setAutoFillBackground(False);controls.setAutoFillBackground(False);body.addWidget(scroll);body.setChildrenCollapsible(False);body.setStretchFactor(0,1);body.setStretchFactor(1,1);body.setSizes([480,440])
        self.token_label=QLabel();self.token_label.setWordWrap(True);box.addWidget(self.token_label)
        self.hex=QLineEdit();self.hex.setAccessibleName('Цвет HEX');box.addWidget(self.hex)
        self.picker=SVPicker();box.addWidget(self.picker)
        self.hue=QSlider(Qt.Orientation.Horizontal);self.hue.setRange(0,359);self.hue.setAccessibleName('Оттенок HSV');box.addWidget(self.hue)
        form=QHBoxLayout();self.channels=[]
        for title in ('R','G','B','A'):
            spin=QSpinBox();spin.setRange(0,255);spin.setMinimumHeight(36);spin.setMinimumWidth(66);spin.setAccessibleName(title);column=QVBoxLayout();column.addWidget(QLabel(title));column.addWidget(spin);form.addLayout(column);self.channels.append(spin);spin.valueChanged.connect(self.rgb_changed)
        box.addLayout(form);self.preview=ThemePreview(tokens);box.addWidget(self.preview,1)
        self.warning=QLabel();self.warning.setWordWrap(True);root.addWidget(self.warning)
        row=QHBoxLayout()
        for label,callback in [('Отменить правку',self.undo),('Вернуть',self.redo),('Сбросить цвет',self.reset),('Импорт…',self.load),('Экспорт…',self.export)]:
            button=QPushButton(label);button.clicked.connect(callback);row.addWidget(button)
        root.addLayout(row);buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel);buttons.button(QDialogButtonBox.StandardButton.Save).setText('Сохранить тему');buttons.accepted.connect(self.commit);buttons.rejected.connect(self.reject);root.addWidget(buttons)
        self.search.textChanged.connect(self.filter);self.items.currentItemChanged.connect(self.select);self.hex.editingFinished.connect(self.hex_changed);self.picker.picked.connect(lambda c:self.set_color(c.name(QColor.NameFormat.HexArgb) if self.alpha() else c.name()));self.hue.valueChanged.connect(self.hue_changed);self.items.setCurrentRow(0)
    def key(self):return self.items.currentItem().data(Qt.ItemDataRole.UserRole) if self.items.currentItem() else None
    def alpha(self):return bool(self.key() and TOKENS[self.key()]['alpha'])
    def filter(self,text):
        for i in range(self.items.count()):
            item=self.items.item(i);item.setHidden(text.casefold() not in (item.text()+' '+item.data(Qt.ItemDataRole.UserRole)).casefold())
    def select(self,*_):
        if not self.key():return
        self._changing=True
        c=QColor(self.tokens[self.key()]);self.hex.setText(self.tokens[self.key()]);self.token_label.setText(TOKENS[self.key()]['label']+'\n'+self.key());self.picker.set_color(c);self.hue.setValue(max(0,c.hsvHue()))
        for spin,value in zip(self.channels,c.getRgb()):spin.setValue(value)
        self.channels[3].setEnabled(self.alpha());self._changing=False;self.refresh_preview()
    def set_color(self,value):
        if self._changing or not self.key():return
        try:value=validate_color(value,self.alpha())
        except ValueError as e:self.warning.setText(str(e));return
        old=self.tokens[self.key()]
        if value!=old:self.undo_stack.append((self.key(),old,value));self.redo_stack.clear();self.tokens[self.key()]=value
        self.select()
    def hex_changed(self):self.set_color(self.hex.text().strip())
    def rgb_changed(self,*_):
        if self._changing:return
        c=QColor(*[spin.value() for spin in self.channels]);self.set_color(c.name(QColor.NameFormat.HexArgb) if self.alpha() else c.name())
    def hue_changed(self,value):
        if self._changing:return
        c=QColor.fromHsv(value,round(self.picker.saturation*255),round(self.picker.value*255),self.channels[3].value());self.set_color(c.name(QColor.NameFormat.HexArgb) if self.alpha() else c.name())
    def reset(self):
        if self.key():self.set_color(self.base[self.key()])
    def undo(self):
        if self.undo_stack:
            key,old,new=self.undo_stack.pop();self.redo_stack.append((key,old,new));self.tokens[key]=old;self.select()
    def redo(self):
        if self.redo_stack:
            key,old,new=self.redo_stack.pop();self.undo_stack.append((key,old,new));self.tokens[key]=new;self.select()
    def refresh_preview(self):
        self.preview.set_tokens(self.tokens);ratio=contrast(self.tokens['editor.text'],self.tokens['editor.background']);self.warning.setText(f'Контраст текста редактора: {ratio:.2f}:1'+(' · ниже целевого 4.5:1. Выбор сохранится, но читать будет сложнее.' if ratio<4.5 else ''))
    def load(self):
        path,_=QFileDialog.getOpenFileName(self,'Импорт темы','','Темы JSON (*.json)')
        if not path:return
        try:
            if Path(path).stat().st_size>128*1024:raise ValueError('Файл темы слишком большой.')
            name,tokens=parse_theme(Path(path).read_bytes());self.name.setText(name);self.tokens=tokens;self.undo_stack.clear();self.redo_stack.clear();self.select()
        except (OSError,ValueError) as e:self.warning.setText(str(e))
    def export(self):
        path,_=QFileDialog.getSaveFileName(self,'Экспорт темы','ExpertIDLE-theme.json','Темы JSON (*.json)')
        if not path:return
        try:
            from ..storage import atomic_write
            atomic_write(Path(path),theme_json(self.name.text(),self.tokens).encode('utf-8'))
        except (OSError,ValueError) as e:self.warning.setText(str(e))
    def commit(self):
        try:theme_json(self.name.text(),self.tokens)
        except ValueError as e:self.warning.setText(str(e));return
        self.result_theme=(self.name.text().strip(),copy.deepcopy(self.tokens));self.accept()
