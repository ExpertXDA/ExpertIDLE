# Зависимости и лицензии

`requirements.txt` используется при запуске из исходников на CPython 3.11–3.14.
`requirements-py315.txt` содержит экспериментальный набор для 3.15.
Windows-установщики используют отдельный CPython 3.13 x64 и точный список
wheels с SHA-256 из `requirements-windows-managed.txt`.

| Компонент | Для чего используется | Уведомления проекта |
|---|---|---|
| CPython | Частный интерпретатор Windows-установки | [Лицензии Python](https://docs.python.org/3.13/license.html) |
| PySide6 Essentials, shiboken6 и используемые модули Qt | Графический интерфейс и привязки | [Qt for Python](https://doc.qt.io/qtforpython-6/licenses.html) |
| Jedi и Parso | Дополнения и разбор Python | [Jedi](https://pypi.org/project/jedi/0.20.0/), [Parso](https://pypi.org/project/parso/0.8.7/) |
| debugpy | Адаптер отладки | [debugpy](https://pypi.org/project/debugpy/1.8.20/) |
| pywinpty | ConPTY на Windows | [pywinpty](https://pypi.org/project/pywinpty/3.1.2/) |
| Pillow | Разработка: экспорт иконок и запись проверочных кадров | [Pillow](https://pypi.org/project/Pillow/) |

## Qt в Windows-установке

Qt, PySide6 Essentials и Shiboken 6.10.1 поставляются в неизменённых
wheels Qt Company и разработчиков Qt for Python. ExpertIDLE динамически загружает
графические библиотеки Qt. К компонентам в wheels применяются соответствующие
лицензии [LGPL-3.0](../licenses/LGPL-3.0-only.txt) и
[GPL-3.0](../licenses/GPL-3.0-only.txt). Включённые сторонние компоненты
сохраняют собственные [авторские уведомления и условия](https://doc.qt.io/qt-6.10/licenses-used-in-qt.html).

Соответствующие исходники и инструкции по сборке доступны без оплаты:

- [Qt 6.10.1](https://download.qt.io/official_releases/qt/6.10/6.10.1/single/qt-everywhere-src-6.10.1.tar.xz).
- [PySide6 и Shiboken 6.10.1](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.10.1-src/pyside-setup-everywhere-src-6.10.1.tar.xz).
- [Инструкции Qt for Python](https://doc.qt.io/qtforpython-6.10/building_from_source/index.html).
- [Исходники CPython 3.13.17](https://www.python.org/ftp/python/3.13.17/Python-3.13.17.tar.xz).

Для использования совместимой пересобранной версии библиотек закрой ExpertIDLE.
В `current.json` в папке установки указан активный каталог `runtime`.
Установи совместимые с CPython 3.13 x64 wheels PySide6 Essentials и Shiboken
через `Scripts\python.exe -m pip install --force-reinstall --no-deps` этого
окружения, передав пути к двум wheel-файлам. При следующем запуске ExpertIDLE
загрузит установленные в окружении библиотеки. Условия ExpertIDLE допускают
замену библиотек и обратную разработку для отладки таких изменений в объёме
прав, предоставленных LGPL.
