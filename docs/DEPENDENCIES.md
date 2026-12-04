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

Публичный репозиторий и архив исходников поставляют код ExpertIDLE.
Установленные компоненты сохраняют уведомления из своих дистрибутивов.
При распространении Offline EXE проверь условия конкретных включённых
версий Qt/PySide6, в том числе доступ к соответствующим исходникам и
возможность замены библиотек. [Условия использования LGPL у Qt](https://www.qt.io/development/open-source-lgpl-obligations).
