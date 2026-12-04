"""First-run choices. Never run during installer smoke tests or silently on upgrade."""
from __future__ import annotations
import copy
from PySide6.QtCore import Qt,QSize
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QListWidget,QRadioButton,QButtonGroup,QSlider,QPushButton,QWidget)
from .design import Brand,Button,Motion,MotionSlider,app_icon
from .personalization import ThemePreview
from ..visual_settings import theme_names,color_profile,animation_preset

class OnboardingDialog(QDialog):
    def __init__(self,settings,parent=None):
        super().__init__(parent);self.settings=settings;self.details=False;self.motion=Motion();self.motion.configure(settings.data)
        self.setWindowTitle('Добро пожаловать · ExpertIDLE');self.setWindowIcon(app_icon());self.resize(820,640);self.setMinimumSize(700,560)
        root=QVBoxLayout(self);root.setContentsMargins(24,22,24,22);root.setSpacing(14)
        header=QHBoxLayout();brand=Brand();brand.setFixedSize(52,52);header.addWidget(brand);title=QLabel('ExpertIDLE\nТвой код. Твоё оформление.');title.setStyleSheet('font-size:21px;font-weight:600;');header.addWidget(title,1);root.addLayout(header)
        note=QLabel('Выбери тему и анимации. Всё можно изменить позже в настройках.');note.setWordWrap(True);root.addWidget(note)
        row=QHBoxLayout();root.addLayout(row,1);self.themes=QListWidget();self.themes.addItems(theme_names(settings.data.get('custom_themes')));row.addWidget(self.themes,1)
        for i in range(self.themes.count()):self.themes.item(i).setSizeHint(QSize(180,36))
        right=QVBoxLayout();row.addLayout(right,2);self.preview=ThemePreview();right.addWidget(self.preview,1)
        self.group=QButtonGroup(self);self.animation_buttons={};motionrow=QHBoxLayout();right.addLayout(motionrow)
        for i,(key,label) in enumerate([('Minimum','Минимум'),('Balanced','Сбалансировано'),('Ultra','Ультра')]):
            button=QRadioButton(label);self.group.addButton(button,i);self.animation_buttons[key]=button;motionrow.addWidget(button)
        self.animation_buttons['Ultra'].setChecked(True)
        self.intensity=MotionSlider(self.motion);self.intensity.setRange(0,100);self.intensity.setValue(65);self.intensity.setDisplay(65.);self.intensity.setAccessibleName('Интенсивность анимаций');right.addWidget(self.intensity)
        self.intensity_text=QLabel('Интенсивность: 65%');right.addWidget(self.intensity_text);self.intensity.valueChanged.connect(lambda n:self.intensity_text.setText(f'Интенсивность: {n}%'))
        demo=Button('Попробовать анимацию',glyph='play',tone='cyan',motion=self.motion);demo.clicked.connect(lambda:demo.finish(True));right.addWidget(demo)
        self.group.idClicked.connect(self.preview_motion);self.intensity.valueChanged.connect(self.preview_motion)
        self.themes.currentTextChanged.connect(lambda name:self.preview.set_tokens(color_profile(name,settings.data.get('custom_themes'))));self.themes.setCurrentRow(theme_names(settings.data.get('custom_themes')).index('Expert Night'))
        self.error=QLabel();self.error.setWordWrap(True);root.addWidget(self.error)
        actions=QHBoxLayout();root.addLayout(actions)
        skip=QPushButton('Оставить по умолчанию');skip.clicked.connect(self.skip);actions.addWidget(skip);actions.addStretch()
        advanced=QPushButton('Настроить подробнее');advanced.clicked.connect(lambda:self.commit(True));actions.addWidget(advanced)
        start=Button('Начать работу',glyph='check',tone='cyan',motion=self.motion);start.primary=True;start.clicked.connect(lambda:self.commit(False));actions.addWidget(start)
    def selected_animation(self):return next(key for key,button in self.animation_buttons.items() if button.isChecked())
    def preview_motion(self,*_):
        self.motion.effect_profiles=animation_preset(self.selected_animation());self.motion.intensity=self.intensity.value()/100.
    def choices(self):
        name=self.selected_animation();return {'theme':self.themes.currentItem().text(),'animation_preset':name,'animation_effects':animation_preset(name),'motion_intensity':self.intensity.value(),'first_run_complete':True,'visual_schema':1}
    def commit(self,details=False):
        old=copy.deepcopy(self.settings.data)
        try:self.settings.data.update(self.choices());self.settings.save()
        except OSError as e:self.settings.data.clear();self.settings.data.update(old);self.error.setText('Не удалось сохранить настройки: '+str(e));return
        self.details=details;self.accept()
    def skip(self):
        self.themes.setCurrentRow(theme_names(self.settings.data.get('custom_themes')).index('Expert Night'));self.animation_buttons['Ultra'].setChecked(True);self.intensity.setValue(65);self.intensity.setDisplay(65.);self.commit(False)
    def done(self,result):self.motion.set_reduced(True);super().done(result)
