"""ExpertIDLE Qt workspace. All execution and I/O services stay outside Qt."""
from __future__ import annotations
from .theme_runtime import T, TSS, theme_styles, theme_rgba
import base64
from itertools import groupby
import json
import os
from pathlib import Path
import queue
import re
import shlex
import shutil
import sys
import threading
import time
import uuid

from PySide6.QtCore import Qt, QTimer, QByteArray, QSize, QPoint, Signal, QEvent
from PySide6.QtGui import QAction, QColor, QFont, QKeySequence, QTextCursor, QTextDocument
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QFrame,QHBoxLayout,QVBoxLayout,QLabel,
    QDockWidget,QTabWidget,QTreeView,QTreeWidget,QTreeWidgetItem,QListWidget,QListWidgetItem,
    QPlainTextEdit,QLineEdit,QFileDialog,QMessageBox,QInputDialog,QDialog,QDialogButtonBox,
    QToolBar,QFileIconProvider,QFormLayout,QCheckBox,QSpinBox,QDoubleSpinBox,QComboBox,QFontComboBox,QSplitter,QMenu,QSizePolicy,QStackedWidget,QLayout,QScrollArea)
try:
    from PySide6.QtGui import QFileSystemModel
except ImportError:
    from PySide6.QtWidgets import QFileSystemModel

from .design import C,STYLE,Motion,Button,Brand,Tabs,icon,app_icon,code_font,DockHeader,FocusBorder,Switch,ElidedLabel
from .presets import apply_theme_colors, theme_preset
from .editor import Editor
from .materials import GlassDock, paint_scene, stylesheet as glass_stylesheet
from .surface_motion import SurfaceTransitions
from .feedback import MotionMenu, Notifications
from .findbar import FindBar
from ..workbench_service import WorkbenchService
QMenu = MotionMenu
from .design import MotionSlider
from .effects import Surface,Reveal,DockPreview,MotionBand,SessionStatus,floating_shadow
from .console import Console
from .panes import Palette, VariableTree, layout
from .terminal import Terminal
from ..documents import Document,selection_source,scan_project,comment_text
from ..storage import Settings,TextFile,FileChangedError,config_directory
from ..kernel import BackgroundKernel,default_interpreter
from .workspace_session import WorkspaceSession
from ..analysis_service import AnalysisService
from ..gitservice import GitService
from ..debugger import DAPClient
from ..syntax import qt_offset,python_offset
from .. import __version__

SESSION_LABELS={'offline':'Готово','starting':'Запуск Python…','busy':'Выполняется…',
                'input':'Ожидание ввода','ready':'Готово'}


class ProjectIcons(QFileIconProvider):
    def icon(self,info):
        if hasattr(info,'isDir'):
            return icon('folder' if info.isDir() else 'code' if info.suffix() in ('py','pyw') else 'file',C['violet'] if info.isDir() else C['cyan'])
        return icon('folder',C['violet'])


class WorkspaceTabs(QTabWidget):
    def __init__(self,motion,parent=None):
        super().__init__(parent);self.setTabBar(Tabs(motion,self));self.setDocumentMode(True);self.setTabsClosable(True)
        self.setMovable(True)


class Window(QMainWindow):
    scanFinished=Signal(object)
    def menuBar(self):
        chrome=getattr(self,'main_chrome',None)
        return chrome.menu if chrome is not None else super().menuBar()
    def __init__(self,settings=None,restore=True,start_kernel=False):
        super().__init__()
        if os.name=='nt':self.setWindowFlag(Qt.WindowType.FramelessWindowHint,True)
        self.settings=settings or Settings();self.data=self.settings.data
        from .theme_runtime import activate
        activate(self.data,True)
        self.motion=Motion(self.data['reduced_motion'],self.data['motion_speed']);self.motion.configure(self.data)
        self.main_chrome=None
        if os.name=='nt':
            from .chrome import MainChrome
            self.main_chrome=MainChrome(self,self.motion);self.setMenuWidget(self.main_chrome)
        from .native_backdrop import attach
        attach(self,self.data,pixel_alpha=True)
        self.kernel=BackgroundKernel();self.analysis=AnalysisService();self.git=GitService();self.debug=None
        self.workbench=WorkbenchService();self.format_pending=None;self.history_dialog=None
        self._snippet_store=None;self.snippet_dialog=None
        self._code_actions=None;self._trace_history=None;self._algorithm_visualizer=None;self._test_explorer=None;self._environment_manager=None
        self._snippet_versions={os.path.normcase(os.path.abspath(path)):tuple(sys.version_info[:2])
                                for path in (sys.executable,getattr(sys,'_base_executable',sys.executable))}
        self.pending_run=None;self.pending_console=None;self.pending_inspection={};self.dap_pending={}
        self.debug_thread=None;self.debug_frame=None;self.debug_started=False;self.debug_launch_data=None;self.debug_init=False
        self._closing=False;self._removing_tab=False;self._restoring=True;self._last_kernel_state='';self._last_error='';self.git_root=None;self.file_index=[]
        self._git_trusted=False;self._git_generation=0
        from .code_navigation import CodeNavigation
        self.code_navigation=CodeNavigation(self)
        self._gutter_inflight=set();self._gutter_resubmit=False
        self.gutter_timer=QTimer(self);self.gutter_timer.setSingleShot(True);self.gutter_timer.setInterval(450);self.gutter_timer.timeout.connect(self.refresh_git_gutter)
        self._scan_generation=0;self.scanFinished.connect(self.scanned)
        packaged_examples=Path(__file__).resolve().parents[2]/'examples'
        examples=self.settings.directory/'Projects'/'Examples'
        if not examples.exists():shutil.copytree(packaged_examples,examples)
        configured=Path(self.data['project']) if self.data['project'] else examples
        self.project=configured if configured.is_dir() and configured!=packaged_examples else examples
        configured_interpreter=self.data['interpreter'] or os.environ.get('EXPERTIDLE_BASE_PYTHON') or default_interpreter()
        self._missing_interpreter=None
        if self.data['interpreter'] and not Path(configured_interpreter).is_file():
            self._missing_interpreter=str(Path(configured_interpreter))
            configured_interpreter=default_interpreter()
        self.interpreter=str(Path(configured_interpreter).resolve())
        self._revealed=False
        from .pane_motion import WindowTransition
        self.window_transition=WindowTransition(self)
        self.window_transition.prepare()
        self.setWindowTitle('ExpertIDLE')
        self.setWindowIcon(app_icon());self.resize(1500,980);self.setMinimumSize(420,270)
        self.setDockNestingEnabled(True)
        self.setDockOptions(QMainWindow.DockOption.AllowNestedDocks|QMainWindow.DockOption.AllowTabbedDocks|QMainWindow.DockOption.GroupedDragging|QMainWindow.DockOption.AnimatedDocks)
        self.setAnimated(not self.motion.reduced)
        self.setCorner(Qt.Corner.BottomLeftCorner,Qt.DockWidgetArea.BottomDockWidgetArea)
        self.setCorner(Qt.Corner.BottomRightCorner,Qt.DockWidgetArea.BottomDockWidgetArea)
        self.commands=[];self.docks={};self.dock_preview=DockPreview(self,self.motion)
        self.build_workspace();self.build_docks()
        from .docking import DockDragController
        self.dock_drag=DockDragController(self)
        self.build_menus();self.build_status();self.notifications=Notifications(self,self.motion);self.build_activity_bar();self.install_focus_borders()
        self.session = WorkspaceSession(self)
        self.poll_timer=QTimer(self);self.poll_timer.setInterval(30);self.poll_timer.timeout.connect(self.poll);self.poll_timer.start()
        self.set_project(self.project,save=False)
        if restore:self.restore_session()
        if not self.editors():
            if restore:self.show_welcome()
            else:
                example=examples/'welcome.py'
                if example.is_file():self.open_path(example)
                else:self.new_file()
        self._restoring=False
        if restore and self.data.get('qt_geometry'):
            try:self.restoreGeometry(QByteArray.fromBase64(self.data['qt_geometry'].encode()))
            except (ValueError,TypeError):pass
        if restore and self.data.get('qt_state'):
            try:self.restoreState(QByteArray.fromBase64(self.data['qt_state'].encode()),3)
            except (ValueError,TypeError):pass
        else:self.apply_layout('studio')
        if self.data.get('window_maximized'):self.showMaximized()
        from .design import contrast_style
        theme_styles(self, lambda: glass_stylesheet(self.data) + contrast_style(self.data.get('high_contrast', False)))
        self.surface_transitions=SurfaceTransitions(self,self.motion)
        from .interactions import ActionMotion
        self.action_motion=ActionMotion(self)
        from .living import ConsoleMorph,ExecutionTrace
        from .pane_motion import PaneMotion
        self.console_morph=ConsoleMorph(self)
        self.pane_motion=PaneMotion(self)
        from .navigation import DockNavigation
        self.dock_navigation=DockNavigation(self)
        self.execution_trace=ExecutionTrace(self.run_button,self.motion)
        self.active_changed();self.snapshot()
        if start_kernel:QTimer.singleShot(0,self.restart_kernel)

    def build_activity_bar(self):
        from .navigation import DockActivityButton
        self.activity_buttons={}
        toolbar=QToolBar('Боковая панель',self);toolbar.setObjectName('activity_bar');toolbar.setMovable(False);toolbar.setFloatable(False)
        theme_styles(toolbar, lambda: 'QToolBar {background:rgba(10,16,28,185);border-right:1px solid rgba(172,178,205,35);padding:12px 2px;spacing:10px;}')
        entries=[('project','folder','Проводник · Ctrl+B',lambda:self.toggle_dock('project')),('search','search','Перейти к файлу · Ctrl+P',self.quick_open),('variables','variables','Переменные Python',lambda:self.toggle_dock('variables')),('debug','bug','Отладчик',lambda:self.toggle_dock('debug')),('git','git','Контроль версий',self.show_git),('terminal','terminal','Терминал · Ctrl+`',self.show_terminal)]
        for key,glyph,tip,callback in entries:
            b=DockActivityButton(glyph,self.motion);b.setFixedSize(42,44);b.flat=True;b.setCheckable(key!='search');b.setObjectName('activity_'+key);b.setToolTip(tip);b.setAccessibleName(tip);b.clicked.connect(callback);toolbar.addWidget(b);self.activity_buttons[key]=b
        spacer=QWidget();spacer.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Expanding);toolbar.addWidget(spacer)
        b=Button('',glyph='settings',motion=self.motion);b.setObjectName('appearance_settings');b.flat=True;b.setToolTip('Настройки · Ctrl+,');b.clicked.connect(self.preferences);toolbar.addWidget(b);self.settings_button=b
        self.addToolBar(Qt.ToolBarArea.LeftToolBarArea,toolbar);self.activity_toolbar=toolbar

    def install_focus_borders(self):
        self.focus_borders=[FocusBorder(self.centralWidget(),self.motion)]
        self.focus_borders.extend(FocusBorder(dock,self.motion) for dock in self.docks.values())
        QApplication.instance().focusChanged.connect(self.focus_changed)
    def focus_changed(self,old,new):
        if self._closing:return
        if hasattr(self,'dock_navigation'):self.dock_navigation.sync()
        for border in self.focus_borders:
            border.activate(new is not None and (new is border.host or border.host.isAncestorOf(new)))
    def paintEvent(self,event):
        from PySide6.QtGui import QPainter
        painter=QPainter(self)
        from .native_backdrop import active,paint_native_tint,tint_alpha
        if active(self):
            alpha = tint_alpha(self.motion,self._native_backdrop.result.effective)
            paint_native_tint(painter,self.rect(),alpha)
        else:paint_scene(painter,self.rect(),self.motion)
        painter.end()
    def showEvent(self,event):
        super().showEvent(event)
        if hasattr(self,'motion'):self.motion.suspend(False)
        if not getattr(self,'_revealed',True):
            self._revealed=True
            self.window_transition.open()
    def hideEvent(self,event):
        if hasattr(self,'motion'):self.motion.suspend(True)
        super().hideEvent(event)
    def open_logs(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.settings.directory)))
    def install_update(self):
        from .maintenance import install_update
        install_update(self)
    def rollback_update(self):
        from .maintenance import rollback_update
        rollback_update(self)

    def build_workspace(self):
        central=Surface();v=QVBoxLayout(central);v.setContentsMargins(9,0,9,9);v.setSpacing(0)
        bar=QFrame();bar.setObjectName('topbar');row=QHBoxLayout(bar);row.setContentsMargins(13,8,13,8);row.setSpacing(10)
        if self.main_chrome is None:
            row.addWidget(Brand());brand=QVBoxLayout();name=QLabel('ExpertIDLE');theme_styles(name, lambda: 'font-size:18px;font-weight:600;');brand.addWidget(name)
            subtitle=QLabel('Python IDE');subtitle.setObjectName('subtitle');brand.addWidget(subtitle);row.addLayout(brand);row.addSpacing(16)
        self.file_tools=QFrame();self.file_tools.setObjectName('workspace_tools')
        style_tools=lambda: f"QFrame#workspace_tools {{background:{T('base.panel')};border:1px solid {T('base.line')};border-radius:8px;}}"
        theme_styles(self.file_tools,style_tools)
        quick=QHBoxLayout(self.file_tools);quick.setContentsMargins(4,2,4,2);quick.setSpacing(2)
        for glyph,tip,callback in [('file','Новый файл · Ctrl+N',self.new_file),('folder','Открыть файл… · Ctrl+O',self.open_file),('save','Сохранить · Ctrl+S',self.save_current),('undo','Отменить · Ctrl+Z',lambda:self.edit_action('undo')),('redo','Повторить · Ctrl+Y',lambda:self.edit_action('redo'))]:
            button=Button('',glyph=glyph,motion=self.motion,small=True);button.setFixedSize(35,34);button.flat=True;button.setToolTip(tip);button.setAccessibleName(tip);button.clicked.connect(callback);quick.addWidget(button)
        row.addWidget(self.file_tools);row.addStretch(1)
        self.search_button=Button('Поиск команд…',glyph='search',motion=self.motion);self.search_button.shortcut='Ctrl+Shift+P';self.search_button.setMinimumWidth(170);self.search_button.setMaximumWidth(530);self.search_button.clicked.connect(self.command_palette);row.addWidget(self.search_button,3)
        row.addStretch(1)
        self.run_button=Button('Запустить',glyph='play',tone='cyan',motion=self.motion);self.run_button.shortcut='F5';self.run_button.primary=True;self.run_button.clicked.connect(self.run_file);row.addWidget(self.run_button)
        self.run_button.setFixedWidth(148)
        right=QFrame();right.setObjectName('workspace_tools');theme_styles(right,style_tools)
        controls=QHBoxLayout(right);controls.setContentsMargins(4,2,4,2);controls.setSpacing(2)
        self.debug_button=Button('',glyph='bug',tone='violet',motion=self.motion);self.debug_button.setToolTip("Начать отладку · Ctrl+F5");self.debug_button.clicked.connect(self.start_debug)
        self.stop_button=Button('',glyph='stop',tone='pink',motion=self.motion);self.stop_button.setToolTip('Остановить процесс · Shift+F5');self.stop_button.clicked.connect(self.stop_all)
        self.layout_button=Button('',glyph='layout',motion=self.motion);self.layout_button.setToolTip('Раскладка рабочего пространства');self.layout_button.clicked.connect(self.layout_menu)
        for button in (self.debug_button,self.stop_button,self.layout_button):
            button.setFixedSize(37,34);button.flat=True;button.setAccessibleName(button.toolTip());controls.addWidget(button)
        row.addWidget(right)
        bar.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Preferred)
        self.top_toolbar=QToolBar('Главные действия',self);self.top_toolbar.setObjectName('main_toolbar');self.top_toolbar.setMovable(False);self.top_toolbar.setFloatable(False);self.top_toolbar.addWidget(bar);self.addToolBar(Qt.ToolBarArea.TopToolBarArea,self.top_toolbar)
        context=QFrame();context.setObjectName('workspace_context')
        theme_styles(context,lambda:f"QFrame#workspace_context {{background:{T('base.panel')};border-radius:8px;}}")
        context_box=QVBoxLayout(context);context_box.setContentsMargins(0,0,0,0);context_box.setSpacing(0)
        breadcrumb=QHBoxLayout();self.breadcrumb=ElidedLabel('');self.breadcrumb.setObjectName('section')
        theme_styles(self.breadcrumb,lambda:f"color:{T('editor.text')};font-weight:600;")
        path_icon=QLabel();path_icon.setPixmap(icon('folder',C['cyan']).pixmap(15,15));breadcrumb.addWidget(path_icon)
        breadcrumb.addWidget(self.breadcrumb,1)
        self.recovery_label=Button('',glyph='check',tone='cyan',small=True,motion=self.motion);self.recovery_label.flat=True;self.recovery_label.setFocusPolicy(Qt.FocusPolicy.NoFocus);self.recovery_label.setToolTip('Автовосстановление включено. Исходные файлы не сохраняются автоматически.');breadcrumb.addWidget(self.recovery_label);breadcrumb.setContentsMargins(12,3,6,3)
        self.tabs=WorkspaceTabs(self.motion);self.tabs.currentChanged.connect(self.active_changed);self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.tabBar().setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu);self.tabs.tabBar().customContextMenuRequested.connect(self.tab_menu)
        self.workspace_stack=QStackedWidget();self.workspace_stack.addWidget(self.tabs);self.welcome=None
        context_box.addLayout(breadcrumb)
        self.context_band=MotionBand(self.motion,'workspace_context',300)
        context_box.addWidget(self.context_band);v.addWidget(context);v.addWidget(self.workspace_stack,1)
        add_tab=Button('',glyph='plus',small=True,motion=self.motion);add_tab.flat=True;add_tab.setToolTip('Новый файл · Ctrl+N');add_tab.clicked.connect(self.new_file);self.tabs.setCornerWidget(add_tab)
        self.find_bar=FindBar(self);self.find_text=self.find_bar.query;self.replace_text=self.find_bar.replacement
        v.insertWidget(1,self.find_bar)
        self.setCentralWidget(central)

    def dock(self,key,title,widget,area):
        if key in ('variables','debug','git'):
            scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Ignored)
            scroll.setWidget(widget)
            scroll.viewport().setAutoFillBackground(False);widget.setAutoFillBackground(False)
            widget=scroll
        dock=GlassDock(title,self);dock.setObjectName('dock_'+key);widget.setObjectName('panel_content');dock.setWidget(widget);dock.setContentsMargins(1,1,1,1);dock.topLevelChanged.connect(lambda floating,d=dock:floating_shadow(d,floating and self.data.get('soft_shadows',True)))
        dock.setTitleBarWidget(DockHeader(dock,{'project':'folder','console':'terminal','variables':'variables','debug':'bug','git':'git','problems':'warning','terminal':'terminal','trace':'clock'}.get(key,'code'),self.motion));dock.setAllowedAreas(Qt.DockWidgetArea.AllDockWidgetAreas);dock.setMinimumSize(160,100)
        self.addDockWidget(area,dock);self.docks[key]=dock;return dock

    def build_docks(self):
        project=QWidget();box=layout(project);top=QHBoxLayout();self.project_label=QLabel('');self.project_label.setObjectName('section');top.addWidget(self.project_label,1)
        open_=Button('',glyph='folder',motion=self.motion,small=True);open_.clicked.connect(self.open_folder);top.addWidget(open_);box.addLayout(top)
        self.file_model=QFileSystemModel(self);self.file_model.setReadOnly(True);self.file_icons=ProjectIcons();self.file_model.setIconProvider(self.file_icons)
        from .project_tree import ProjectTreeView
        self.file_tree=ProjectTreeView(self.motion);self.file_tree.setModel(self.file_model);self.file_tree.setHeaderHidden(True);self.file_tree.setAnimated(not self.motion.reduced);self.file_tree.setIndentation(16)
        for col in (1,2,3):self.file_tree.hideColumn(col)
        self.file_tree.doubleClicked.connect(lambda index:self.open_project_path(Path(self.file_model.filePath(index))) if not self.file_model.isDir(index) else None)
        box.addWidget(self.file_tree,1);self.dock('project','Проект',project,Qt.DockWidgetArea.LeftDockWidgetArea)
        self.console=Console(self.motion,settings=self.settings);self.console.interruptRequested.connect(self.console_interrupt);self.console.assistRequested.connect(self.console_assist);self.console.submitted.connect(self.console_submit);self.console.eofRequested.connect(self.console_eof);self.console.restartRequested.connect(self.restart_kernel);self.console.output.location.connect(self.open_location)
        self.dock('console','Консоль Python',self.console,Qt.DockWidgetArea.BottomDockWidgetArea)
        self.terminal=Terminal(self.motion);self.dock('terminal','Терминал',self.terminal,Qt.DockWidgetArea.BottomDockWidgetArea)
        self.problems=QTreeWidget();self.problems.setHeaderLabels(['Уровень','Расположение','Описание']);self.problems.setColumnWidth(0,90);self.problems.setColumnWidth(1,220)
        self.problems.itemActivated.connect(self.problem_open);self.dock('problems','Проблемы',self.problems,Qt.DockWidgetArea.BottomDockWidgetArea)
        self.variables=VariableTree();self.variables.expandRequested.connect(self.expand_variable);self.variables.editRequested.connect(self.edit_variable)
        variable_widget=QWidget();v=layout(variable_widget);title=QHBoxLayout();caption=QLabel('Текущий сеанс');caption.setObjectName('subtitle');title.addWidget(caption,1)
        refresh=Button('',glyph='refresh',motion=self.motion,small=True);refresh.clicked.connect(self.refresh_variables);title.addWidget(refresh);v.addLayout(title)
        self.variable_filter=QLineEdit();self.variable_filter.setPlaceholderText('Фильтр переменных…');self.variable_filter.addAction(icon('search'),QLineEdit.ActionPosition.LeadingPosition);self.variable_filter.textChanged.connect(self.variables.filter_items);v.addWidget(self.variable_filter);v.addWidget(self.variables,1)
        self.dock('variables','Переменные',variable_widget,Qt.DockWidgetArea.RightDockWidgetArea)
        self.build_debug_pane();self.build_git_pane()
        self.tabifyDockWidget(self.docks['console'],self.docks['terminal']);self.tabifyDockWidget(self.docks['console'],self.docks['problems'])
        self.tabifyDockWidget(self.docks['variables'],self.docks['debug']);self.tabifyDockWidget(self.docks['variables'],self.docks['git'])

    def build_debug_pane(self):
        panel=QWidget();v=layout(panel);row=QHBoxLayout();row.setSpacing(3);self.debug_actions={}
        controls=[('continue','play','Продолжить • F8'),('pause','pause','Пауза'),('next','step','Шаг с обходом · F10'),('stepIn','into','Шаг внутрь • F11'),('stepOut','out','Шаг с выходом · Shift+F11')]
        for command,glyph,tooltip in controls:
            button=Button('',glyph=glyph,tone='cyan' if command=='continue' else None,small=True,motion=self.motion);button.setToolTip(tooltip);button.clicked.connect(lambda checked=False,c=command:self.debug_control(c));row.addWidget(button);self.debug_actions[command]=button
        row.addStretch();v.addLayout(row);self.debug_status=QLabel('Не запущен • Ctrl+F5');self.debug_status.setObjectName('subtitle');v.addWidget(self.debug_status)
        label=QLabel('Стек вызовов');label.setObjectName('section');v.addWidget(label)
        self.stack=QListWidget();self.stack.setMaximumHeight(150);self.stack.itemActivated.connect(self.select_frame);self.stack.itemClicked.connect(self.select_frame);v.addWidget(self.stack)
        self.debug_vars=VariableTree();self.debug_vars.expandRequested.connect(self.expand_debug_variable);self.debug_vars.editRequested.connect(self.edit_debug_variable);v.addWidget(self.debug_vars,1)
        watchrow=QHBoxLayout();self.watch_input=QLineEdit();self.watch_input.setPlaceholderText('Добавить выражение…');watchrow.addWidget(self.watch_input,1)
        add=Button('+',motion=self.motion,small=True);add.clicked.connect(self.add_watch);self.watch_input.returnPressed.connect(self.add_watch);watchrow.addWidget(add);v.addLayout(watchrow)
        self.watches=QTreeWidget();self.watches.setHeaderLabels(['Выражение','Значение']);self.watches.setMaximumHeight(130);self.watches.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu);self.watches.customContextMenuRequested.connect(self.watch_menu);v.addWidget(self.watches)
        self.eval_input=QLineEdit();self.eval_input.setPlaceholderText('Вычислить выражение…');self.eval_input.returnPressed.connect(self.debug_evaluate);v.addWidget(self.eval_input)
        self.dock('debug','Отладчик',panel,Qt.DockWidgetArea.RightDockWidgetArea)

    def build_git_pane(self):
        panel=QWidget();v=layout(panel);v.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint);row=QHBoxLayout();self.branch_label=QLabel('Репозиторий');self.branch_label.setObjectName('subtitle');row.addWidget(self.branch_label,1)
        history=Button('',glyph='clock',motion=self.motion,small=True);history.setToolTip('История Git');history.clicked.connect(self.show_history);row.addWidget(history)
        refresh=Button('',glyph='refresh',motion=self.motion,small=True);refresh.clicked.connect(self.git_refresh);row.addWidget(refresh);v.addLayout(row)
        self.git_files=QTreeWidget();self.git_files.setHeaderLabels(['Статус','Файл']);self.git_files.setColumnWidth(0,100);self.git_files.itemClicked.connect(lambda *_:self.git_diff());v.addWidget(self.git_files,1)
        row=QHBoxLayout();row.setSpacing(3)
        for text,tip,action in [('Добавить','Добавить выбранный файл в индекс Git','stage'),('Убрать','Убрать выбранный файл из индекса Git','unstage')]:
            b=Button(text,small=True,motion=self.motion);b.setToolTip(tip);b.clicked.connect(lambda checked=False,a=action:self.git_modify(a));row.addWidget(b)
        b=Button('Индекс',small=True,motion=self.motion);b.setToolTip('Показать подготовленные изменения');b.clicked.connect(lambda:self.git_diff(True));row.addWidget(b);v.addLayout(row)
        self.diff=QPlainTextEdit();self.diff.setReadOnly(True);self.diff.setFont(code_font(size=11));self.diff.setMaximumBlockCount(20000)
        from .presentation import DiffHighlighter
        self.diff_highlighter=DiffHighlighter(self.diff.document());v.addWidget(self.diff,1)
        self.commit_message=QLineEdit();self.commit_message.setPlaceholderText('Сообщение коммита');v.addWidget(self.commit_message)
        commit=Button('Создать коммит',glyph='git',tone='violet',motion=self.motion);commit.clicked.connect(self.git_commit);v.addWidget(commit)
        self.dock('git','Git',panel,Qt.DockWidgetArea.RightDockWidgetArea)

    def edit_action(self,name):
        focus=QApplication.focusWidget()
        target=focus if isinstance(focus,(QPlainTextEdit,QLineEdit)) else self.editor()
        if target and hasattr(target,name):getattr(target,name)()
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'file_tools'):self.file_tools.setVisible(self.width()>=1250)
        if hasattr(self,'search_button'):
            self.search_button.shortcut='Ctrl+Shift+P' if self.width()>=1140 else ''
            self.search_button.updateGeometry();self.search_button.update()
        compact=self.width()<=1100
        if (hasattr(self,'docks') and {'project','variables'}<=self.docks.keys()
                and getattr(self,'_compact_docks',None)!=compact and not getattr(self,'_restoring',True)
                and self.data.get('layout','studio')!='focus'):
            self._compact_docks=compact
            self.resizeDocks([self.docks['project'],self.docks['variables']],
                             [190,240] if compact else [235,330],Qt.Orientation.Horizontal)
    def nativeEvent(self,event_type,message):
        """Expose the custom frame to the Windows move, resize and Snap loop."""
        if os.name=='nt' and self.windowFlags() & Qt.WindowType.FramelessWindowHint:
            import ctypes
            from ctypes import wintypes
            msg=wintypes.MSG.from_address(int(message))
            controller = getattr(self, '_native_backdrop', None)
            api = controller.backend.api if controller is not None else None
            if api is not None and msg.message == 0x0083 and msg.lParam:  # WM_NCCALCSIZE
                api.fit_maximized_client(msg.hWnd, int(msg.lParam))
                return True, 0
            chrome = getattr(self, 'main_chrome', None)
            if api is not None and chrome is not None:
                # Windows still receives non-client hover for Snap Layouts.
                # The actual click belongs to the custom button rectangle.
                if msg.message == 0x00A1 and msg.wParam == 9:  # WM_NCLBUTTONDOWN, HTMAXBUTTON
                    chrome.set_native_maximize_pressed(True)
                    api.user.SetCapture(msg.hWnd)
                    return True, 0
                if chrome.native_maximize_pressed:
                    if msg.message in (0x0202, 0x00A2):  # WM_LBUTTONUP / WM_NCLBUTTONUP
                        chrome.set_native_maximize_pressed(False)
                        api.user.ReleaseCapture()
                        point = api.cursor_in_client(msg.hWnd)
                        scale = self.devicePixelRatioF()
                        if point is not None and chrome.maximize_contains(QPoint(*(int(v / scale) for v in point))):
                            QTimer.singleShot(0, chrome.toggle_maximized)
                        return True, 0
                    if msg.message == 0x0215:  # WM_CAPTURECHANGED
                        chrome.set_native_maximize_pressed(False)
            if api is not None and msg.message == 0x0084:  # WM_NCHITTEST
                raw = int(msg.lParam)
                screen_x = ctypes.c_short(raw & 0xffff).value
                screen_y = ctypes.c_short((raw >> 16) & 0xffff).value
                point = api.client_point(msg.hWnd, screen_x, screen_y)
                if point is not None:
                    scale = self.devicePixelRatioF()
                    x, y = point[0] / scale, point[1] / scale
                    if not self.isMaximized():
                        horizontal = -1 if x < 7 else 1 if x >= self.width() - 7 else 0
                        vertical = -1 if y < 7 else 1 if y >= self.height() - 7 else 0
                        hit = ((13, 12, 14), (10, 0, 11), (16, 15, 17))[vertical + 1][horizontal + 1]
                        if hit:
                            return True, hit
                    pos = QPoint(int(x), int(y))
                    if chrome is not None and chrome.geometry().contains(pos):
                        local = chrome.mapFrom(self, pos)
                        if chrome.maximize_contains(pos):
                            return True, 9  # HTMAXBUTTON shows the Windows 11 layout picker.
                        if not (chrome.menu.geometry().contains(local) or chrome.controls.geometry().contains(local)):
                            return True, 2  # HTCAPTION enables the OS drag-to-Snap gestures.
                    return True, 1  # HTCLIENT keeps the remaining Qt controls interactive.
        return super().nativeEvent(event_type,message)
    def action(self,menu,title,shortcut,callback,keywords=''):
        action=QAction(title,self)
        if shortcut:action.setShortcut(QKeySequence(shortcut))
        action.triggered.connect(lambda checked=False:callback());menu.addAction(action);self.addAction(action)
        self.commands.append((title,(shortcut or '')+' '+keywords,callback));return action
    def build_menus(self):
        def menu(title):
            item=MotionMenu(title,self,motion=self.motion)
            self.menuBar().addMenu(item);return item
        file=menu('Файл');edit=menu('Правка');code=menu('Код');run=menu('Запуск');view=menu('Вид');debug=menu('Отладка');help_=menu('Справка')
        context=self.action(code,'Контекстные действия…','Ctrl+.',lambda:self.code_actions().show_menu(),'context actions quick fix')
        context.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut);self.removeAction(context);self.tabs.addAction(context)
        self.action(code,'Быстрое исправление…',None,lambda:self.code_actions().show(),'quick fix исправить диагностика rename')
        self.action(code,'Вхождения в текущем файле…',None,lambda:self.code_actions().show(usages=True),'usages occurrences static вхождения')
        self.action(code,'Вставить шаблон…','Ctrl+Alt+J',self.show_snippets,'snippet template шаблоны')
        self.action(code,'Обернуть выделение в…',None,self.wrap_selection,'wrap snippet обернуть выделение шаблон')
        self.action(code,'Управление шаблонами…',None,self.show_snippets,'snippet import export user шаблоны импорт экспорт')
        for title,key,callback,words in [
            ('Новый файл','Ctrl+N',self.new_file,'new'),('Открыть файл…','Ctrl+O',self.open_file,'open'),('Открыть папку…','Ctrl+Shift+O',self.open_folder,'project'),
            ('Сохранить','Ctrl+S',self.save_current,'save'),('Сохранить как…','Ctrl+Shift+S',lambda:self.save_current(True),'save as'),('Сохранить всё','Ctrl+Alt+S',self.save_all,'save all'),
            ('Закрыть вкладку','Ctrl+W',lambda:self.close_tab(self.tabs.currentIndex()),'close'),
            ('Стартовый экран',None,self.show_welcome,'welcome home'),('Создать проект…',None,self.create_project,'new project'),
            ('Выход','Alt+F4',self.close,'exit')]:self.action(file,title,key,callback,words)
        for name,label in [('undo','Отменить'),('redo','Повторить'),('cut','Вырезать'),('copy','Копировать'),('paste','Вставить'),('selectAll','Выделить всё')]:
            self.action(edit,label,None,lambda n=name:self.edit_action(n))
        edit.addSeparator()
        self.action(edit,'Найти / заменить','Ctrl+F',self.show_find,'find replace');self.action(edit,'Заменить','Ctrl+H',lambda:self.show_find(True))
        self.action(edit,'Форматировать документ…','Ctrl+Alt+L',self.format_document,'format ruff black')
        self.action(edit,'Форматировать с Ruff…',None,lambda:self.format_document('ruff'))
        self.action(edit,'Форматировать с Black…',None,lambda:self.format_document('black'))
        self.action(edit,'Перейти к определению · F12',None,lambda:self.request_analysis(self.editor(),'goto') if self.editor() else None,'definition ctrl click')
        self.action(edit,'Символы файла…','Ctrl+Alt+O',lambda:self.request_analysis(self.editor(),'symbols') if self.editor() else None,'symbols functions classes')
        self.nav_back_action=self.action(edit,'Назад к предыдущему месту','Alt+Left',lambda:self.code_navigation.travel(True),'back navigation')
        self.nav_forward_action=self.action(edit,'Вперёд по истории переходов','Alt+Right',lambda:self.code_navigation.travel(False),'forward navigation')
        self.code_navigation.sync_actions()
        self.action(edit,'Перейти к строке','Ctrl+G',self.goto_line,'goto');self.action(edit,'Настройки','Ctrl+,',self.preferences,'settings theme')
        self.action(run,'Запустить файл','F5',self.run_file,'run')
        self.action(run,'Запустить с Insights…',None,self.record_execution,'live insights values')
        self.action(run,'Повторить последний Insights-запуск',None,self.repeat_insights,'repeat live insights')
        selection_action=self.action(run,'Выполнить выделение',None,self.run_selection,'selection Shift+Enter')
        selection_action.setShortcut(QKeySequence('Shift+Return'));selection_action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.removeAction(selection_action);self.tabs.addAction(selection_action)
        self.action(run,'Остановить выполнение','Shift+F5',self.stop_all,'stop');self.action(run,'Перезапустить консоль','F6',self.restart_kernel,'restart')
        self.action(run,'Выбрать интерпретатор…',None,self.choose_interpreter,'venv python');self.action(run,'Окружения Python…',None,self.show_environment_manager,'venv pip packages');self.action(run,'Аргументы запуска…',None,self.run_args)
        self.action(view,'Палитра команд','Ctrl+Shift+P',self.command_palette,'palette');self.action(view,'Перейти к файлу…','Ctrl+P',self.quick_open,'file search')
        self.action(view,'Панель проекта','Ctrl+B',lambda:self.toggle_dock('project'));self.action(view,'Консоль','Ctrl+J',lambda:self.toggle_dock('console'))
        self.action(view,'Терминал','Ctrl+`',self.show_terminal,'shell');self.action(view,'Git',None,lambda:self.show_git())
        self.action(view,'История Git…',None,self.show_history,'git history log')
        self.action(view,'Следующая вкладка','Ctrl+Tab',lambda:self.switch_tab(1));self.action(view,'Предыдущая вкладка','Ctrl+Shift+Tab',lambda:self.switch_tab(-1))
        for name,title in [('studio','По умолчанию'),('focus','Только код'),('debug','Отладка')]:self.action(view,'Раскладка: '+title,None,lambda n=name:self.apply_layout(n))
        self.action(view,'Сохранить раскладку…',None,self.save_layout);self.action(view,'Загрузить раскладку…',None,self.load_layout)
        for dock in self.docks.values():view.addAction(dock.toggleViewAction())
        self.action(debug,'Начать отладку','Ctrl+F5',self.start_debug,'debug');self.action(debug,'Точка останова','F9',self.toggle_current_breakpoint)
        self.action(debug,'Продолжить','F8',lambda:self.debug_control('continue'));self.action(debug,'Шаг с обходом','F10',lambda:self.debug_control('next'))
        self.action(debug,'Шаг внутрь','F11',lambda:self.debug_control('stepIn'));self.action(debug,'Шаг с выходом','Shift+F11',lambda:self.debug_control('stepOut'))
        self.action(debug,'Останавливаться на исключениях…',None,self.exception_options)
        self.action(debug,'Записать выполнение…',None,self.record_execution,'record trace history')
        self.action(debug,'Записать выделение…',None,lambda:self.record_execution(selection=True),'record selection')
        self.action(view,'История выполнения',None,self.show_execution_history,'time travel trace replay')
        self.action(view,'Визуализация алгоритма',None,self.show_algorithm_visualizer,'recorded collection stack changes')
        self.action(view,'Тесты проекта',None,self.show_test_explorer,'unittest pytest explorer')
        self.action(help_,'Установить обновление…',None,self.install_update)
        self.action(help_,'Вернуться к предыдущей версии…',None,self.rollback_update)
        self.action(help_,'Открыть папку журналов',None,self.open_logs)
        self.action(help_,'Справка ExpertIDLE','F1',self.show_help)
        self.action(help_,'Первоначальная настройка…',None,self.repeat_onboarding)
        self.action(help_,'О программе',None,self.about)
    def layout_menu(self):
        menu=QMenu(self)
        for key,title in [('studio','Студия'),('focus','Только код'),('debug','Отладка')]:
            action=menu.addAction(title);action.setCheckable(True);action.setChecked(self.data.get('layout')==key)
            action.triggered.connect(lambda checked=False,k=key:self.apply_layout(k))
        menu.addSeparator();menu.addAction('Сохранить раскладку…',self.save_layout);menu.addAction('Загрузить раскладку…',self.load_layout)
        menu.exec(self.layout_button.mapToGlobal(self.layout_button.rect().bottomLeft()))
    def build_status(self):
        self.state_label=SessionStatus(self.motion);self.statusBar().addWidget(self.state_label,1)
        self.cursor_label=QLabel('Стр 1 : 1');self.statusBar().addPermanentWidget(self.cursor_label)
        self.branch_status=Button('Git',glyph='git',small=True,motion=self.motion);self.branch_status.flat=True;self.branch_status.setToolTip('Контроль версий');self.branch_status.clicked.connect(self.show_git);self.branch_status.hide();self.statusBar().addPermanentWidget(self.branch_status)
        self.python_button=Button('Python',glyph='code',motion=self.motion,small=True);self.python_button.setToolTip(self.interpreter);self.python_button.clicked.connect(self.choose_interpreter);self.statusBar().addPermanentWidget(self.python_button)
        if self._missing_interpreter:
            self.python_button.setText('Python ⚠')
            self.python_button.setToolTip('Недоступен: '+self._missing_interpreter+'\nВременно выбран: '+self.interpreter)
            self.state_label.set_state('warning','Выбранный Python недоступен · выбери другой интерпретатор')
        self.dpi_label=QLabel('');self.statusBar().addPermanentWidget(self.dpi_label)

    def editors(self):return [self.tabs.widget(i) for i in range(self.tabs.count())]
    def editor(self):return self.tabs.currentWidget() if self.workspace_stack.currentWidget() is self.tabs else None
    def show_welcome(self):
        for editor in self.editors():editor.end_snippet()
        if self.welcome is None:
            from .welcome import Welcome
            self.welcome=Welcome(self);self.workspace_stack.addWidget(self.welcome)
        self.find_bar.hide();self.workspace_stack.setCurrentWidget(self.welcome);self.welcome.refresh()
        if self._code_actions is not None:self._code_actions.context_changed()
        self.set_context('ExpertIDLE   /   Стартовый экран','Стартовый экран ExpertIDLE');self.setWindowTitle('ExpertIDLE')
        self.welcome.actions['new'].setFocus()
    def show_editor(self):
        if not self.tabs.count():return
        self.workspace_stack.setCurrentWidget(self.tabs);self.active_changed()
        self.tabs.currentWidget().setFocus()
    def error(self,text):
        self._last_error=str(text);self.console.output.append(str(text)+'\n','stderr');self.statusBar().showMessage(str(text),9000)
        if hasattr(self,'notifications'):self.notifications.push(text,error=True)
    def message(self,text,*,notify=True):
        self.statusBar().showMessage(str(text),6000)
        if notify and hasattr(self,'notifications'):self.notifications.push(text)

    def add_document(self,model):
        bar=self.tabs.tabBar()
        animate=(self.isVisible() and not self._restoring and self.motion.strength()>0
                 and self.motion.enabled('tab_open'))
        previous=bar.capture_geometry() if animate else []
        self.workspace_stack.setCurrentWidget(self.tabs)
        editor=Editor(model,self.data,self.motion);editor.changed.connect(self.document_changed);editor.analysisRequested.connect(self.request_analysis)
        editor.minimap.overview.set_project(str(self.project))
        editor.context_menu_handler=lambda point,e=editor:self.code_actions().show_menu(standard=True,point=point)
        editor.context_selection_handler=lambda e=editor:self.selection_context(e)
        editor.selectionChanged.connect(lambda e=editor:self.selection_context(e))
        editor.completionOpened.connect(self.completion_context)
        editor.insightActivated.connect(lambda index,e=editor:self.open_insight(e,index))
        editor.navigationHistory.connect(self.code_navigation.travel)
        editor.cursorChanged.connect(self.cursor_changed);editor.breakpointClicked.connect(lambda line,condition,e=editor:self.toggle_breakpoint(e,line,condition))
        editor.breakpoints=self.breakpoints_for(model.file.path);editor.anchor_breakpoints();editor.breakpointsMoved.connect(self.breakpoints_moved)
        editor.minimap.layersChanged.connect(self.settings.save)
        self.tabs.addTab(editor,icon('code' if (model.file.path and model.file.path.suffix=='.py') else 'file',C['cyan']),model.title)
        self.tabs.tabBar().setTabData(self.tabs.indexOf(editor),model.identity)
        close=Button('',glyph='close',small=True,motion=self.motion);close.flat=True;close.setFixedSize(22,24);close.setMinimumHeight(24);close.setToolTip('Закрыть вкладку')
        close.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        close.clicked.connect(lambda checked=False,e=editor:self.close_tab(self.tabs.indexOf(e)))
        from PySide6.QtWidgets import QTabBar
        self.tabs.tabBar().setTabButton(self.tabs.indexOf(editor),QTabBar.ButtonPosition.RightSide,close)
        self.tabs.setCurrentWidget(editor);editor.setFocus();editor.setReadOnly(bool(self.debug));self.update_tab(editor)
        if animate:bar.begin_reflow(previous,'tab_open',model.identity)
        editor.analysis_timer.start();return editor
    def new_file(self):return self.add_document(Document(title=f'Без имени {sum(e.model.file.path is None for e in self.editors())+1}'))
    def snippet_store(self):
        if self._snippet_store is None:
            from ..snippets import SnippetStore
            self._snippet_store=SnippetStore(self.settings.directory)
        return self._snippet_store
    def code_actions(self):
        if self._code_actions is None:
            from .code_actions import CodeActions
            self._code_actions=CodeActions(self)
        return self._code_actions
    def selection_context(self,editor):
        if self._closing or self._restoring:return
        if self._code_actions is None and (self.editor() is not editor or not editor.textCursor().hasSelection() or editor.snippet_session is not None):return
        self.code_actions().selection_changed(editor)
    def completion_context(self):
        if self._code_actions is not None:self._code_actions.hide_bar();self._code_actions.selection_timer.stop()
    def snippet_python_key(self):
        from ..runtime import console_python
        return os.path.normcase(os.path.abspath(console_python(self.interpreter)))
    def snippet_python_version(self):return self._snippet_versions.get(self.snippet_python_key())
    def show_snippets(self):
        if self.snippet_dialog is not None:
            self.snippet_dialog.raise_();self.snippet_dialog.activateWindow();return
        from .snippets_dialog import SnippetLibrary
        self.snippet_dialog=SnippetLibrary(self)
        self.snippet_dialog.finished.connect(lambda *_:setattr(self,'snippet_dialog',None))
        self.snippet_dialog.show()
    def snippet_completions(self,editor):
        if editor.isReadOnly() or editor.textCursor().hasSelection():return []
        path=editor.model.file.path
        if path and path.suffix.lower() not in ('.py','.pyw'):return []
        cursor=editor.textCursor();text=cursor.block().text();position=cursor.positionInBlock()
        before=text[:python_offset(text,position)]
        if before.lstrip().startswith('#'):return []
        match=re.search(r'[\w-]*$',before);prefix=match[0]
        if match.start() and before[match.start()-1]=='.':return []
        version=self.snippet_python_version();result=[]
        for value in self.snippet_store().all():
            if not value['id'].startswith(prefix):continue
            enabled=version is not None and tuple(value['min_python'])<=version
            detail='snippet' if enabled else 'snippet · проверь версию Python в библиотеке'
            result.append({'name':value['id'],'type':'snippet','display_type':detail,'snippet':value,
                'enabled':enabled,'prefix_start':cursor.block().position()+qt_offset(text,match.start()),
                'prefix_end':cursor.position(),'revision':editor.revision})
        return result
    def wrap_selection(self):
        editor=self.editor()
        if editor is None or editor.isReadOnly() or not editor.textCursor().hasSelection():
            self.message('Сначала выдели код в редакторе.');return
        version=self.snippet_python_version()
        if version is None:self.show_snippets();return
        from ..snippets import builtins
        revision=editor.revision;cursor=editor.textCursor()
        def apply(value):
            if self.editor() is not editor or editor.revision!=revision or editor.isReadOnly():
                self.message('Выделение изменилось. Повтори команду для текущего кода.');return
            editor.setTextCursor(cursor)
            try:changed=editor.insert_snippet(value,wrap=True)
            except ValueError as exc:self.error(str(exc));return
            if not changed:self.message('Для безопасной обёртки выдели завершённые строки Python без многострочных строковых литералов (до 4096 символов).');return
            editor.setFocus()
        choices=[(value['title'],value['id'],lambda v=value:apply(v)) for value in builtins()
                 if value['id'] in ('if','for','while','with','try') and tuple(value['min_python'])<=version]
        palette=Palette(self,self.motion,'Обернуть выделение',choices)
        try:palette.exec()
        finally:palette.deleteLater()
    def snippet_choices(self):
        editor=self.editor()
        if editor is None or editor.isReadOnly():return [('Открыть библиотеку шаблонов','',self.show_snippets)]
        if editor.textCursor().hasSelection():return [('Обернуть выделение…','wrap',self.wrap_selection)]
        version=self.snippet_python_version()
        if version is None:return [('Проверить Python и выбрать шаблон…','version',self.show_snippets)]
        revision=editor.revision;position=editor.textCursor().position()
        def insert(value):
            if self.editor() is not editor or editor.revision!=revision or editor.textCursor().position()!=position or editor.isReadOnly():
                self.message('Редактор изменился. Повтори выбор шаблона.');return
            try:editor.insert_snippet(value)
            except ValueError as exc:self.error(str(exc));return
            editor.setFocus()
        return [(value['title'],value['id'],lambda v=value:insert(v)) for value in self.snippet_store().all()
                if tuple(value['min_python'])<=version]
    def open_file(self):
        path,_=QFileDialog.getOpenFileName(self,'Открыть файл',str(self.project),'Python / текст (*.py *.pyw *.txt *.md *.json *.toml *.yaml *.yml);;Все файлы (*)')
        if path:self.open_path(path)
    def open_path(self,path):
        path=Path(path).expanduser().resolve()
        if path.is_dir():self.set_project(path);return None
        for editor in self.editors():
            if editor.model.file.path==path:
                self.workspace_stack.setCurrentWidget(self.tabs);self.tabs.setCurrentWidget(editor);self.active_changed();editor.setFocus();return editor
        try:return self.add_document(Document.load(path))
        except (OSError,ValueError,UnicodeError,SyntaxError) as exc:self.error(f'{path.name}: {exc}');return None
    def open_project_path(self,path):
        candidate=Path(path).expanduser()
        try:target=candidate.resolve()
        except (OSError,RuntimeError) as exc:self.error(f'{candidate.name}: {exc}');return None
        if not target.is_relative_to(self.project):
            self.error(f'{candidate.name}: нельзя открыть файл за пределами проекта.');return None
        return self.open_path(target)
    def open_location(self,path,line):
        if path.startswith('<'):return
        editor=self.open_path(path)
        if editor:editor.go_to(line)
    def save_editor(self,editor,save_as=False):
        if not editor:return True
        if editor.snippet_session is not None:editor.snippet_session.flush()
        target=None
        if not editor.model.file.path or save_as:
            path,_=QFileDialog.getSaveFileName(self,'Сохранить файл',str(editor.model.file.path or self.project/(editor.model.title.split(' · ')[0]+'.py' if '.' not in editor.model.title else editor.model.title)), 'Python (*.py);;Все файлы (*)')
            if not path:return False
            target=Path(path)
            if any(e is not editor and e.model.file.path==target.resolve() for e in self.editors()):self.error('Этот путь уже открыт в другой вкладке.');return False
        try:editor.model.save(target)
        except FileChangedError:
            if QMessageBox.warning(self,'Файл изменился','Другая программа изменила файл на диске. Заменить его содержимым из редактора?',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)!=QMessageBox.StandardButton.Yes:return False
            try:editor.model.save(target,force=True)
            except (OSError,UnicodeError,ValueError,SyntaxError) as exc:self.error(exc);return False
        except (OSError,UnicodeError,ValueError,SyntaxError) as exc:self.error(exc);return False
        editor.document().setModified(False);self.update_tab(editor);self.snapshot();self.active_changed()
        from .interactions import feedback
        feedback(editor,'save');return True
    def save_current(self,save_as=False):return self.save_editor(self.editor(),save_as)
    def save_all(self):
        for editor in self.editors():
            if (editor.model.dirty or editor.model.file.path is None) and not self.save_editor(editor):return False
        return True
    def close_tab(self,index):
        if self.workspace_stack.currentWidget() is not self.tabs:
            self.show_editor();return
        if not 0<=index<self.tabs.count():return
        editor=self.tabs.widget(index)
        if editor.model.pinned:self.message('Вкладка закреплена. Сначала открепите её в контекстном меню.');return
        if editor.model.dirty:
            answer=QMessageBox.question(self,'Несохранённый код',f'Сохранить «{editor.model.title}»?',QMessageBox.StandardButton.Save|QMessageBox.StandardButton.Discard|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Save)
            if answer==QMessageBox.StandardButton.Cancel:return
            if answer==QMessageBox.StandardButton.Save and not self.save_editor(editor):return
        editor.end_snippet()
        if self._trace_history is not None:self._trace_history.editor_closed(editor)
        index=self.tabs.indexOf(editor)
        if index<0:return
        bar=self.tabs.tabBar();previous=bar.capture_geometry()
        dismissal=bar.dismiss_tab(self.workspace_stack,index,previous)
        stack=self.workspace_stack
        updates=stack.updatesEnabled()
        stack.setUpdatesEnabled(False)
        self._removing_tab=True
        try:
            self.tabs.removeTab(index)
            editor.deleteLater()
            if self.tabs.count()==0:self.show_welcome()
            else:bar.begin_reflow(previous,'tab_close')
            if dismissal is not None:dismissal.start()
        finally:
            self._removing_tab=False
            stack.setUpdatesEnabled(updates)
        self.snapshot()
    def update_tab(self,editor):
        index=self.tabs.indexOf(editor)
        if index<0:return
        prefix='● ' if editor.model.dirty else '◇ ' if editor.model.pinned else ''
        self.tabs.setTabText(index,prefix+editor.model.title)
        self.tabs.setTabToolTip(index,str(editor.model.file.path or editor.model.recovery_origin or 'Несохранённый буфер'))
    def document_changed(self,editor):
        if self._trace_history is not None:self._trace_history.document_changed(editor)
        if self._code_actions is not None:self._code_actions.document_changed(editor)
        self.update_tab(editor)
        if hasattr(self,'find_bar'):self.find_bar.document_changed(editor)
        if editor is self.editor():self.gutter_timer.start()
        if hasattr(self,'session'):self.session.debounce.start()
    def active_changed(self,*_):
        editor=self.editor()
        if self._code_actions is not None:self._code_actions.context_changed()
        for other in self.editors():
            if other is not editor:other.end_snippet()
        if not editor:return
        path=editor.model.file.path
        try:display=str(path.relative_to(self.project)) if path else editor.model.title
        except ValueError:display=path.name
        self.set_context(self.project.name+'   /   '+display.replace('\\','  /  ').replace('/','  /  '),str(path or editor.model.title))
        self.setWindowTitle(f'{editor.model.title} — ExpertIDLE')
        self.cursor_changed();self.update_problems();self.gutter_timer.start()
        if hasattr(self,'find_bar'):self.find_bar.active_changed()
        if hasattr(self,'pane_motion') and not self._removing_tab:self.pane_motion.editor_changed(editor)
    def set_context(self,text,tip):
        if self.breadcrumb.text()!=text:
            self.breadcrumb.setText(text)
            if not self._restoring and not self._removing_tab:self.context_band.play()
        self.breadcrumb.setToolTip(tip)
    def cursor_changed(self):
        editor=self.editor()
        if editor and hasattr(self,'cursor_label'):
            line,col=editor.line_column()
            eol={'\n':'LF','\r\n':'CRLF','\r':'CR'}.get(editor.model.file.newline,'LF')
            indent=self.data.get('indent_width',4)
            self.cursor_label.setText(f'Стр {line}, стлб {col+1}   ·   {editor.model.file.encoding.upper()}   ·   {eol}   ·   Отступ: {indent}')
            self.cursor_label.setToolTip('Позиция курсора · кодировка · окончания строк · ширина отступа')
            if hasattr(self,'find_bar') and self.find_bar.isVisible() and not self.find_bar.pending:self.find_bar.update_count()
    def tab_menu(self,pos):
        index=self.tabs.tabBar().tabAt(pos)
        if index<0:return
        editor=self.tabs.widget(index);menu=QMenu(self);pin=menu.addAction('Открепить' if editor.model.pinned else 'Закрепить');close=menu.addAction('Закрыть')
        action=menu.exec(self.tabs.tabBar().mapToGlobal(pos))
        if action is pin:
            editor.model.pinned=not editor.model.pinned;self.update_tab(editor)
            if editor.model.pinned:self.tabs.tabBar().moveTab(index,sum(e.model.pinned for e in self.editors() if e is not editor))
            self.snapshot()
        elif action is close:self.close_tab(index)
    def switch_tab(self,delta):
        if self.tabs.count():self.tabs.setCurrentIndex((self.tabs.currentIndex()+delta)%self.tabs.count())

    def open_folder(self):
        path=QFileDialog.getExistingDirectory(self,'Папка проекта',str(self.project))
        if path:self.set_project(path)
    def create_project(self):
        base=QFileDialog.getExistingDirectory(self,'Где создать проект?',str(self.project.parent))
        if not base:return
        name,ok=QInputDialog.getText(self,'Новый проект','Имя папки проекта:')
        if not ok:return
        name=name.strip()
        if not name or name in ('.','..') or any(c in name for c in '/\\\0:'):
            self.error('Укажи имя одной папки без разделителей пути.');return
        path=Path(base)/name
        try:path.mkdir()
        except OSError as exc:self.error('Не удалось создать проект: '+str(exc));return
        self.set_project(path)
        if not self.editors():self.new_file()
    def set_project(self,path,save=True):
        project=Path(path).resolve()
        self.gutter_timer.stop();self._git_generation+=1;self._git_trusted=False;self._gutter_inflight.clear();self._gutter_resubmit=False
        if self._trace_history is not None:self._trace_history.clear()
        self.project=project
        if self._test_explorer is not None:self._test_explorer.project_changed()
        if self._environment_manager is not None:self._environment_manager.project_changed()
        self.data['project']=str(self.project)
        self.file_model.setRootPath(str(self.project));self.file_tree.setRootIndex(self.file_model.index(str(self.project)));self.project_label.setText(self.project.name)
        self.terminal.cwd=self.project;self.file_index=[];self._scan_generation+=1;generation=self._scan_generation;project=self.project
        if self.history_dialog is not None:self.history_dialog.close();self.history_dialog=None
        self.git_root=None;self.branch_status.hide();self.git_files.clear();self.diff.clear();self.branch_label.setText('Git: требуется разрешение')
        for editor in self.editors():editor.minimap.overview.set_project(str(self.project));editor.set_git_markers({})
        def scan():
            try:paths,limited=scan_project(project,cancelled=lambda:generation!=self._scan_generation);self.scanFinished.emit((generation,paths,limited))
            except (OSError,RuntimeError):pass
        threading.Thread(target=scan,daemon=True).start()
        if save:
            from ..recent_projects import record
            self.data['recent_projects']=record(self.data['recent_projects'],str(self.project));self.settings.save()
            if self.welcome is not None and self.workspace_stack.currentWidget() is self.welcome:self.welcome.refresh()
    def scanned(self,result):
        generation,paths,limited=result
        if generation==self._scan_generation:self.file_index=paths
    def command_palette(self):
        modes={
            'Команды':self.commands,
            'Шаблоны':self.snippet_choices,
            'Файлы':lambda:[(str(path.relative_to(self.project)),str(path),lambda p=path:self.open_path(p)) for path in self.file_index],
            'Настройки':[(title,'',lambda p=page:self.preferences(p)) for title,page in
                [('Внешний вид: фирменная тема, границы и тени','appearance'),
                 ('Редактор: шрифт, отступы и миникарта','editor'),
                 ('Анимации: скорость и уменьшение движения','motion')]]
        }
        palette=Palette(self,self.motion,'Палитра команд',self.commands,modes=modes)
        try:palette.exec()
        finally:palette.deleteLater()
    def quick_open(self):
        choices=[(str(path.relative_to(self.project)),'',lambda p=path:self.open_path(p)) for path in self.file_index]
        if not choices:self.message('Индекс пуст или ещё строится. Открыть любой файл: Ctrl+O.');return
        palette=Palette(self,self.motion,'Файлы проекта',choices)
        try:palette.exec()
        finally:palette.deleteLater()
    def show_find(self,replace=False):self.find_bar.open(replace)
    def find_next(self,backwards=False):self.find_bar.navigate(backwards)
    def replace_one(self):self.find_bar.replace_current()
    def replace_all(self):self.find_bar.replace_all()
    def show_history(self):
        if not self.ensure_git_trusted():return
        from .review import HistoryDialog
        if self.history_dialog is not None:self.history_dialog.close()
        self.history_dialog=HistoryDialog(self)
        self.history_dialog.show();self.history_dialog.load()
    def format_document(self, tool='auto'):
        editor=self.editor()
        if not editor or editor.isReadOnly():self.message('Документ доступен только для чтения.');return
        if editor.model.file.path and editor.model.file.path.suffix.lower() not in ('.py','.pyw','.pyi'):
            self.message('Форматирование доступно для файлов Python.');return
        if self.format_pending is not None:self.message('Форматирование уже выполняется.');return
        try:
            self.format_pending=self.workbench.submit('format',source=editor.toPlainText(),interpreter=self.interpreter,
                filename=str(editor.model.file.path or self.project/'untitled.py'),tool=tool,editor=editor.model.identity,revision=editor.revision)
        except RuntimeError as exc:self.error(exc);return
        self.message('Подготовка предпросмотра форматирования…')
    def receive_workbench(self,result):
        if result['action'] in ('search','replace'):
            self.find_bar.receive(result);return
        if result['action']!='format' or result.get('id')!=self.format_pending:return
        self.format_pending=None
        editor=next((e for e in self.editors() if e.model.identity==result.get('editor')),None)
        if editor is None or editor.revision!=result.get('revision'):
            self.message('Документ изменился. Повторите форматирование для текущего текста.');return
        if result.get('error'):self.error(result['error']);return
        if not result.get('changed'):self.message('Форматирование не требуется.');return
        from .review import FormatPreview
        dialog=FormatPreview(self,editor,result);self.format_dialog=dialog;dialog.show()
    def goto_line(self):
        editor=self.editor()
        if editor:
            line,ok=QInputDialog.getInt(self,'Перейти к строке','Строка:',editor.line_column()[0],1,editor.blockCount())
            if ok:editor.go_to(line)
    def request_analysis(self,editor,action):
        if self._closing or editor not in self.editors():return
        if action in ('goto','symbols'):self.code_navigation.request(editor,action);return
        if action=='complete':
            snippets=self.snippet_completions(editor)
            if snippets:editor.completion.show_items(snippets)
        line,column=editor.line_column()
        self.analysis.request(action,editor.toPlainText(),editor=editor.model.identity,revision=editor.revision,
            cursor=editor.textCursor().position(),path=str(editor.model.file.path) if editor.model.file.path else None,
            project=str(self.project),line=line,column=column)
    def receive_analysis(self,response):
        if response.get('action') in ('goto','symbols'):self.code_navigation.receive(response);return
        editor=next((e for e in self.editors() if e.model.identity==response.get('editor')),None)
        if not editor or editor.revision!=response.get('revision'):return
        if response.get('action') in ('complete','signatures') and (self.editor() is not editor or response.get('cursor')!=editor.textCursor().position()):return
        if response.get('error'):
            if response['action']=='complete':
                snippets=self.snippet_completions(editor)
                if self.editor() is editor and snippets:editor.completion.show_items(snippets)
            if response['action']!='diagnose':self.error(response['error'])
            return
        if response['action']=='diagnose':editor.set_analysis(response);self.update_problems()
        elif self.editor() is editor and response.get('cursor')==editor.textCursor().position():
            if response['action']=='complete':editor.completion.show_items(response.get('items',[])+self.snippet_completions(editor))
            elif response['action']=='signatures':
                from PySide6.QtWidgets import QToolTip
                text='\n'.join(item['text'] for item in response.get('items',[]))
                if text:QToolTip.showText(editor.viewport().mapToGlobal(editor.cursorRect().bottomRight()),text,editor)
            elif response['action']=='goto':
                items=[item for item in response.get('items',[]) if item.get('path') and item.get('line')]
                if items:self.open_location(items[0]['path'],items[0]['line'])
                else:self.message('Определение не найдено в доступном исходном коде.')
    def update_problems(self):
        if not hasattr(self,'problems'):return
        self.problems.clear()
        for editor in self.editors():
            for issue in editor.diagnostics:
                item=QTreeWidgetItem([issue['severity'],f"{editor.model.title}:{issue['line']}",issue['message']]);item.setData(0,Qt.ItemDataRole.UserRole,(editor.model.identity,issue['line'],issue.get('column',0)))
                item.setForeground(0,QColor(C['pink'] if issue['severity']=='error' else C['amber']));self.problems.addTopLevelItem(item)
    def problem_open(self,item,*_):
        identity,line,column=item.data(0,Qt.ItemDataRole.UserRole);editor=next((e for e in self.editors() if e.model.identity==identity),None)
        if editor:self.tabs.setCurrentWidget(editor);editor.go_to(line,column)

    @property
    def recovery(self):
        return self.session.recovery

    @property
    def snapshots(self):
        return self.session.snapshots

    def snapshot(self, *, clean_exit=False):
        if not (self._restoring or self._closing or getattr(self, '_exit_prepared', False)):
            self.session.capture(clean_exit=clean_exit)

    def restore_session(self):
        self.session.restore()

    def choose_interpreter(self):
        path,_=QFileDialog.getOpenFileName(self,'Выбрать python.exe / интерпретатор venv',str(Path(self.interpreter).parent),'Python (python*.exe python python3 python3.*);;Все файлы (*)')
        if path:
            if self.snippet_dialog is not None:self.snippet_dialog.reject()
            self.set_interpreter(path)
    def set_interpreter(self,path):
        path=str(Path(path).resolve())
        if not Path(path).is_file():raise ValueError('Интерпретатор недоступен: '+path)
        if self.snippet_dialog is not None:self.snippet_dialog.reject()
        self.stop_all();self.interpreter=path;self.data['interpreter']=path;self._missing_interpreter=None
        self.python_button.setText('Python');self.python_button.setToolTip(path);self.settings.save();self.message('Выбран '+path)
    def run_args(self):
        text,ok=QInputDialog.getMultiLineText(self,'Аргументы запуска','Один аргумент на строку. Кавычки не нужны.','\n'.join(self.data['run_arguments']))
        if ok:self.data['run_arguments']=text.splitlines();self.settings.save()
    def restart_kernel(self):
        self.stop_debug();self.pending_run=None;self.pending_console=None;self.variables.clear();self.pending_inspection.clear()
        try:self.kernel.start(self.interpreter,self.project)
        except (OSError,RuntimeError) as exc:self.error(exc)
        self.show_dock('console')
    def run_file(self):
        if self._trace_history is not None and self._trace_history.running:
            self.error('Останови запись выполнения перед обычным запуском.');return
        editor=self.editor()
        if not editor or not self.save_editor(editor):return
        self.stop_debug();self.pending_console=None;self.pending_run={'op':'run','path':str(editor.model.file.path),'args':self.data['run_arguments']}
        self.variables.clear();self.pending_inspection.clear();self.show_dock('console')
        self.console.output.append('\n▶ '+editor.model.title+'\n','info')
        try:self.kernel.start(self.interpreter,editor.model.file.path.parent)
        except (OSError,RuntimeError) as exc:self.pending_run=None;self.error(exc)
    def run_selection(self):
        editor=self.editor()
        if not editor or not editor.textCursor().hasSelection():self.message('Выделите код для выполнения.');return
        c=editor.textCursor();line=editor.document().findBlock(c.selectionStart()).blockNumber()+1
        source=selection_source(c.selectedText().replace('\u2029','\n'),line)
        self.execute_command({'op':'exec','source':source});self.show_dock('console')
    def execute_command(self,command):
        if self._trace_history is not None and self._trace_history.running:
            self.error('Останови запись выполнения перед запуском консоли.');return
        if self.debug:self.error('Заверши отладку перед запуском обычной консоли.');return
        if self.kernel.state=='ready':
            try:self.kernel.send(command)
            except (OSError,RuntimeError) as exc:self.error(exc)
        elif self.kernel.state=='offline':
            self.pending_console=command
            try:self.kernel.start(self.interpreter,self.project)
            except (OSError,RuntimeError) as exc:self.pending_console=None;self.error(exc)
        else:self.message('Python занят. Дождись завершения или останови процесс.')
    def console_submit(self,text):
        if self.debug and self.debug.terminal:
            try:self.debug.terminal.write(text+('\r' if self.debug.terminal.backend!='pipes' else '\n'))
            except (OSError,RuntimeError) as exc:self.error(exc)
        elif self.kernel.state=='input':
            try:self.kernel.write_input(text);self.console.output.append(text+'\n','echo')
            except (OSError,RuntimeError) as exc:self.error(exc)
        else:
            if self.kernel.state not in ('ready','offline'):return
            self.console.input.history_model.add(text);self.console.echo(text);self.console.schedule_save()
            if text.strip():self.execute_command({'op':'cell','source':text})
    def console_eof(self):
        if self.debug and self.debug.terminal:self.debug.terminal.write('\x04')
        elif self.kernel.state=='input':self.kernel.send_eof()
        elif self.kernel.state in ('ready','offline'):self.kernel.stop();self.message('Сеанс Python завершён.')
    def console_interrupt(self):
        if self.debug and self.debug.terminal:
            self.debug.terminal.interrupt();return
        if self.kernel.state in ('ready','offline'):
            self.console.input.clear();self.console.output.append('KeyboardInterrupt\n','stderr');return
        if self.kernel.state=='input':self.console.input.clear()
        try:
            if self.kernel.interrupt():self.message('Отправлено прерывание. Shift+F5 принудительно завершает процесс.')
        except (OSError,RuntimeError) as exc:self.error(exc)
    def console_assist(self,source,cursor,action):
        if self.kernel.state=='ready':
            try:self.kernel.send({'op':'assist','source':source,'cursor':cursor,'request':uuid.uuid4().hex})
            except (OSError,RuntimeError) as exc:self.error(exc)
        elif self.kernel.state=='offline':
            from ..shell_assist import complete,calltip
            self.console.input.receive_assist({'source':source,'cursor':cursor,'items':complete(source,cursor,{}),'tip':calltip(source,cursor,{})})
    def stop_all(self):
        if self._trace_history is not None:self._trace_history.cancel()
        if self._test_explorer is not None:self._test_explorer.cancel()
        if self._environment_manager is not None:self._environment_manager.stop()
        self.pending_run=self.pending_console=None;self.kernel.stop();self.stop_debug();self.variables.clear();self.pending_inspection.clear();self.message('Выполнение остановлено.', notify=False)
    def refresh_variables(self):
        if self.kernel.state=='ready':
            try:self.kernel.send({'op':'namespace'})
            except (OSError,RuntimeError) as exc:self.error(exc)
    def expand_variable(self,item,data):
        if self.kernel.state!='ready':return
        request=uuid.uuid4().hex;self.pending_inspection[request]=item
        try:self.kernel.send({'op':'inspect','handle':data.get('handle'),'offset':data.get('offset',0),'request':request})
        except (OSError,RuntimeError) as exc:self.pending_inspection.pop(request,None);self.error(exc)
    def edit_variable(self,item,data):
        name=data.get('name','')
        if not name.isidentifier() or data.get('parent_ref') or self.kernel.state!='ready':return
        text,ok=QInputDialog.getText(self,'Изменить переменную',f'{name} = выражение Python. Будет выполнено в процессе программы.')
        if ok:self.execute_command({'op':'exec','source':name+' = '+text})

    def breakpoints_for(self,path):
        if not path:return {}
        data=self.data['breakpoints'].get(str(path),{})
        return {int(n):dict(value) for n,value in data.items() if str(n).isdigit() and isinstance(value,dict)}
    def breakpoints_moved(self,editor):
        if editor.model.file.path:
            self.data['breakpoints'][str(editor.model.file.path)]={str(n):v for n,v in editor.breakpoints.items()}
            self.settings.save()
    def toggle_current_breakpoint(self):
        editor=self.editor()
        if editor:self.toggle_breakpoint(editor,editor.line_column()[0],False)
    def toggle_breakpoint(self,editor,line,condition=False):
        if not editor.model.file.path:
            if not self.save_editor(editor):return
        if condition:
            old=editor.breakpoints.get(line,{})
            text,ok=QInputDialog.getText(self,'Условная точка останова','Условие Python (пусто = всегда):',text=old.get('condition',''))
            if not ok:return
            hit,ok=QInputDialog.getText(self,'Число срабатываний','Например: 3 или > 5. Пусто = любое.',text=old.get('hitCondition',''))
            if not ok:return
            editor.breakpoints[line]={'condition':text,'hitCondition':hit,'verified':False}
        elif line in editor.breakpoints:del editor.breakpoints[line]
        else:editor.breakpoints[line]={'condition':'','hitCondition':'','verified':False}
        editor.anchor_breakpoints();self.data['breakpoints'][str(editor.model.file.path)]={str(n):v for n,v in editor.breakpoints.items()}
        self.settings.save();editor.gutter.update()
        if self.debug:self.send_breakpoints(editor.model.file.path)
    def dap(self,command,args=None,context=None):
        if not self.debug:return None
        try:
            seq=self.debug.request(command,args);self.dap_pending[seq]=(command,context);return seq
        except (OSError,RuntimeError) as exc:self.error(exc);return None
    def execution_history(self):
        if self._trace_history is None:
            from .trace_history import TraceHistory
            self._trace_history=TraceHistory(self)
        return self._trace_history
    def record_execution(self,*,selection=False):self.execution_history().prepare(selection=selection)
    def repeat_insights(self):self.execution_history().repeat()
    def open_insight(self,editor,index):
        if self._trace_history is not None:self._trace_history.open_insight(editor,index)
    def show_execution_history(self):self.execution_history().show()
    def algorithm_visualizer(self):
        if self._algorithm_visualizer is None:
            from .algorithm_visualizer import AlgorithmVisualizer
            controller=self.execution_history();self._algorithm_visualizer=AlgorithmVisualizer(controller)
            dock=self.dock('visualizer','Визуализация',self._algorithm_visualizer,Qt.DockWidgetArea.RightDockWidgetArea)
            self.tabifyDockWidget(self.docks['variables'],dock);dock.hide()
            if controller.view is not None:
                controller_value=controller.view;self._algorithm_visualizer.set_snapshot(controller.run_id,controller_value['index'],controller_value['event'],controller_value['stack'])
        return self._algorithm_visualizer
    def show_algorithm_visualizer(self):
        panel=self.algorithm_visualizer();dock=self.docks['visualizer'];dock.show();dock.raise_();panel.setFocus()
    def test_explorer(self):
        if self._test_explorer is None:
            from .test_explorer import TestExplorer
            self._test_explorer=TestExplorer(self)
        return self._test_explorer
    def show_test_explorer(self):self.test_explorer().show()
    def environment_manager(self):
        if self._environment_manager is None:
            from .environment_manager import EnvironmentManager
            self._environment_manager=EnvironmentManager(self)
        return self._environment_manager
    def show_environment_manager(self):self.environment_manager().show()
    def start_debug(self):
        if self._trace_history is not None and self._trace_history.running:
            self.error('Останови запись выполнения перед запуском DAP-отладчика.');return
        editor=self.editor()
        if not editor or not self.save_editor(editor):return
        self.stop_all();self.console.set_state('input');self.debug=DAPClient();self.debug_init=False;self.debug_started=False
        self.debug_launch_data=(editor.model.file.path,self.interpreter,editor.model.file.path.parent,list(self.data['run_arguments']))
        self.show_dock('debug');self.show_dock('console');self.debug_status.setText('Подключение debugpy…')
        for e in self.editors():e.setReadOnly(True)
        try:self.debug.start()
        except (OSError,RuntimeError) as exc:self.error(exc);self.stop_debug()
    def send_breakpoints(self,path):
        values=self.breakpoints_for(path);breakpoints=[]
        for line,value in sorted(values.items()):
            entry={'line':line}
            for key in ('condition','hitCondition','logMessage'):
                if value.get(key):entry[key]=value[key]
            breakpoints.append(entry)
        self.dap('setBreakpoints',{'source':{'path':str(path)},'breakpoints':breakpoints,'sourceModified':False},str(path))
    def debug_control(self,command):
        if self.debug and command=='pause' and not self.debug_thread:
            self.dap('threads',context='pause');return
        if self.debug and self.debug_thread:
            self.dap(command,{'threadId':self.debug_thread})
            if command!='pause':
                self.debug_frame=None;self.debug_status.setText('Выполняется…')
                for e in self.editors():e.execution_line=0;e.update_selections();e.gutter.update()
    def stop_debug(self):
        if self.debug:self.debug.close();self.debug=None
        self.debug_thread=self.debug_frame=None;self.dap_pending.clear();self.debug_started=False
        if hasattr(self,'debug_status'):self.debug_status.setText('Не запущен')
        if hasattr(self,'console'):self.console.set_state(self.kernel.state)
        for e in self.editors():e.setReadOnly(False);e.execution_line=0;e.update_selections();e.gutter.update()
    def receive_debug(self,message):
        kind=message.get('type')
        if kind in ('transport_error','transport_closed'):
            self.error(message.get('message','Соединение с отладчиком закрыто.'));self.stop_debug();return
        if kind=='adapter_log':
            if message.get('text'):self.console.output.append(message['text'],'echo')
            return
        if kind=='event':
            event=message.get('event');body=message.get('body',{})
            if event=='initialized':
                for path in self.data['breakpoints']:self.send_breakpoints(Path(path))
                self.dap('setExceptionBreakpoints',{'filters':[] if self.data['exception_break']=='none' else [self.data['exception_break']]})
                self.dap('configurationDone');self.debug_started=True
            elif event=='stopped':
                self.debug_thread=body.get('threadId');self.debug_status.setText('Пауза: '+body.get('reason','остановка'));self.show_dock('debug')
                if self.debug_thread:self.dap('stackTrace',{'threadId':self.debug_thread,'startFrame':0,'levels':100})
            elif event=='thread' and body.get('reason')=='started' and not self.debug_thread:self.debug_thread=body.get('threadId')
            elif event=='continued':self.debug_status.setText('Выполняется…')
            elif event=='output':self.console.output.append(body.get('output',''),'stderr' if body.get('category')=='stderr' else 'stdout')
            elif event in ('terminated','exited'):
                self.console.output.append('\n[Отладка завершена]\n','info');self.stop_debug()
            return
        if kind!='response':return
        command=message.get('command');context=self.dap_pending.pop(message.get('request_seq'),(command,None))[1]
        if not message.get('success',False):
            self.error('Отладчик: '+message.get('message','ошибка '+str(command)))
            if command in ('initialize','launch','configurationDone'):self.stop_debug()
            return
        body=message.get('body',{})
        if command=='initialize' and self.debug:
            self.debug.capabilities=body
            path,interpreter,cwd,args=self.debug_launch_data
            try:self.debug.launch(path,interpreter,cwd,args,stop_on_entry=not bool(self.breakpoints_for(path)))
            except (OSError,RuntimeError) as exc:self.error(exc)
        elif command=='setBreakpoints':
            editor=next((e for e in self.editors() if str(e.model.file.path)==context),None)
            if editor:
                for local,remote in zip(sorted(editor.breakpoints),body.get('breakpoints',[])):editor.breakpoints[local]['verified']=remote.get('verified',False)
                editor.gutter.update()
        elif command=='threads' and context=='pause':
            threads=body.get('threads',[])
            if threads:self.debug_thread=threads[0]['id'];self.dap('pause',{'threadId':self.debug_thread})
        elif command=='stackTrace':
            self.stack.clear()
            for frame in body.get('stackFrames',[]):
                item=QListWidgetItem(f"{frame.get('name','?')}  •  {Path(frame.get('source',{}).get('path','?')).name}:{frame.get('line',0)}");item.setData(Qt.ItemDataRole.UserRole,frame);self.stack.addItem(item)
            if self.stack.count():self.stack.setCurrentRow(0);self.select_frame(self.stack.item(0))
        elif command=='scopes':
            if context!=self.debug_frame:return
            self.debug_vars.set_items([{'name':scope['name'],'value':'','type':'scope','variablesReference':scope['variablesReference']} for scope in body.get('scopes',[])])
            if self.debug_vars.topLevelItemCount():self.debug_vars.topLevelItem(0).setExpanded(True)
        elif command=='variables' and context:self.debug_vars.fill(context,body)
        elif command=='evaluate':
            if isinstance(context,tuple) and context[0]=='watch':
                item=context[1]
                try:
                    if item.treeWidget() is self.watches:item.setText(1,body.get('result',''))
                except RuntimeError:pass
            else:self.console.output.append(body.get('result','')+'\n','info')
        elif command=='setVariable':
            if self.debug_frame:self.dap('scopes',{'frameId':self.debug_frame},self.debug_frame)
    def select_frame(self,item):
        frame=item.data(Qt.ItemDataRole.UserRole);self.debug_frame=frame['id'];path=frame.get('source',{}).get('path')
        for editor in self.editors():editor.execution_line=0;editor.update_selections();editor.gutter.update()
        if path:
            editor=self.open_path(path)
            if editor:editor.execution_line=frame.get('line',1);editor.go_to(editor.execution_line);editor.update_selections();editor.gutter.update();editor.debug_trail.go(force=True)
        self.dap('scopes',{'frameId':frame['id']},frame['id']);self.refresh_watches()
    def expand_debug_variable(self,item,data):self.dap('variables',{'variablesReference':data['variablesReference'],'start':0,'count':100},item)
    def edit_debug_variable(self,item,data):
        if not data.get('parent_ref') or not self.debug_frame:return
        value,ok=QInputDialog.getText(self,'Изменить значение','Выражение Python. Может выполнять код:',text=data.get('value',''))
        if ok:self.dap('setVariable',{'variablesReference':data['parent_ref'],'name':data['name'],'value':value})
    def add_watch(self):
        text=self.watch_input.text().strip()
        if text and text not in self.data['watches']:self.data['watches'].append(text);self.settings.save()
        self.watch_input.clear();self.refresh_watches()
    def refresh_watches(self):
        self.watches.clear()
        for expression in self.data['watches']:
            item=QTreeWidgetItem([expression,'Пауза отладчика требуется']);self.watches.addTopLevelItem(item)
            if self.debug_frame:self.dap('evaluate',{'expression':expression,'frameId':self.debug_frame,'context':'watch'},('watch',item))
    def watch_menu(self,pos):
        item=self.watches.itemAt(pos)
        if not item:return
        menu=QMenu(self);remove=menu.addAction('Удалить наблюдение')
        if menu.exec(self.watches.mapToGlobal(pos)) is remove:
            self.data['watches']=[x for x in self.data['watches'] if x!=item.text(0)];self.settings.save();self.refresh_watches()
    def debug_evaluate(self):
        if not self.debug_frame:self.message('Выражения доступны на паузе отладчика.');return
        text=self.eval_input.text();self.eval_input.clear();self.dap('evaluate',{'expression':text,'frameId':self.debug_frame,'context':'repl'})
    def exception_options(self):
        values=['uncaught','raised','none'];value,ok=QInputDialog.getItem(self,'Исключения','uncaught: необработанные; raised: все; none: не останавливаться',values,values.index(self.data['exception_break']) if self.data['exception_break'] in values else 0,False)
        if ok:
            self.data['exception_break']=value;self.settings.save()
            if self.debug:self.dap('setExceptionBreakpoints',{'filters':[] if value=='none' else [value]})

    def refresh_git_gutter(self):
        editor=self.editor()
        if not editor or not editor.model.file.path or not self.data.get('git_gutter',True):return
        identity=editor.model.identity
        if identity in self._gutter_inflight:self._gutter_resubmit=True;return
        request=self.submit_git('gutter',prompt=False,path=str(editor.model.file.path),source=editor.toPlainText(),
                                encoding=editor.model.file.encoding,revision=editor.revision,identity=identity)
        if request is not None:self._gutter_inflight.add(identity)
    def ensure_git_trusted(self):
        if self._git_trusted:return True
        answer=QMessageBox.question(self,'Разрешить Git для проекта?',
            'Git прочитает метаданные проекта с правами текущего пользователя. '
            'Они могут ссылаться на внешние и сетевые пути. Разрешить Git для текущего проекта?',
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)
        if answer!=QMessageBox.StandardButton.Yes:return False
        self._git_trusted=True;return True
    def submit_git(self,action,cwd=None,*,prompt=True,**kwargs):
        if prompt:
            if not self.ensure_git_trusted():return None
        elif not self._git_trusted:return None
        return self.git.submit(action,cwd or self.project,scope=str(self.project),git_generation=self._git_generation,**kwargs)
    def git_refresh(self):return self.submit_git('status')
    def show_git(self):self.show_dock('git');self.git_refresh()
    def git_selected(self):
        item=self.git_files.currentItem();return item.data(0,Qt.ItemDataRole.UserRole) if item else None
    def git_diff(self,staged=False):
        data=self.git_selected()
        if data:self.submit_git('diff',self.git_root or self.project,path=data['path'],staged=staged,untracked=data['status']=='??')
    def git_modify(self,action):
        data=self.git_selected()
        if data:self.submit_git(action,self.git_root or self.project,path=data['path'])
    def git_commit(self):
        message=self.commit_message.text().strip()
        if not message:self.message('Введите сообщение коммита.');return
        if QMessageBox.question(self,'Создать коммит','Будет создан коммит из файлов в индексе. Git hooks могут запускать локальный код. Продолжить?',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)==QMessageBox.StandardButton.Yes:
            self.submit_git('commit',self.git_root or self.project,message=message)
    def receive_git(self,result):
        if ((result.get('scope') is not None and result['scope']!=str(self.project)) or
                result.get('git_generation',self._git_generation)!=self._git_generation):
            self._gutter_inflight.discard(result.get('identity'));return
        if result['action'] in ('history','commit_detail'):
            if self.history_dialog is not None:self.history_dialog.receive(result)
            return
        if result['action']=='gutter':
            self._gutter_inflight.discard(result.get('identity'))
            for editor in self.editors():
                if editor.model.identity==result.get('identity') and editor.revision==result.get('revision'):
                    editor.set_git_markers(result.get('markers',{}));break
            if self._gutter_resubmit:self._gutter_resubmit=False;self.gutter_timer.start()
            return
        if result.get('error'):
            if result['action']=='status':self.git_root=None;self.branch_status.hide();self.git_files.clear()
            self.branch_label.setText('Git: недоступен');self.diff.setPlainText(result['error']);return
        if result['action']=='status':
            self.git_root=Path(result['root']);self.branch_label.setText(result['branch']);self.branch_status.setText(result['branch']);self.branch_status.updateGeometry();self.branch_status.show();self.git_files.clear();self.gutter_timer.start()
            for data in result['items']:
                label='Новый' if data['status']=='??' else 'В индексе' if data['staged'] and not data['unstaged'] else 'Изменён'
                item=QTreeWidgetItem([label,data['path']]);item.setToolTip(0,'Git: '+data['status']);item.setForeground(0,QColor(C['cyan'] if label=='Новый' else C['violet']));item.setData(0,Qt.ItemDataRole.UserRole,data);self.git_files.addTopLevelItem(item)
        elif result['action']=='diff':self.diff.setPlainText(result.get('text',''))
        else:
            self.message(result.get('text','Готово'));self.git_refresh()
            if result['action']=='commit':self.commit_message.clear()

    def show_dock(self,key):
        if hasattr(self,'dock_navigation'):self.dock_navigation.select(key)
        else:self.docks[key].show();self.docks[key].raise_()
    def toggle_dock(self,key):
        if hasattr(self,'dock_navigation'):self.dock_navigation.select(key,toggle=True,focus=True)
        else:self.docks[key].setVisible(not self.docks[key].isVisible())
    def show_terminal(self):self.show_dock('terminal');self.terminal.canvas.setFocus()
    def apply_layout(self,name):
        for dock in self.docks.values():dock.setFloating(False)
        if name=='focus':
            for dock in self.docks.values():dock.hide()
        else:
            for key in ('project','console','variables'):self.docks[key].show()
            self.docks['console'].raise_();self.docks['variables'].raise_()
            if name=='debug':self.show_dock('debug')
            self.resizeDocks([self.docks['project'],self.docks['variables']],[235,330],Qt.Orientation.Horizontal)
            self.resizeDocks([self.docks['console']],[235],Qt.Orientation.Vertical)
        self.data['layout']=name
    def save_layout(self):
        name,ok=QInputDialog.getText(self,'Сохранить раскладку','Имя:')
        if ok and name.strip():
            self.data['qt_layouts'][name.strip()]=bytes(self.saveState(3).toBase64()).decode();self.settings.save()
    def load_layout(self):
        names=list(self.data['qt_layouts'])
        if not names:self.message('Сохранённых раскладок пока нет.');return
        name,ok=QInputDialog.getItem(self,'Загрузить раскладку','Имя:',names,0,False)
        if ok:self.restoreState(QByteArray.fromBase64(self.data['qt_layouts'][name].encode()),3)
    def preferences(self, page='appearance'):
        from .preferences import PreferencesDialog
        dialog=PreferencesDialog(self,self.data,page if isinstance(page,str) else 'appearance')
        if dialog.exec()!=QDialog.DialogCode.Accepted:return
        self.apply_preferences(dialog.values())
    def apply_preferences(self, values):
        self.data.update(values)
        from .theme_runtime import activate
        activate(self.data,True)
        self._native_backdrop.configure(self.data)
        for dock in self.docks.values():
            controller=getattr(dock,"_native_backdrop",None)
            if controller:controller.configure(self.data)
        self.console.input.indent_width=self.data.get('indent_width',4)
        self.motion.configure(self.data)
        if hasattr(self,'pane_motion'):self.pane_motion.finish()
        if hasattr(self,'console_morph'):self.console_morph.finish()
        if hasattr(self,'execution_trace'):self.execution_trace.set_state('busy' if self._trace_history is not None and self._trace_history.running else self.kernel.state,True)
        for editor in self.editors():
            editor.highlighter.finish_bloom()
            if hasattr(editor,'fluid_trail'):editor.fluid_trail.snap();editor.debug_trail.snap()
        self.console.output.flow.finish();self.terminal.canvas.flow.finish()
        self.action_motion.configure()
        self.run_button.set_busy(self.kernel.state in ('busy','starting') or self._trace_history is not None and self._trace_history.running)
        self.setAnimated(not self.motion.reduced);self.file_tree.setAnimated(not self.motion.reduced)
        self.variables.setAnimated(not self.motion.reduced);self.debug_vars.setAnimated(not self.motion.reduced)
        from .design import contrast_style
        theme_styles(self, lambda: glass_stylesheet(self.data) + contrast_style(self.data.get('high_contrast', False)))
        for editor in self.editors():
            f=code_font(self.data['font_family'],self.data['font_size']);editor.setFont(f)
            editor.setTabStopDistance(editor.fontMetrics().horizontalAdvance(' ')*self.data.get('indent_width',4))
            editor.minimap.setVisible(bool(self.data['minimap']) and editor.width()>=560);editor.update_margins();editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth if self.data['wrap'] else QPlainTextEdit.LineWrapMode.NoWrap)
            editor.update_selections();editor.viewport().update();editor.gutter.update()
        self.console.input.setFont(code_font(self.data['font_family'],self.data['font_size']))
        self.console.output.setFont(self.console.input.font());self.console.input.adjust_height()
        self.console.input.setTabStopDistance(self.console.input.fontMetrics().horizontalAdvance(' ')*self.data['indent_width'])
        for border in self.focus_borders:border.edge_update()
        for dock in self.docks.values():floating_shadow(dock,dock.isFloating() and self.data.get('soft_shadows',True))
        self.update()
        for dock in self.docks.values():dock.update()
        self.centralWidget().update()
        self.cursor_changed();self.settings.save()
    def show_help(self):
        dialog=getattr(self,'_help_dialog',None)
        if dialog is None:
            from .help_dialog import HelpDialog
            dialog=HelpDialog(self);self._help_dialog=dialog
        dialog.show();dialog.raise_();dialog.activateWindow()
    def repeat_onboarding(self):
        from .onboarding import OnboardingDialog
        dialog=OnboardingDialog(self.settings,self)
        if dialog.exec()==QDialog.DialogCode.Accepted:
            self.apply_preferences({})
            if dialog.details:self.preferences()
    def about(self):
        from .about_dialog import AboutDialog
        dialog=AboutDialog(self)
        try:dialog.exec()
        finally:dialog.deleteLater()

    def poll(self):
        for kind, events in groupby(self.kernel.drain(), key=lambda event: event['type']):
            if kind in ('stdout', 'stderr'):
                self.console.output.append(''.join(event.get('text', '') for event in events), kind)
            else:
                for event in events:
                    self.receive_kernel(event)
        if self.kernel.state!=self._last_kernel_state:
            self._last_kernel_state=self.kernel.state;self.console.set_state('input' if self.debug else self.kernel.state);self.run_button.set_busy(self.kernel.state in ('busy','starting') or self._trace_history is not None and self._trace_history.running)
            self.state_label.set_state(self.kernel.state,SESSION_LABELS.get(self.kernel.state,self.kernel.state))
        for result in self.workbench.drain():self.receive_workbench(result)
        for response in self.analysis.drain():self.receive_analysis(response)
        for result in self.git.drain():self.receive_git(result)
        if self.debug:
            client=self.debug
            for message in client.drain():
                if self.debug is client:self.receive_debug(message)
            if self.debug is client and client.terminal:
                for event in client.terminal.drain():
                    if event['type']=='output':self.console.output.append(re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]','',event['text']))
        try:
            while True:
                result=self.snapshots.events.get_nowait()
                if result['ok']:self.recovery_label.setToolTip('Снимок для восстановления: '+time.strftime('%H:%M:%S',time.localtime(result['time']))+'\nИсходные файлы сохраняются отдельно: Ctrl+S.')
                else:self.recovery_label.setToolTip('Ошибка автовосстановления: '+result['error']);self.message('Не удалось сохранить снимок для восстановления. Подробности в индикаторе над вкладками.')
        except queue.Empty:pass
        trace_running=self._trace_history is not None and self._trace_history.running
        if trace_running:self.state_label.set_state('recording','Выполняется код · запись')
        elif self.state_label.state=='recording':self.state_label.set_state(self.kernel.state,SESSION_LABELS.get(self.kernel.state,self.kernel.state))
        self.execution_trace.set_state('busy' if trace_running else 'debug-paused' if self.debug and self.debug_frame else 'debug-running' if self.debug else self.kernel.state)
        self.dpi_label.setText('')

    def receive_kernel(self, event):
        kind = event['type']
        if kind=='hello':
            self.console.status.setText('Python '+event['version']);self.console.status.setToolTip(event['executable']);self.python_button.setText('Python '+event['version']);self.python_button.updateGeometry()
            command=self.pending_run or self.pending_console;self.pending_run=self.pending_console=None
            if command:
                try:self.kernel.send(command)
                except (OSError,RuntimeError) as exc:self.error(exc)
        elif kind in ('error', 'exit'):
            self.kernel.state = 'offline'
            self.pending_run = self.pending_console = None
            code = event.get('code')
            if kind == 'error' or code:
                text = event.get('text') or f'Python аварийно завершился (код {code}).\n'
                self.console.output.append(text, 'error')
                self.message('Ошибка выполнения', notify=False)
                self.run_button.finish(False)
                self.execution_trace.result(False)
        elif kind == 'write_error':
            self.console.output.append(event.get('text', ''), 'error')
        elif kind=='assist':self.console.input.receive_assist(event)
        elif kind=='namespace':self.pending_inspection.clear();self.variables.set_items(event.get('items',[]))
        elif kind=='variables':
            item=self.pending_inspection.pop(event.get('request'),None)
            if item:self.variables.fill(item,event)
        elif kind=='state':
            if event['state']=='input':self.show_dock('console');self.console.input.setFocus()
            elif event['state']=='ready' and not event.get('more'):
                elapsed=event.get('elapsed',0);self.message(f"{'Готово' if event.get('ok',True) else 'Ошибка выполнения'} • {elapsed:.3f} с",notify=False)
                self.run_button.finish(event.get('ok',True))
                self.execution_trace.result(event.get('ok',True))
                location=event.get('location') or {}
                if not event.get('ok',True) and location.get('path'):
                    for editor in self.editors():
                        if editor.model.file.path and str(editor.model.file.path)==location['path']:editor.pulse_error(location.get('line',1))

    def closeEvent(self,event):
        if self._closing:event.accept();return
        if getattr(self,'_exit_prepared',False):
            transition=getattr(self,'window_transition',None)
            if transition and transition.closing:event.ignore();return
            self.shutdown();event.accept();return
        if not self.session.confirm_close():
            event.ignore()
            return
        try:
            self.session.persist()
        except (OSError,ValueError,TimeoutError) as exc:
            QMessageBox.critical(self,'Не удалось сохранить сессию',str(exc)+'\nОкно оставлено открытым.');event.ignore();return
        self._exit_prepared=True
        transition=getattr(self,'window_transition',None)
        if transition and transition.close_after(self.close):
            # Accepted close: preserve data before the animation. Reject new
            # edits instead of allowing them after the final recovery snapshot.
            self.setEnabled(False);event.ignore();return
        self.shutdown();event.accept()
    def shutdown(self):
        if self._trace_history is not None:self._trace_history.dispose()
        if self._test_explorer is not None:self._test_explorer.dispose()
        if self._environment_manager is not None:self._environment_manager.dispose()
        if hasattr(self,'dock_navigation'):self.dock_navigation.dispose()
        if hasattr(self,'file_tree') and hasattr(self.file_tree,'row_motion'):self.file_tree.row_motion.finish()
        if self._closing:return
        self._closing=True
        if self._code_actions is not None:self._code_actions.dispose()
        if self.snippet_dialog is not None:self.snippet_dialog.reject()
        if self.welcome is not None:self.welcome.dispose()
        if hasattr(self,'window_transition'):self.window_transition.cancel()
        if hasattr(self,'pane_motion'):self.pane_motion.dispose()
        if hasattr(self,'console_morph'):self.console_morph.finish()
        if hasattr(self,'execution_trace'):self.execution_trace.finish()
        self._native_backdrop.dispose();
        for dock in self.docks.values():
            controller=getattr(dock,'_native_backdrop',None)
            if controller:controller.dispose()
        self.action_motion.dispose();self.surface_transitions.finish_all();self.surface_transitions.dispose();self.workbench.close();self.notifications.clear();self.find_bar.timer.stop();
        if self.history_dialog is not None:self.history_dialog.close()
        self.gutter_timer.stop();self.dock_drag.cancel();self.poll_timer.stop();self.session.stop_timers()
        for editor in self.editors():
            editor.end_snippet()
            editor.analysis_timer.stop()
            editor.completion.hide()
            editor.minimap.dispose()
        self.motion.set_reduced(True)
        self.run_button.set_busy(False)
        self.console.shutdown();self.kernel.close();self.stop_debug();self.terminal.close_session();self.analysis.close();self.git.close()
        try:self.snapshots.close()
        except (OSError,TimeoutError):pass
        finally:
            self.recovery.close()
            self.settings.profile.close()
