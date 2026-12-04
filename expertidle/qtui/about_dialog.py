"""Version, credits, and runtime information."""
from __future__ import annotations
import platform
from PySide6.QtCore import Qt,qVersion
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QApplication,QPushButton
from .design import Brand,Button,app_icon
from .theme_runtime import theme_styles,T
from .. import __version__,__author__

class AboutDialog(QDialog):
    def __init__(self,parent=None):
        super().__init__(parent);self.setWindowTitle('О программе · ExpertIDLE');self.setWindowIcon(app_icon());self.resize(600,430);self.setMinimumSize(520,370)
        root=QVBoxLayout(self);root.setContentsMargins(28,26,28,24);root.setSpacing(14)
        row=QHBoxLayout();brand=Brand();brand.setFixedSize(88,88);row.addWidget(brand)
        names=QVBoxLayout();title=QLabel('ExpertIDLE');theme_styles(title,lambda:'font-size:29px;font-weight:700;');names.addWidget(title)
        names.addWidget(QLabel('Версия '+__version__));names.addWidget(QLabel('Автор: '+__author__));row.addLayout(names,1);root.addLayout(row)
        tagline=QLabel('Лёгкая, красивая и удобная Python IDE');theme_styles(tagline,lambda:'font-size:17px;');tagline.setWordWrap(True);root.addWidget(tagline)
        detail=QLabel('Редактор и интерактивная консоль для повседневной работы с Python.\n\nТемы, цвета и анимации можно настроить под себя. Проекты и настройки хранятся локально; аккаунт не нужен.');detail.setWordWrap(True);root.addWidget(detail)
        version=QLabel(f'Python среды редактора: {platform.python_version()} · Qt: {qVersion()}\nQt и PySide6 распространяются на условиях LGPL-3.0 и GPL-3.0. Уведомления о компонентах находятся в docs/DEPENDENCIES.md.');version.setWordWrap(True);theme_styles(version,lambda:f"color:{T('base.muted')};font-size:11px;");root.addWidget(version);root.addStretch()
        actions=QHBoxLayout();root.addLayout(actions)
        help_button=QPushButton('Справка');help_button.clicked.connect(self.open_help);actions.addWidget(help_button)
        copy=QPushButton('Копировать сведения');copy.clicked.connect(lambda:QApplication.clipboard().setText(f'ExpertIDLE {__version__}\nАвтор: {__author__}\nPython {platform.python_version()}\nQt {qVersion()}'));actions.addWidget(copy);actions.addStretch()
        close=Button('Закрыть',tone='cyan',motion=getattr(parent,'motion',None));close.primary=True;close.clicked.connect(self.accept);actions.addWidget(close)
    def open_help(self):
        dialog=getattr(self,'_help',None)
        if dialog is None:
            from .help_dialog import HelpDialog
            dialog=HelpDialog(self);self._help=dialog
        dialog.show();dialog.raise_();dialog.activateWindow()
