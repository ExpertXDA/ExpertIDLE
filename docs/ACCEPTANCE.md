# Матрица приёмки

| Что проверяется | Воспроизводимый сценарий | Граница проверки |
|---|---|---|
| Хранение, черновики и восстановление вкладок | `python -m unittest tests.test_storage tests.test_welcome` | Состояние профиля и снимка Qt, временные файлы |
| Структура пакета, целостность и файловый откат | `python -m unittest tests.test_distribution` и `tools/build_release.py` | Схема и содержимое пакета |
| Консоль и интерактивный автоотступ | `python -m unittest tests.test_qt_shell_visual` | Qt Shell и клавиатурные события |
| Time Travel, консоль и ConPTY в Windows | `python tools/check_windows_execution_motion.py verification/execution` | Дочерние процессы и кадры окна приложения |
| Чистая установка и запуск обоими EXE | `python tools/check_managed_setup.py --help` | Запуск на Windows в изолированных каталогах |
| Материал, закрытие окон и первый кадр | `tools/check_windows_material.py`, `tools/check_windows_dialog_handoff.py` | Буферы Qt и состояние окна Win32 |

Отчёт конкретного выпуска должен связывать результат с версией, окружением
и командой. Значения `PASS`, `FAIL`, `BLOCKED` и `NOT_RUN` относятся к
отдельным сценариям. Нативный EXE, который собрался и прошёл проверку PE,
ещё требует прогона установки.
