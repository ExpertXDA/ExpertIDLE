"""A lightweight central start page; no project code runs while displaying it."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
                              QLabel, QFrame, QScrollArea, QSizePolicy, QBoxLayout,
                              QGraphicsOpacityEffect)

from .design import Brand, Button, ElidedLabel
from .effects import MotionBand
from .materials import GlassCard
from .theme_runtime import T, theme_styles
from ..recent_projects import normalize, pin, remove
from ..runtime import console_python
from ..worker_manager import WorkerManager, WorkerLimits, WorkerBusy


class Welcome(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.setObjectName('welcome_workspace')
        self.setAccessibleName('Стартовый экран ExpertIDLE')
        self.manager = WorkerManager(limits=WorkerLimits(max_workers=1, timeout_seconds=3))
        self.timer = QTimer(self);self.timer.setInterval(40);self.timer.timeout.connect(self.poll)
        self.request_id = None;self.pending_path = None;self.states = {};self.cards = {};self.card_rows = []
        self._columns = None
        self._intro_effect=None
        outer = QVBoxLayout(self);outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setObjectName('welcome_scroll')
        theme_styles(scroll,lambda:'QScrollArea#welcome_scroll {background:transparent;}')
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        body = QWidget();scroll.setWidget(body)
        body.setAutoFillBackground(False);scroll.viewport().setAutoFillBackground(False)
        column=QVBoxLayout(body);column.setContentsMargins(16,16,16,18);column.setSpacing(16)
        hero=GlassCard(motion=window.motion,raised=True);column.addWidget(hero)
        hero_layout=QVBoxLayout(hero);hero_layout.setContentsMargins(18,16,18,16);hero_layout.setSpacing(13)
        self.hero_header=QWidget()
        header=QHBoxLayout(self.hero_header);header.setContentsMargins(0,0,0,0);header.setSpacing(13)
        brand=Brand();brand.setFixedSize(54,54);header.addWidget(brand)
        titles = QVBoxLayout();titles.setSpacing(3)
        title = QLabel('Начать работу');title.setWordWrap(True)
        theme_styles(title, lambda: f'color:{T("editor.text")};font-size:25px;font-weight:600;')
        titles.addWidget(title)
        subtitle = QLabel('Создай файл или открой папку проекта.')
        subtitle.setWordWrap(True);subtitle.setObjectName('subtitle');titles.addWidget(subtitle)
        header.addLayout(titles,1);hero_layout.addWidget(self.hero_header)
        self.intro_band=MotionBand(window.motion,'welcome_enter',430);hero_layout.addWidget(self.intro_band)
        self.return_button=Button('К редактору',glyph='undo',motion=window.motion)
        self.return_button.shortcut='Esc';self.return_button.clicked.connect(window.show_editor)
        actions = QGridLayout();actions.setSpacing(10);self.actions = {};self.actions_layout = actions
        for index, (key, text, glyph, callback, shortcut) in enumerate([
            ('new', 'Новый файл', 'file', window.new_file, 'Ctrl+N'),
            ('open', 'Открыть файл', 'folder', window.open_file, 'Ctrl+O'),
            ('folder', 'Открыть папку', 'folder', window.open_folder, 'Ctrl+Shift+O'),
            ('project', 'Создать проект', 'plus', window.create_project, ''),
            ('python', 'Выбрать Python', 'code', window.choose_interpreter, ''),
            ('help', 'Справка', 'book', window.show_help, 'F1'),
        ]):
            button = Button(text, glyph=glyph, tone='cyan' if key == 'new' else None, motion=window.motion)
            button.primary = key == 'new';button.shortcut = shortcut;button.setMinimumHeight(40)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.clicked.connect(callback);button.setObjectName('welcome_' + key)
            actions.addWidget(button, index // 2, index % 2);self.actions[key] = button
        actions.setColumnStretch(0,1);actions.setColumnStretch(1,1);hero_layout.addLayout(actions)
        section=QHBoxLayout()
        heading=QLabel('Последние проекты');heading.setObjectName('section')
        theme_styles(heading,lambda:f"color:{T('editor.text')};font-size:15px;font-weight:650;")
        section.addWidget(heading,1);section.addWidget(self.return_button);column.addLayout(section)
        self.recent_band=MotionBand(window.motion,'welcome_recent',320);column.addWidget(self.recent_band)
        self.projects = QVBoxLayout();self.projects.setSpacing(8);column.addLayout(self.projects)
        column.addStretch()
        shortcut = QShortcut(QKeySequence('Esc'), self)
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut);shortcut.activated.connect(window.show_editor)

    def refresh(self):
        self.return_button.setVisible(bool(self.window.editors()))
        if self.request_id:self.manager.cancel(self.request_id)
        self.pending_path = None;self.states = {};self.cards = {};self.card_rows = []
        while self.projects.count():
            item = self.projects.takeAt(0)
            if item.widget():item.widget().hide();item.widget().deleteLater()
        self.entries = normalize(self.window.data['recent_projects'])
        if not self.entries:
            empty=GlassCard(motion=self.window.motion)
            empty_row=QHBoxLayout(empty);empty_row.setContentsMargins(12,9,12,9)
            caption=QLabel('Пока нет недавних проектов.');caption.setObjectName('subtitle')
            caption.setWordWrap(True);empty_row.addWidget(caption,1)
            self.projects.addWidget(empty);return
        for entry in self.entries:
            path = entry['path'];card = QFrame();card.setObjectName('welcome_project_card')
            theme_styles(card, lambda: f'QFrame#welcome_project_card {{background:{T("editor.background")};'
                         f'border:1px solid {T("base.line")};border-radius:10px;}}')
            row = QHBoxLayout(card);row.setContentsMargins(12, 10, 10, 10);row.setSpacing(8)
            text = QVBoxLayout();text.setSpacing(3)
            title = ElidedLabel(Path(path).name or path);title.setTextFormat(Qt.TextFormat.PlainText)
            title.setToolTip(path);text.addWidget(title)
            detail = ElidedLabel(path);detail.setTextFormat(Qt.TextFormat.PlainText)
            detail.setObjectName('subtitle');detail.setToolTip(path);text.addWidget(detail)
            state = QLabel('Проверка доступности…');state.setObjectName('subtitle');text.addWidget(state)
            row.addLayout(text, 1)
            controls = QWidget();buttons = QHBoxLayout(controls);buttons.setContentsMargins(0, 0, 0, 0);buttons.setSpacing(8)
            buttons.addStretch();row.addWidget(controls)
            open_button = Button('Открыть', glyph='folder', small=True, motion=self.window.motion)
            open_button.setAccessibleName('Открыть проект ' + path)
            open_button.clicked.connect(lambda checked=False, p=path: self.open_project(p));buttons.addWidget(open_button)
            favorite = Button('', glyph='pin', small=True, motion=self.window.motion);favorite.setCheckable(True)
            favorite.setChecked(entry['pinned']);favorite.setToolTip('Закрепить проект ' + path)
            favorite.clicked.connect(lambda checked=False, p=path: self.change_pin(p, checked));buttons.addWidget(favorite)
            forget = Button('', glyph='close', small=True, motion=self.window.motion)
            forget.setToolTip('Убрать из списка ' + path)
            forget.clicked.connect(lambda checked=False, p=path: self.forget(p));buttons.addWidget(forget)
            self.card_rows.append(row)
            self.projects.addWidget(card);self.cards[path] = (state, open_button)
        self.reflow()
        try:
            self.request_id = self.manager.submit('workspace.paths', {'paths': [e['path'] for e in self.entries]},
                project_id='welcome', interpreter=console_python(), latest_key='welcome-paths')
        except (WorkerBusy, ValueError) as exc:
            self.request_id = None;self.window.error(str(exc));self.finish_unchecked()
        self.timer.start()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.reflow()

    def showEvent(self,event):
        super().showEvent(event)
        if self.window._removing_tab:return
        self.intro_band.play()
        motion=self.window.motion
        if motion.economy or motion.suspended or not motion.enabled('welcome_enter') or not motion.strength():
            return
        if self._intro_effect is None:
            self._intro_effect=QGraphicsOpacityEffect(self.hero_header)
            self._intro_effect.motion_effect='welcome_enter'
            self.hero_header.setGraphicsEffect(self._intro_effect)
        self._intro_effect.setOpacity(.73);self._intro_effect.setEnabled(True)
        animation=motion.animate(self._intro_effect,b'opacity',1.,340)
        if animation:animation.finished.connect(self.stop_intro)
        else:self.stop_intro()

    def stop_intro(self):
        if self._intro_effect is not None:
            self.window.motion.cancel(self._intro_effect,b'opacity')
            self._intro_effect.setEnabled(False)

    def hideEvent(self,event):
        self.stop_intro()
        super().hideEvent(event)

    def reflow(self):
        if not hasattr(self, 'actions_layout'):return
        columns = 1 if self.width() < 620 else 2
        if columns != self._columns:
            self._columns = columns
            while self.actions_layout.count():self.actions_layout.takeAt(0)
            for index, button in enumerate(self.actions.values()):
                self.actions_layout.addWidget(button, index // columns, index % columns)
            self.actions_layout.setColumnStretch(1, 1 if columns == 2 else 0)
        direction = QBoxLayout.Direction.TopToBottom if self.width() < 460 else QBoxLayout.Direction.LeftToRight
        for row in self.card_rows:row.setDirection(direction)

    def change_pin(self, path, checked):
        self.window.data['recent_projects'] = pin(self.window.data['recent_projects'], path, checked)
        self.window.settings.save();self.refresh()
        self.recent_band.play()

    def forget(self, path):
        self.window.data['recent_projects'] = remove(self.window.data['recent_projects'], path)
        self.window.settings.save();self.refresh()
        self.recent_band.play()

    def open_project(self, path):
        state = self.states.get(path)
        if state == 'available':
            self.window.set_project(path)
            if self.window.editors():self.window.show_editor()
        elif state is None and self.request_id:
            self.pending_path = path
            self.cards[path][0].setText('Проверяем папку перед открытием…')
        else:self.window.message('Папка недоступна. Можно выбрать её новый путь через «Открыть папку».')

    def finish_unchecked(self):
        for path, (label, button) in self.cards.items():
            if path not in self.states:
                self.states[path] = 'unavailable';label.setText('Не удалось проверить папку');button.setEnabled(False)

    def poll(self):
        for event in self.manager.drain():
            message = event.message
            if event.stale or message['request_id'] != self.request_id:continue
            status = message['status']
            if status == 'partial':
                index = message['payload']['index'];state = message['payload']['state']
                path = self.entries[index]['path'];self.states[path] = state
                label, button = self.cards[path]
                label.setText({'available': 'Готов к работе', 'missing': 'Папка не найдена', 'unavailable': 'Папка недоступна'}[state])
                button.setEnabled(state == 'available')
                if self.pending_path == path:
                    self.pending_path = None;self.open_project(path)
            elif status in ('completed', 'failed', 'cancelled'):
                self.request_id = None;self.finish_unchecked()
        if self.manager.stats()['retained'] == 0:self.timer.stop()

    def dispose(self):
        self.timer.stop();self.manager.close()
