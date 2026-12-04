"""Categorised, keyboard-accessible preferences. Nothing is written before Apply."""
from __future__ import annotations
import copy
from .theme_runtime import T, TSS, theme_styles, theme_rgba
from PySide6.QtCore import Qt, Property, QRectF, QSize, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QLinearGradient, QFont, QFontMetrics
from PySide6.QtWidgets import (QDialog, QWidget, QFrame, QLabel, QVBoxLayout, QHBoxLayout,
    QFormLayout, QListWidget, QListWidgetItem, QStackedWidget, QFontComboBox, QSpinBox,
    QComboBox, QScrollArea, QDialogButtonBox, QSizePolicy, QGraphicsOpacityEffect)
from .materials import GlassCard, paint_scene, paint_material
from .design import C, Motion, Button, Switch, MotionSlider, Brand, VectorMark, FocusBorder, icon, code_font
from .presets import theme_names, animation_names, theme_description, animation_description, animation_preset


class MotionCombo(QComboBox):
    """Preserve native combo input; arrow and owned popup use coherent transitions."""
    def __init__(self,motion,parent=None):
        super().__init__(parent);self.motion=motion;self._angle=0.
        theme_styles(self, lambda: 'QComboBox::down-arrow {image:none;}')
        from .surface_motion import prepare_combo
        prepare_combo(self)
    def getAngle(self):return self._angle
    def setAngle(self,value):self._angle=value;self.update()
    angle=Property(float,getAngle,setAngle)
    def showPopup(self):
        super().showPopup();self.motion.animate(self,b'angle',180.,150)
    def hidePopup(self):
        super().hidePopup();self.motion.animate(self,b'angle',0.,150)
    def paintEvent(self,event):
        super().paintEvent(event)
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(self.width()-17,self.height()/2);painter.rotate(self._angle)
        painter.setPen(QPen(QColor(C['cyan'] if self.hasFocus() else C['muted']),1.6))
        from PySide6.QtCore import QPointF
        painter.drawLine(QPointF(-4,-2),QPointF(0,2));painter.drawLine(QPointF(0,2),QPointF(4,-2));painter.end()


class PaletteStrip(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent);self.setMinimumHeight(64);self.setAccessibleName('Фирменная палитра: голубой, розовый, чёрный, белый, лиловый')
    def paintEvent(self,event):
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        keys=('cyan','pink','bg','white','violet');width=(self.width()-12*4)/5
        for n,key in enumerate(keys):
            rect=QRectF(n*(width+12),1,width,30)
            painter.setPen(QPen(QColor(C['line']),1));painter.setBrush(QColor(C[key]));painter.drawRoundedRect(rect,7,7)
            painter.setPen(QColor(C['muted']));font=self.font();font.setPointSize(9);painter.setFont(font)
            painter.drawText(QRectF(rect.x(),36,width,23),Qt.AlignmentFlag.AlignCenter,C[key].upper())
        painter.end()


class MotionPreview(QFrame):
    def __init__(self,motion,parent=None):
        super().__init__(parent);self.motion=motion;self.setMinimumHeight(130)
        theme_styles(self, lambda: TSS('MotionPreview{background:#131B2B;border:1px solid #34435B;border-radius:12px;}'))
        box=QVBoxLayout(self);box.setContentsMargins(16,12,16,12)
        heading=QLabel('Предпросмотр');theme_styles(heading, lambda: TSS('color:#ACB2CD;font-size:11px;'));box.addWidget(heading)
        row=QHBoxLayout();self.run=Button('Запустить',glyph='play',tone='cyan',motion=motion);self.run.primary=True
        self.run.clicked.connect(self.preview);row.addWidget(self.run)
        self.state=QLabel('Без запуска Python');self.state.setObjectName('subtitle');row.addWidget(self.state,1);box.addLayout(row)
        note=QLabel('Наведи на кнопку или нажми её, чтобы проверить переход.');note.setWordWrap(True);note.setObjectName('subtitle');box.addWidget(note)
        self.border=FocusBorder(self,motion);self.finish_timer=QTimer(self);self.finish_timer.setSingleShot(True)
        self.finish_timer.timeout.connect(self.finish)
    def preview(self):
        self.border.activate(True);self.run.set_busy(True);self.state.setText('Предпросмотр анимации…');self.finish_timer.start(850)
    def finish(self):
        self.run.finish(True);self.state.setText('Готово');self.border.activate(False)
    def hideEvent(self,event):
        self.finish_timer.stop();self.run.set_busy(False);super().hideEvent(event)



class MaterialPreview(QWidget):
    def __init__(self,motion,parent=None):
        super().__init__(parent);self.motion=motion;self.setMinimumHeight(130)
        self.setAccessibleName('Предпросмотр прозрачности панелей')
    def paintEvent(self,event):
        painter=QPainter(self);paint_scene(painter,self.rect(),self.motion)
        if self.motion.glass_enabled:
            from .native_backdrop import tint_alpha
            from .materials import color
            sample=QLinearGradient(0,0,self.width(),self.height())
            sample.setColorAt(0,QColor(C['cyan']));sample.setColorAt(1,QColor(C['pink']))
            painter.fillRect(self.rect(),sample)
            painter.fillRect(self.rect(),color(C['bg'],tint_alpha(self.motion,'transparent')))
        card=QRectF(self.rect()).adjusted(20,14,-20,-14)
        paint_material(painter,card,self.motion,raised=True)
        painter.setPen(QColor(C['white']));font=QFont(self.font());font.setPointSizeF(12);font.setBold(True);painter.setFont(font)
        painter.drawText(card.adjusted(18,13,-18,-13),Qt.AlignmentFlag.AlignTop,'Чёткий текст. Мягкий фон.')
        font.setBold(False);font.setPointSizeF(10);painter.setFont(font);painter.setPen(QColor(C['muted']))
        painter.drawText(card.adjusted(18,46,-18,-10),Qt.AlignmentFlag.AlignTop|Qt.TextFlag.TextWordWrap,'Прозрачность меняется только у поверхности. Код и подписи остаются непрозрачными.')
        painter.end()

class PreferencesDialog(QDialog):
    """Settings have their own motion controller: Cancel cannot change the app."""
    def __init__(self,parent,data,initial='appearance'):
        super().__init__(parent);self.original=copy.deepcopy(data);self.motion=Motion();self.motion.configure(data);self.custom_themes=copy.deepcopy(data.get('custom_themes',{}))
        from ..visual_settings import effects_for
        self.effect_values=effects_for(data);self._loading_effect=False
        self.setWindowTitle('Настройки · ExpertIDLE');self.resize(920,700);self.setMinimumSize(770,590)
        self.setObjectName('preferences_dialog');self.checks={};self.controls={}
        root=QVBoxLayout(self);root.setContentsMargins(22,18,22,18);root.setSpacing(18)
        head=QHBoxLayout();head.addWidget(Brand());titles=QVBoxLayout();title=QLabel('Настройки');theme_styles(title, lambda: 'font-size:22px;font-weight:600;');titles.addWidget(title)
        sub=QLabel('Тема, редактор, анимации и визуальные пресеты');sub.setObjectName('subtitle');titles.addWidget(sub);head.addLayout(titles,1);root.addLayout(head)
        body=QHBoxLayout();body.setSpacing(20);root.addLayout(body,1)
        self.navigation=QListWidget();self.navigation.setFixedWidth(180);theme_styles(self.navigation, lambda: TSS('QListWidget{background:#111621;border:1px solid #2B3548;border-radius:11px;padding:7px;} QListWidget::item{height:40px;padding:4px 8px;}'))
        body.addWidget(self.navigation);self.pages=QStackedWidget();body.addWidget(self.pages,1)
        self.page_keys=['appearance','editor','motion']
        for text,glyph in [('Внешний вид','layers'),('Редактор','code'),('Анимации','play')]:
            item=QListWidgetItem(icon(glyph,C['cyan']),text);self.navigation.addItem(item)
        self.make_appearance();self.make_editor();self.make_motion()
        self.navigation.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.navigation.setCurrentRow(self.page_keys.index(initial) if initial in self.page_keys else 0)
        from .surface_motion import reveal_content
        self.navigation.currentRowChanged.connect(lambda *_:reveal_content(self.pages.currentWidget(),self.motion,'settings_page'))
        self.buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Применить')
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена')
        self.buttons.accepted.connect(self.accept);self.buttons.rejected.connect(self.reject);root.addWidget(self.buttons)
    def page(self,title,subtitle):
        page=QWidget();box=QVBoxLayout(page);box.setContentsMargins(1,2,10,2);box.setSpacing(13)
        heading=QLabel(title);theme_styles(heading, lambda: 'font-size:18px;font-weight:600;');box.addWidget(heading)
        hint=QLabel(subtitle);hint.setObjectName('subtitle');hint.setWordWrap(True);box.addWidget(hint)
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.Shape.NoFrame);scroll.setWidget(page)
        scroll.viewport().setAutoFillBackground(False);page.setAutoFillBackground(False)
        self.pages.addWidget(scroll);return box
    def toggle(self,box,key,title,description=''):
        card=QFrame();card.setObjectName('setting_card');row=QVBoxLayout(card);row.setContentsMargins(13,8,13,9);row.setSpacing(2)
        check=Switch(title,self.motion);check.setChecked(bool(self.original.get(key,True)));self.checks[key]=check;row.addWidget(check)
        if description:
            hint=QLabel(description);hint.setObjectName('subtitle');hint.setWordWrap(True);hint.setContentsMargins(48,0,0,0);row.addWidget(hint)
        box.addWidget(card);return check
    def make_appearance(self):
        box=self.page('Внешний вид','Фирменные темы, стекло, цвета и визуальный характер интерфейса.')
        preset_form=QFormLayout();box.addLayout(preset_form)
        self.theme_combo=MotionCombo(self.motion)
        for name in theme_names()+sorted(self.custom_themes):self.theme_combo.addItem(name,name)
        self.theme_combo.setCurrentIndex(max(0,self.theme_combo.findData(self.original.get('theme','Expert Night'))))
        preset_form.addRow('Тема',self.theme_combo)
        self.theme_note=QLabel(theme_description(self.original.get('theme','Expert Night')));self.theme_note.setWordWrap(True);self.theme_note.setObjectName('subtitle');box.addWidget(self.theme_note)
        self.theme_combo.currentTextChanged.connect(lambda text:self.theme_note.setText(theme_description(text)))
        from .personalization import ThemePreview
        from ..visual_settings import color_profile
        self.color_preview=ThemePreview(color_profile(self.theme_combo.currentData(),self.custom_themes));box.addWidget(self.color_preview)
        self.theme_combo.currentTextChanged.connect(lambda name:self.color_preview.set_tokens(color_profile(name,self.custom_themes)))
        edit_theme=Button('Настроить цвета…',glyph='settings',motion=self.motion)
        edit_theme.clicked.connect(self.edit_colors);box.addWidget(edit_theme)
        remove_theme=Button('Удалить свою тему',glyph='trash',motion=self.motion)
        remove_theme.clicked.connect(self.remove_theme);box.addWidget(remove_theme)

        material_form=QFormLayout();box.addLayout(material_form)
        self.backdrop=MotionCombo(self.motion)
        for text,value in [('Авто · Живая прозрачность','auto'),('Системное стекло · Acrylic','acrylic'),('Системный фон · Mica','mica'),('Обычный фон','off'),('Живая прозрачность','transparent')]:self.backdrop.addItem(text,value)
        self.backdrop.setCurrentIndex(max(0,self.backdrop.findData(self.original.get('windows_backdrop','auto'))))
        self.backdrop.setAccessibleName('Материал окна Windows');material_form.addRow('Материал окна',self.backdrop)
        controller=getattr(self.parentWidget(),'_native_backdrop',None);result=getattr(controller,'result',None)
        self.backdrop.setToolTip('Живая прозрачность показывает фон за панелями. Acrylic и Mica используют материалы Windows.')
        reasons = {
            'system_transparency_disabled': 'в Windows выключены эффекты прозрачности',
            'remote_session': 'открыт удалённый сеанс',
            'high_contrast': 'включён высокий контраст',
            'composition_disabled': 'компоновщик Windows недоступен',
            'requires_windows_11_22621': 'системному материалу нужна Windows 11 22H2 или новее',
            'disabled_by_user': 'эффект отключён в настройках',
            'disabled_by_environment': 'эффект отключён параметром запуска',
            'window_style_rejected': 'Windows отклонила прозрачность окна',
            'not_windows': 'системный материал доступен в Windows',
            'not_native_windows': 'системный материал Windows недоступен в этом сеансе',
        }
        if result is not None:
            if result.applied and result.effective == 'transparent':
                status = 'Живая прозрачность окна · включена'
            elif result.applied and self.parentWidget().property('nativeBackdropActive'):
                status = f'Системный фон окна · {result.effective.capitalize()}'
            else:
                reason = reasons.get(result.reason, 'Windows не применила эффект')
                status = f'Обычный фон окна · {reason}'
            self.material_status = QLabel(status)
            self.material_status.setObjectName('subtitle')
            self.material_status.setWordWrap(True)
            self.material_status.setTextFormat(Qt.TextFormat.PlainText)
            box.addWidget(self.material_status)
        glass=self.toggle(box,'glass_enabled','Прозрачность и материалы','Управляет фоном окна и полупрозрачными панелями. Текст остаётся чётким.')
        from ..visual_settings import GLASS_CONTROLS
        form=QFormLayout();box.addLayout(form)
        self.glass_density,self.density_label=self.material_slider(
            form,'Плотность панелей',65,100,round(self.motion.glass_density*100),'%')
        low,high,_=GLASS_CONTROLS['window_tint']
        self.window_tint,self.tint_label=self.material_slider(
            form,'Затемнение окна',low,high,self.motion.window_tint,'%')
        low,high,_=GLASS_CONTROLS['dialog_blur']
        self.dialog_blur,self.blur_label=self.material_slider(
            form,'Размытие за диалогами',low,high,self.motion.dialog_blur,' px')
        self.window_tint.setToolTip('Сколько фонового цвета накладывать на прозрачное окно.')
        self.dialog_blur.setToolTip('Размытие рабочего пространства за диалогами и палитрой команд. 0 отключает размытие.')
        self.material_preview=MaterialPreview(self.motion);box.addWidget(self.material_preview)
        glass_demo=Button('Посмотреть стекло в диалоге',glyph='external',motion=self.motion)
        glass_demo.clicked.connect(self.preview_surface);box.addWidget(glass_demo)
        def changed(*_):
            self.motion.glass_enabled=glass.isChecked()
            self.motion.glass_density=self.glass_density.value()/100.
            self.motion.window_tint=self.window_tint.value()
            self.motion.dialog_blur=self.dialog_blur.value()
            self.glass_density.setEnabled(glass.isChecked())
            self.window_tint.setEnabled(glass.isChecked() and self.backdrop.currentData()!='off')
            self.dialog_blur.setEnabled(glass.isChecked())
            self.material_preview.update()
        for slider in (self.glass_density,self.window_tint,self.dialog_blur):
            slider.valueChanged.connect(changed)
        self.backdrop.currentIndexChanged.connect(changed);glass.toggled.connect(changed);changed()
        self.toggle(box,'aurora_enabled','Подсветка активной панели','Короткий градиентный переход при смене фокуса. Не анимируется в простое.')
        self.toggle(box,'palette_blur','Размывать фон палитры команд','Размывается только рабочее пространство за поиском, не его текст.')
        self.toggle(box,'soft_shadows','Мягкие тени','Для плавающих панелей и палитры команд.')
        self.toggle(box,'high_contrast','Контрастные границы','Более заметные разделители и второстепенные подписи.')
        box.addStretch()
    def material_slider(self,form,title,low,high,value,suffix):
        row=QHBoxLayout()
        slider=MotionSlider(self.motion);slider.setRange(low,high)
        slider.setValue(value);slider.setDisplay(float(value));slider.setAccessibleName(title)
        label=QLabel(f'{value}{suffix}');label.setMinimumWidth(52)
        slider.valueChanged.connect(lambda current:label.setText(f'{current}{suffix}'))
        row.addWidget(slider,1);row.addWidget(label);form.addRow(title,row)
        return slider,label
    def make_editor(self):
        box=self.page('Редактор','Шрифт и размер отступа также применяются к консоли Python.')
        form=QFormLayout();form.setVerticalSpacing(12);box.addLayout(form)
        self.font_combo=QFontComboBox();self.font_combo.setCurrentFont(code_font(self.original.get('font_family',''),self.original.get('font_size',13)));form.addRow('Шрифт кода',self.font_combo)
        self.font_size_spin=QSpinBox();self.font_size_spin.setRange(10,28);self.font_size_spin.setValue(self.original.get('font_size',13));form.addRow('Размер шрифта',self.font_size_spin)
        self.indent=QSpinBox();self.indent.setRange(1,8);self.indent.setValue(self.original.get('indent_width',4));form.addRow('Пробелов в отступе',self.indent)
        for key,title in [('minimap','Миникарта кода'),('live_insights','Live Insights после явного запуска'),('guides','Направляющие отступов'),('focus_block','Подсветка активного блока'),('git_gutter','Маркеры изменений Git'),('smooth_scroll','Плавная прокрутка'),('wrap','Перенос длинных строк')]:self.toggle(box,key,title)
        box.addStretch()
    def make_motion(self):
        box=self.page('Анимации','Переходы не задерживают ввод. Скрытые эффекты останавливаются. Пресет можно потом донастроить вручную.')
        preset_form=QFormLayout();box.addLayout(preset_form)
        self.motion_preset=MotionCombo(self.motion)
        from ..visual_settings import ANIMATION_NAMES
        for name,label in ANIMATION_NAMES.items():self.motion_preset.addItem(label,name)
        current_preset=self.original.get('animation_preset','Ultra')
        self.motion_preset.setCurrentIndex(max(0,self.motion_preset.findData(current_preset)))
        preset_form.addRow('Пресет анимаций',self.motion_preset)
        self.motion_note=QLabel('Пресет меняет только анимации. Тема, стекло и производительность независимы.');self.motion_note.setWordWrap(True);self.motion_note.setObjectName('subtitle');box.addWidget(self.motion_note)
        reduced=self.toggle(box,'reduced_motion','Уменьшить движение','Без декоративного движения. Фокус и состояние действий остаются видимыми.')
        reduced.toggled.connect(self.motion.set_reduced)
        surface_toggle=self.toggle(box,'surface_animations','Плавно разворачивать окна и меню','Окна раскрываются из центра, списки сверху или снизу. Текст не растягивается.')
        interactions=self.toggle(box,'interaction_animations','Анимировать повседневные действия','Фокус полей, выбор строк, сохранение, навигация и прокрутка. Ввод не задерживается.')
        interactions.toggled.connect(lambda value:self.motion.policy.__setitem__('interaction_animations',value))
        surface_toggle.toggled.connect(lambda value:self.motion.policy.update(surface_animations=value))
        self.toggle(box,'tab_animations','Выбор и перестановка вкладок','Открытие и закрытие регулируются ниже, в списке отдельных эффектов.')
        form=QFormLayout();box.addLayout(form)
        self.quality=MotionCombo(self.motion)
        for text,data in [('Автоматически','auto'),('Качество','full'),('Экономный режим','economy'),('Сбалансированная нагрузка','balanced')]:self.quality.addItem(text,data)
        self.quality.setCurrentIndex(max(0,self.quality.findData(self.original.get('motion_quality','auto'))));form.addRow('Производительность',self.quality)
        def quality_changed(*_):
            self.motion.quality=self.quality.currentData()
            self.motion.economy=self.motion.quality=='economy'
        self.quality.currentIndexChanged.connect(quality_changed)
        row=QHBoxLayout();self.speed=MotionSlider(self.motion);self.speed.setRange(40,200);self.speed.setSingleStep(10)
        self.speed.setValue(round(self.original.get('motion_speed',1.)*100));self.speed.setDisplay(float(self.speed.value()));self.speed.setAccessibleName('Скорость анимаций')
        self.speed_label=QLabel();self.speed_label.setMinimumWidth(38);row.addWidget(self.speed,1);row.addWidget(self.speed_label);form.addRow('Скорость',row)
        def speed_changed(value):self.speed_label.setText(f'{value/100:.1f}×');self.motion.speed=value/100
        self.speed.valueChanged.connect(speed_changed);speed_changed(self.speed.value())
        from ..visual_settings import animation_preset as effect_preset, EFFECTS, EASINGS
        def apply_motion_preset(index):
            name=self.motion_preset.currentData()
            if name=='Custom':return
            self.effect_values=effect_preset(name)
            for key in ('surface_animations','interaction_animations','tab_animations','aurora_enabled'):
                self.checks[key].setChecked(self.effect_values[key]['enabled'])
            self.motion.effect_profiles=copy.deepcopy(self.effect_values)
            self.show_effect()
        self.motion_preset.currentIndexChanged.connect(apply_motion_preset)
        intensity_row=QHBoxLayout();self.intensity=MotionSlider(self.motion);self.intensity.setRange(0,100)
        self.intensity.setValue(self.original.get('motion_intensity',65));self.intensity_label=QLabel(str(self.intensity.value())+'%');intensity_row.addWidget(self.intensity,1);intensity_row.addWidget(self.intensity_label);form.addRow('Интенсивность',intensity_row)
        def intensity_changed(value):self.intensity_label.setText(str(value)+'%');self.motion.intensity=value/100.
        self.intensity.valueChanged.connect(intensity_changed)
        self.effect_combo=MotionCombo(self.motion)
        for key,item in EFFECTS.items():self.effect_combo.addItem(item['label'],key)
        form.addRow('Отдельный эффект',self.effect_combo)
        self.effect_enabled=Switch('Эффект включён',self.motion);form.addRow('',self.effect_enabled)
        self.effect_duration=QSpinBox();self.effect_duration.setRange(0,1500);self.effect_duration.setSuffix(' мс');form.addRow('Базовая длительность',self.effect_duration)
        self.effect_easing=MotionCombo(self.motion)
        for key,label in EASINGS.items():self.effect_easing.addItem(label,key)
        form.addRow('Плавность',self.effect_easing)
        self.effect_combo.currentIndexChanged.connect(self.show_effect)
        self.effect_enabled.toggled.connect(self.edit_effect);self.effect_duration.valueChanged.connect(self.edit_effect);self.effect_easing.currentIndexChanged.connect(self.edit_effect)
        for key in ('surface_animations','interaction_animations','tab_animations','aurora_enabled'):
            self.checks[key].toggled.connect(lambda value,k=key:self.toggle_effect(k,value))
        reset_effect=Button('Сбросить этот эффект',glyph='refresh',motion=self.motion);reset_effect.clicked.connect(self.reset_effect);box.addWidget(reset_effect)
        self.show_effect()
        self.preview=MotionPreview(self.motion);box.addWidget(self.preview)
        preview_window=Button('Проверить открытие и закрытие',glyph='external',motion=self.motion)
        preview_window.clicked.connect(self.preview_surface);box.addWidget(preview_window)
        box.addStretch()
    def edit_colors(self):
        from .personalization import ThemeEditor
        from ..visual_settings import color_profile,theme_names
        name=self.theme_combo.currentData()
        initial=name if name in self.custom_themes else name+' · моя тема'
        dialog=ThemeEditor(self,initial,color_profile(name,self.custom_themes))
        if dialog.exec()!=QDialog.DialogCode.Accepted:return
        name,tokens=dialog.result_theme
        if name in theme_names():name+=' · моя тема'
        self.custom_themes[name]=tokens
        if self.theme_combo.findData(name)<0:self.theme_combo.addItem(name,name)
        self.theme_combo.setCurrentIndex(self.theme_combo.findData(name));self.color_preview.set_tokens(tokens)
    def remove_theme(self):
        name=self.theme_combo.currentData()
        if name not in self.custom_themes:return
        self.custom_themes.pop(name);self.theme_combo.removeItem(self.theme_combo.currentIndex());self.theme_combo.setCurrentIndex(self.theme_combo.findData('Expert Night'))
    def show_effect(self,*_):
        if not hasattr(self,'effect_combo'):return
        self._loading_effect=True;item=self.effect_values[self.effect_combo.currentData()]
        self.effect_enabled.setChecked(item['enabled']);self.effect_duration.setValue(item['duration']);self.effect_easing.setCurrentIndex(self.effect_easing.findData(item['easing']));self._loading_effect=False
    def edit_effect(self,*_):
        if self._loading_effect:return
        key=self.effect_combo.currentData();self.effect_values[key]={'enabled':self.effect_enabled.isChecked(),'duration':self.effect_duration.value(),'easing':self.effect_easing.currentData()}
        self.motion.effect_profiles=copy.deepcopy(self.effect_values)
        if key in self.checks:self.checks[key].setChecked(self.effect_enabled.isChecked())
        self.motion_preset.setCurrentIndex(self.motion_preset.findData('Custom'))
    def toggle_effect(self,key,value):
        if not hasattr(self,'effect_combo'):return
        self.effect_values[key]['enabled']=value;self.motion.effect_profiles=copy.deepcopy(self.effect_values)
        if not self._loading_effect:self.show_effect()
    def reset_effect(self):
        from ..visual_settings import animation_preset
        key=self.effect_combo.currentData();self.effect_values[key]=animation_preset('Ultra')[key]
        self.motion.effect_profiles=copy.deepcopy(self.effect_values);self.motion_preset.setCurrentIndex(self.motion_preset.findData('Custom'));self.show_effect()
    def preview_surface(self):
        """Visual-only test window; never starts an interpreter or writes data."""
        existing=getattr(self,'_surface_preview',None)
        from shiboken6 import isValid
        if existing is not None and isValid(existing) and existing.isVisible():
            existing.raise_();existing.activateWindow();return
        dialog=QDialog(self);dialog._surface_motion_override=self.motion;dialog.setWindowTitle('Предпросмотр анимации');dialog.resize(460,220)
        box=QVBoxLayout(dialog);box.setContentsMargins(24,24,24,24);box.setSpacing(16)
        label=QLabel('Предпросмотр окна');theme_styles(label, lambda: 'font-size:20px;font-weight:600;');box.addWidget(label)
        note=QLabel('Закрой это окно, чтобы увидеть анимацию закрытия.');note.setWordWrap(True);box.addWidget(note)
        close=Button('Закрыть',glyph='close',motion=self.motion);close.clicked.connect(dialog.accept);box.addWidget(close)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose);dialog.show()
        self._surface_preview=dialog

    def values(self):
        return {**{key:check.isChecked() for key,check in self.checks.items()},
                'theme':self.theme_combo.currentData(),'animation_preset':self.motion_preset.currentData(),'custom_themes':copy.deepcopy(self.custom_themes),'animation_effects':copy.deepcopy(self.effect_values),'motion_intensity':self.intensity.value(),
                'font_family':self.font_combo.currentFont().family(),'font_size':self.font_size_spin.value(),
                'indent_width':self.indent.value(),'motion_speed':self.speed.value()/100.,
                'motion_quality':self.quality.currentData(),'glass_density':self.glass_density.value()/100.,
                'window_tint':self.window_tint.value(),'dialog_blur':self.dialog_blur.value(),
                'windows_backdrop':self.backdrop.currentData()}
    def done(self,result):
        self.preview.finish_timer.stop();self.preview.run.set_busy(False);self.motion.set_reduced(True)
        super().done(result)
