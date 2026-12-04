# Разработка ExpertIDLE

Установи зависимости в отдельном виртуальном окружении, как показано
в [README](README.md). Для работы с изображениями и сборки EXE добавь
`python -m pip install -r requirements-test.txt`.

```sh
python -m compileall -q run.py expertidle windows tools
python -m unittest tests.test_storage tests.test_distribution
```

Для Qt-сценариев используй `python tools/run_tests.py --gui` или передай
`--module <имя модуля>`, чтобы проверить только изменённую область.
Сценарии, которым требуется реальный оконный backend Windows, перечислены в
[матрице приёмки](docs/ACCEPTANCE.md).

## Сборка для Windows x64

Нужны MSVC Build Tools либо clang и lld-link. Собери нативные лаунчеры,
затем Online EXE, пакет обновления и исходники.

```sh
python tools/build_windows_launchers.py
python tools/build_release.py --out dist --online-only
```

Для сборки обеих версий замени `--online-only` на `--runtime-input <папка>`.
Каталог содержит `python.zip` и папку `wheelhouse/`. Сборка проверяет их
по `windows/managed-python.json` и `requirements-windows-managed.txt`.
Перед распространением Offline ознакомься с [условиями зависимостей](docs/DEPENDENCIES.md).
Используй новый номер версии при изменении поставляемых файлов, чтобы
установщик мог однозначно различать сборки.

Изменения форматов, сохранения и исполнения проверяй на временном профиле.
Привязывай результаты к точному коммиту. Перед выпуском пройди
[проверку первого запуска](docs/FIRST_RUN.md).
