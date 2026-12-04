"""Built-in help for editor commands and workflows."""
from __future__ import annotations
from PySide6.QtCore import Qt,Property,QRectF,QSignalBlocker
from PySide6.QtGui import QColor,QPainter
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QListWidget,
                               QTextBrowser,QFrame,QStackedWidget,QGraphicsOpacityEffect)
from .design import app_icon,Brand,Button,icon,Motion
from .materials import motion_for
from .theme_runtime import T,theme_styles
TOPICS=[
('Начало работы','''<h2>Начало работы</h2><p>Открой файл через <b>Файл → Открыть файл…</b> или папку через <b>Открыть папку…</b>. Новый документ: <b>Ctrl+N</b>. Сохранение: <b>Ctrl+S</b>, все документы: <b>Ctrl+Alt+S</b>.</p><p><b>F5</b> сохраняет текущий файл и запускает его в новом Python-сеансе. Код выполняется с правами твоей учётной записи, не в песочнице.</p><p>Интерпретатор выбирается в меню <b>Запуск → Выбрать интерпретатор…</b>. Python, на котором работает редактор, и Python для твоего кода могут различаться.</p>'''),
('Консоль Python','''<h2>Консоль Python</h2><p>Длинные блоки обычного вывода автоматически сворачиваются после 50 строк. Стрелка слева раскрывает блок; число рядом показывает количество строк. Кнопка слоёв у заголовка отключает автосворачивание. Поиск, копирование и сохранение видят весь сохранённый текст, в том числе скрытые строки. Ошибки и команды не сворачиваются автоматически. Сохраняется прежний ограниченный объём истории вывода: сворачивание не отменяет его.</p><p>Вводи команды в нижнее поле. <b>Enter</b> выполняет завершённую команду. После <code>for</code>, <code>if</code>, <code>def</code> и других блоков Enter переносит строку с автоматическим отступом.</p><p>Пустая строка завершает блок. <b>Ctrl+Enter</b> явно отправляет блок; <b>Shift+Enter</b> в поле консоли добавляет строку. Вставка кода не запускает его сама.</p><p><b>Tab / Shift+Tab</b> меняют отступ. Backspace на пустом отступе убирает уровень. <b>Ctrl+Space</b> запрашивает дополнение.</p><p>История: <b>Ctrl+↑ / Ctrl+↓</b> или <b>Alt+P / Alt+N</b>. Поиск истории: <b>Ctrl+R</b>. Ввод для <code>input()</code> в историю команд не записывается.</p><p><b>F6</b> перезапускает консоль и сбрасывает её переменные. <b>Shift+F5</b> останавливает выполнение. Поведение Ctrl+C на Windows зависит от выбранного процесса; принудительная остановка может потерять его переменные.</p>'''),
('Редактирование и поиск','''<h2>Редактирование</h2><p><b>Ctrl+щелчок по имени</b> или <b>F12</b> открывает определение функции, метода или класса. Поддерживаются импорты и псевдонимы, анализируются текущие несохранённые буферы проекта. При нескольких определениях появляется выбор. Комментарии и строки не становятся ссылками. Анализ не запускает код проекта.</p><p><b>Alt+← / Alt+→</b> возвращают назад и вперёд по переходам. <b>Ctrl+Alt+O</b> открывает список функций и классов текущего файла. Для нативной функции может быть доступно только описание <code>.pyi</code>; оно явно помечено и не выдаётся за код реализации.</p><p><b>Ctrl+F</b> открывает поиск, <b>Ctrl+H</b> замену. Enter и Shift+Enter переходят по совпадениям. Регулярные выражения выполняются с ограничением времени. Замена меняет буфер; файл сохранится только по твоей команде.</p><p><b>Ctrl+G</b>: перейти к строке. <b>Ctrl+D</b>: дублировать строку. <b>Alt+↑ / Alt+↓</b>: переместить строки. <b>Ctrl+/</b>: комментарий. <b>Ctrl+Z</b>: отмена.</p><p><b>Shift+Enter в редакторе</b> выполняет выделение в существующей консоли. Это не то же самое, что F5 с чистым сеансом.</p><p>Форматирование: <b>Ctrl+Alt+L</b>. Требуется установленный локально Ruff или Black. Перед применением показывается разница; отсутствие инструмента не исправляется скрытой установкой.</p>'''),
('Темы, цвета и анимации','''<h2>Оформление</h2><p>Кнопка настроек одна, внизу левой боковой панели. Также работают <b>Ctrl+,</b> и меню «Правка».</p><p><b>Правка → Настройки</b>: отдельные выборы цветовой темы, анимационного пресета и качества эффектов. Смена темы не меняет скорость анимаций или профиль производительности.</p><p>В разделе <b>Внешний вид → Настроить цвета…</b> можно изменить цвета поверхностей, текста, синтаксиса, фокуса и других элементов. Встроенная тема сохраняется как собственная копия. Цвет задаётся в HEX/RGB/HSV; экспорт и импорт используют JSON, не исполняемый код.</p><p>Предпросмотр изолирован. <b>Применить</b> сохраняет изменения; <b>Отмена</b> оставляет рабочую тему прежней. Низкий контраст отмечается предупреждением, не скрытой заменой цвета.</p><p><b>Минимум / Сбалансировано / Ультра</b> управляют анимациями. Начальный вариант: <b>Ультра, 65%</b>. Отдельные реализованные группы имеют собственные выключатель, длительность и кривую. Для появления файлов проекта, Syntax Bloom, Terminal Flow, перехода консоль ↔ терминал, правых панелей и линии выполнения доступны отдельные настройки. Эти эффекты не меняют текст, выделение или позицию ввода. При быстром наборе и большом потоке вывода декоративные переходы упрощаются. Ещё не реализованные эффекты VE3 не показаны как работающие настройки.</p><p><b>Уменьшить движение</b> временно подавляет движение, не удаляя пресет. Экономный профиль упрощает эффекты без изменения сохранённой темы.</p>'''),
('Панели и палитра команд','''<h2>Рабочее пространство</h2><p><b>Ctrl+Shift+P</b> открывает поиск команд и настроек. <b>Ctrl+P</b> ищет файл проекта. Esc закрывает палитру.</p><p>Панели можно перетаскивать за заголовок, закреплять по подсказке и выносить в отдельные окна. Esc отменяет перетаскивание. <b>Ctrl+B</b> скрывает проект, <b>Ctrl+J</b> консоль.</p><p>В меню <b>Вид</b> доступны раскладки и сохранение собственной. Стекло внутри приложения и системный материал Windows разные: при недоступном Acrylic/Mica используется обычный фон, текст не становится прозрачным.</p>'''),
('Отладка, переменные и Git','''<h2>Отладка и переменные</h2><p>Слева находятся отдельные кнопки <b>Переменные Python</b> и <b>Отладчик</b>. Они переключают панели и сами по себе не запускают код. Повторное нажатие скрывает активную панель. Открытая панель остаётся отмеченной, даже когда фокус возвращается в редактор.</p><p><b>F9</b> ставит точку останова. <b>Ctrl+F5</b> начинает отладку. <b>F8</b> продолжает выполнение, <b>F10</b> делает шаг с обходом, <b>F11</b> внутрь, <b>Shift+F11</b> с выходом.</p><p>Стек, наблюдения и изменение значений доступны на паузе. Вычисление выражения может выполнять код. Во время отладки исходники защищены от редактирования, чтобы номера строк совпадали.</p><p>Git работает с локальным репозиторием и требует отдельной установки Git. Stage/unstage и commit выполняются только по явной команде; hooks могут запускать локальный код. История показывает линейную историю текущего HEAD, не граф всех веток.</p>'''),
('Сохранение и восстановление','''<h2>Сохранность кода</h2><p>Снимки несохранённых документов и черновика консоли хранятся локально в профиле. После сбоя можно восстановить вкладки. Если исходный файл изменился извне, восстановление не перезаписывает его молча.</p><p>Последние ещё не записанные символы могут потеряться. Восстановление не заменяет Ctrl+S, резервную копию или Git. Снимки содержат текст кода в открытом виде.</p><p>При ошибке записи проверь свободное место и доступ к папке профиля. Не удаляй профиль ради исправления темы. Повторная первоначальная настройка доступна в меню <b>Справка</b> без сброса проектов.</p>'''),
('Установка, обновления и проблемы','''<h2>Установка и обновления</h2><p>На Windows основное окно запускается в собственном процессе <b>ExpertIDLE.exe</b>, который загружает CPython как библиотеку. Интерпретатор для пользовательских скриптов и вспомогательных служб остаётся отдельным Python-процессом. Не переименовывай системные python.exe/pythonw.exe.</p><p>Компактный <b>Setup.exe</b> обнаруживает существующую установку и обновляет её. Python и Qt целиком внутрь EXE не входят: первоначальная установка требует подходящего CPython и доступа к пакетам.</p><p>Перед обновлением сохрани код и закрой редактор. Для обновления файлом используй <b>Справка → Установить обновление…</b> и <code>.eidupdate</code>. Не распаковывай пакет поверх программы вручную.</p><p>Предыдущая версия доступна через <b>Вернуться к предыдущей версии…</b>. Пакеты пока не подписаны: контрольные суммы проверяют целостность, но не автора.</p><p>В установщике и окне обновления кнопка <b>Журнал установки</b> открывает встроенный просмотр: поиск, пауза, копирование и сохранение копии. Показываются последние 256 КиБ; исходный журнал не изменяется. При проблеме в редакторе открой <b>Справка → Открыть папку журналов</b>. Перед передачей логов просмотри их: там могут быть пути и вывод твоего кода. Старая закреплённая иконка панели задач иногда требует повторного закрепления уже обновлённого приложения.</p>''')]

TOPICS.extend([
('Действия с кодом','''<h2>Контекстные действия и Quick Fix</h2><p>После выделения появляется небольшая панель действий. Она сохраняет выделение и не забирает клавиатурный фокус. <b>Esc</b>, клик вне панели, смена вкладки или открытие автодополнения закрывают её. <b>Ctrl+.</b> открывает полный список с клавиатуры; обычное меню правой кнопки сохраняет Copy/Paste.</p><p>Выполнение выделения запускает Python <b>только по явной команде</b>. Комментарий и отступ меняют буфер одним Undo. Форматирование документа показывает предпросмотр и не устанавливает отсутствующий Ruff/Black молча.</p><p><b>Код → Быстрое исправление…</b> предлагает применимые локальные правки: unused import, известный импорт с указанием источника, очевидную опечатку, пробелы/отступ. Неоднозначные источники остаются отдельными вариантами. Сначала проверь diff, затем нажми <b>Применить</b>. Файл сохранится отдельно через Ctrl+S. Один Ctrl+Z отменяет правку. Изменившийся буфер, закрытая вкладка или изменённый внешний файл не принимают старую правку.</p><p>Локальное переименование проверяет области видимости, замыкания и затенение имён. Параметры функции и внешний API этой командой не меняются. При __all__, import alias, условных импортах, декораторах или динамическом доступе к именам исправление может быть недоступно; причина показана явно.</p><p><b>Вхождения в текущем файле</b> — статический поиск по областям видимости, без запуска кода. Это не утверждение о всех использованиях в проекте. Объяснения диагностик локальные, без сетевых запросов.</p>'''),
('Шаблоны Python','''<h2>Шаблоны Python</h2><p><b>Ctrl+Alt+J</b> / <b>Код → Вставить шаблон…</b> открывает библиотеку с поиском и предпросмотром. Шаблоны также есть в completion и в отдельном ленивом режиме палитры команд. Встроены if/for/while/def/async def/class/try/with/match/main, comprehension, unittest и docstring.</p><p><b>Tab / Shift+Tab</b> переходят по полям, <b>Esc</b> завершает заполнение. Повторы одного номера связаны. Вставка отменяется одним Undo. Шаблон не отправляется в Shell и не запускается автоматически. Сохранение синхронизирует поля, но не завершает их навигацию.</p><p>Свои шаблоны можно создать или скопировать из встроенного, изменить поля в таблице, импортировать/экспортировать JSON v1. Встроенные неизменяемы. Файл импорта ограничен 1 МиБ; неизвестные поля и вычисляемые выражения не поддерживаются. Повреждённый файл профиля не перезаписывается: явное восстановление сохраняет оригинал рядом.</p><p>Минимальная версия Python проверяется для выбранного интерпретатора. Если версия не известна или ниже требуемой, библиотека объясняет причину недоступности. Для выделенного кода используй отдельную команду <b>Обернуть выделение в…</b>: обычная вставка его не заменяет.</p>''')])


TOPICS.append(('Миникарта кода','''<h2>Smart Minimap</h2><p>Обзор справа показывает весь документ. Щелчок и перетаскивание <b>прокручивают</b> редактор, сохраняя текстовую каретку и выделение. В меню правой кнопки есть отдельная команда переноса каретки.</p><p><b>ПКМ по миникарте → слои</b>: код, ошибки и предупреждения, поиск, точки останова, текущая строка отладки и изменения Git. Закладки и нагрузка записи показываются при наличии соответствующих данных. Настройки слоёв сохраняются отдельно от видимости всей миникарты.</p><p>Наведись на участок: появится небольшой фрагмент настоящего текста, число событий и первые диагностики. События соседних строк в больших файлах объединяются по пикселям. Диагностика и Git имеют отдельные полосы, поэтому пересечение не прячет ошибку.</p><p>Миникарта доступна с клавиатуры: стрелки, Page Up/Down, Home/End прокручивают документ, <b>Esc</b> возвращает фокус редактору. Большой индекс строится в фоне; после правки устаревшие маркеры убираются. Скрытая или выключенная миникарта освобождает свой кэш и отменяет работу. Код при обзоре не выполняется.</p>'''))

TOPICS.append(('История выполнения', '''<h2>Запись и просмотр выполнения</h2>
<p><b>Отладка → Записать выполнение…</b> или <b>Записать выделение…</b> открывает снимок кода, аргументы и заранее подготовленный ввод для input(). Код исполняется только после кнопки <b>Выполнить с записью</b>. Несохранённый буфер не перезаписывает файл. Обычный F5 сохраняет прежнее поведение.</p>
<p><b>Вид → История выполнения</b> открывает панель без запуска Python. Первый/Назад/Вперёд/Последний, ползунок и автопросмотр меняют только позицию в записанной истории. Они не откатывают файлы, сеть или другие внешние эффекты. Событие <code>line</code> показывает состояние <b>до</b> исполнения строки.</p>
<p>Выбери кадр стека для просмотра его записанных локальных переменных. Коллекции раскрываются ограниченно; неизвестные объекты не вычисляются. Кнопка <b>Снимок</b> открывает сохранённый исходник только для чтения. Изменившийся редактор помечается устаревшим; история не записывает старый текст поверх нового файла.</p>
<p>Записывается основной поток; native code и другие процессы пошагово не видны. До 25 000 событий/60 секунд, в Eco до 5 000. Достигнутый предел помечает неполную историю; процесс может продолжить выполнение. Остановить можно кнопкой панели или Shift+F5. Запись и live DAP взаимоисключаются.</p>
<p><b>Запуск → Запустить с Insights…</b> использует ту же явную запись и после завершения показывает рядом с видимыми строками только уже записанные значения. В цикле значения сворачиваются как последнее ×N; клик по плашке открывает соответствующий шаг. После правки буфера плашки скрываются. Их можно отключить в настройках.</p>
<p><b>Вид → Визуализация алгоритма</b> показывает до трёх записанных переменных, стек либо сравнение точек A и B. Визуализатор синхронизирован с историей, не вызывает repr/свойства и не реконструирует несуществующие шаги алгоритма. Импортированные Python-модули проекта сохраняются в trace при первом реальном выполнении.</p>
<p>Экспорт .eidtrace требует подтверждения: переменные и аргументы могут содержать пароли. Импорт и просмотр ничего не исполняют и не распаковывают в проект. <b>Удалить историю</b> очищает данные из памяти.</p>'''))

TOPICS.append(('Тесты проекта','''<h2>Test Explorer</h2><p><b>Вид → Тесты проекта</b> только открывает панель. Discovery не начинается при открытии папки: unittest и pytest импортируют тесты и поэтому требуют явного доверия каждому проекту.</p><p>Доступны обнаружение, запуск всех или выбранного теста, избранный набор, повтор упавших и остановка собственного дерева процесса. Результаты PASS/FAIL/ERROR/SKIP приходят по отдельному служебному каналу: похожий текст из stdout не подделывает статус. Pytest используется только когда уже установлен в выбранном Python; скрытой установки нет.</p><p>Двойной клик открывает исходник. Traceback и ограниченный журнал можно посмотреть и скопировать. Краткая история запусков сохраняет только framework и счётчики, без полного stdout и приватных значений.</p>'''))

TOPICS.append(('Окружения Python','''<h2>Окружения Python</h2><p><b>Запуск → Окружения Python…</b> открывает менеджер без сканирования и subprocess. Кнопка поиска проверяет Windows Python Launcher, известные пути и .venv проекта без обхода всего диска.</p><p>Venv создаётся в фоне внутри проекта и после успеха становится общим интерпретатором Run и Test Explorer. Пассивные дополнения и навигация используют среду самого редактора и не запускают выбранный Python. Вкладка пакетов выполняет pip только явно: список, локальный wheel, install/update/uninstall или requirements. Pip и build scripts исполняют сторонний код и могут оставить частичные изменения при отмене — журнал говорит об этом прямо.</p><p>Удаление разрешено только для выбранного распознанного venv внутри проекта, после подтверждения. Корень проекта, внешний каталог, ссылка и запущенный interpreter отклоняются. Глобальный PATH и системный Python менеджер не меняет.</p>'''))

class TopicList(QListWidget):
    motion_effect='help_topic'

    def __init__(self,motion):
        super().__init__()
        self.motion=motion
        self._mark=1.

    def getMark(self):return self._mark
    def setMark(self,value):
        self._mark=value
        self.viewport().update()
    mark=Property(float,getMark,setMark)

    def paintEvent(self,event):
        super().paintEvent(event)
        item=self.currentItem()
        if item is None or item.isHidden():return
        row=QRectF(self.visualItemRect(item))
        height=(row.height()-12)*(.34+.66*self._mark)
        painter=QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(T('base.cyan')))
        painter.drawRoundedRect(QRectF(row.left()+3,row.center().y()-height/2,3,height),1.5,1.5)
        painter.end()


class HelpDialog(QDialog):
    def __init__(self,parent=None):
        super().__init__(parent);self.setWindowTitle('Справка · ExpertIDLE');self.setWindowIcon(app_icon());self.resize(940,660);self.setMinimumSize(700,500)
        self.motion=motion_for(parent) or Motion()
        root=QVBoxLayout(self);root.setContentsMargins(20,16,20,16);root.setSpacing(12)
        head=QHBoxLayout();root.addLayout(head)
        brand=Brand();brand.setFixedSize(40,40);head.addWidget(brand)
        self.search=QLineEdit();self.search.setPlaceholderText('Найти раздел справки…')
        self.search.setAccessibleName('Поиск по справке')
        self.search.addAction(icon('search',T('base.cyan')),QLineEdit.ActionPosition.LeadingPosition)
        self.search.setClearButtonEnabled(True);self.search.setMinimumHeight(36)
        head.addWidget(self.search,1)
        self.matches=QLabel();self.matches.setObjectName('subtitle');self.matches.hide();head.addWidget(self.matches)

        row=QHBoxLayout();row.setSpacing(14);root.addLayout(row,1)
        self.topics=TopicList(self.motion);self.topics.setAccessibleName('Разделы справки')
        self.topics.setMinimumWidth(242);self.topics.setMaximumWidth(278)
        self.topics.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.topics.addItems([title for title,_ in TOPICS])
        for index,(title,_) in enumerate(TOPICS):self.topics.item(index).setToolTip(title)
        row.addWidget(self.topics)
        theme_styles(self.topics,lambda:(
            f"QListWidget {{background:{T('base.panel')};border:1px solid {T('base.line')};"
            "border-radius:11px;padding:5px;} QListWidget::item {min-height:26px;padding:5px 9px 5px 14px;}"
            f"QListWidget::item:selected {{background:{T('base.hover')};color:{T('base.white')};border-radius:6px;}}"))
        article=QFrame();row.addWidget(article,3)
        theme_styles(article,lambda:f"QFrame {{background:{T('dialog.background')};border:1px solid {T('base.line')};border-radius:11px;}}")
        page_layout=QVBoxLayout(article);page_layout.setContentsMargins(9,8,9,8)
        self.pages=QStackedWidget();page_layout.addWidget(self.pages)
        self.browser=QTextBrowser();self.browser.setOpenExternalLinks(False)
        self.browser.setAccessibleName('Текст раздела справки')
        self.browser.document().setDocumentMargin(15)
        theme_styles(self.browser,lambda:f"QTextBrowser {{background:{T('dialog.background')};color:{T('base.white')};border:0;}}")
        self.pages.addWidget(self.browser)
        self.empty=QLabel('Ничего не найдено. Попробуй другое слово.')
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter);self.empty.setWordWrap(True)
        self.empty.setObjectName('subtitle');self.pages.addWidget(self.empty)
        self._article_effect=None
        self.topics.currentRowChanged.connect(self.select);self.search.textChanged.connect(self.filter)
        self.search.returnPressed.connect(self.topics.setFocus)
        self.topics.setCurrentRow(0)
        close=Button('Закрыть',glyph='close',motion=self.motion);close.clicked.connect(self.close)
        root.addWidget(close,0,Qt.AlignmentFlag.AlignRight)

    def select(self,index,animate=True):
        if index<0:return
        self.stop_transition()
        self.pages.setCurrentWidget(self.browser)
        self.browser.document().setDefaultStyleSheet(
            f"h2 {{font-size:23px;margin-bottom:16px;color:{T('base.white')};}}"
            "p {line-height:145%;margin-bottom:13px;}")
        self.browser.setHtml(TOPICS[index][1])
        if not animate or not self.isVisible() or not self.motion.enabled('help_topic') or not self.motion.strength():
            return
        self.topics.setMark(0.)
        self.motion.animate(self.topics,b'mark',1.,210)
        if self.motion.economy:return
        if self._article_effect is None:
            self._article_effect=QGraphicsOpacityEffect(self.browser)
            self._article_effect.motion_effect='help_topic'
            self.browser.setGraphicsEffect(self._article_effect)
        effect=self._article_effect
        effect.setOpacity(.83);effect.setEnabled(True)
        animation=self.motion.animate(effect,b'opacity',1.,210)
        if animation:animation.finished.connect(self.stop_transition)
        else:self.stop_transition()

    def stop_transition(self):
        self.motion.cancel(self.topics,b'mark')
        self.topics.setMark(1.)
        if self._article_effect is not None:
            self.motion.cancel(self._article_effect,b'opacity')
            self._article_effect.setEnabled(False)

    def hideEvent(self,event):
        self.stop_transition()
        super().hideEvent(event)

    def filter(self,query):
        query=query.strip().casefold()
        visible=[]
        for i,(title,html) in enumerate(TOPICS):
            matches=query in (title+' '+html).casefold()
            self.topics.item(i).setHidden(not matches)
            if matches:visible.append(i)
        self.matches.setText(f'Найдено {len(visible)} из {len(TOPICS)}')
        self.matches.setVisible(bool(query))
        if not visible:
            self.stop_transition()
            self.pages.setCurrentWidget(self.empty)
        elif self.topics.currentRow() not in visible:
            with QSignalBlocker(self.topics):
                self.topics.setCurrentRow(visible[0])
            self.select(visible[0],animate=False)
        else:
            self.pages.setCurrentWidget(self.browser)
