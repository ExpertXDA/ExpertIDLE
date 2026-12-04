# Матрица приёмки

| Что проверяется | Воспроизводимый сценарий | Граница проверки |
|---|---|---|
| Хранение, черновики и восстановление вкладок | `python -m unittest tests.test_storage tests.test_welcome` | Состояние профиля и снимка Qt, временные файлы |
| Структура пакета, целостность и файловый откат | `python -m unittest tests.test_distribution` и `tools/build_release.py` | Схема и содержимое пакета |
| Границы чтения профиля и согласие на доступ к сохранённым файлам | `python -m unittest tests.test_storage tests.test_v3_core.RecoveryTests tests.test_welcome` | Временный профиль и неизменность исходных файлов |
| Ограничения Git и фоновый анализ | `python -m unittest tests.test_workbench tests.test_navigation_core tests.test_qt_workbench` | Локальные операции и управление доверием |
| Завершение дочерних процессов | `python -m unittest tests.test_worker_manager tests.test_lifecycle` | Windows Job Object и Linux-процессы в отдельных прогонах |
| Консоль и интерактивный автоотступ | `python -m unittest tests.test_qt_shell_visual` | Qt Shell и клавиатурные события |
| Time Travel, консоль и ConPTY в Windows | `python tools/check_windows_execution_motion.py verification/execution` | Дочерние процессы и кадры окна приложения |
| Чистая установка и запуск обоими EXE | `python tools/check_managed_setup.py --help` | Запуск на Windows в изолированных каталогах |
| Материал, закрытие окон и первый кадр | `tools/check_windows_material.py`, `tools/check_windows_dialog_handoff.py` | Буферы Qt и состояние окна Win32 |

Отчёт конкретного выпуска должен связывать результат с версией, окружением
и командой. Значения `PASS`, `FAIL`, `BLOCKED` и `NOT_RUN` относятся к
отдельным сценариям. Нативный EXE, который собрался и прошёл проверку PE,
ещё требует прогона установки.
