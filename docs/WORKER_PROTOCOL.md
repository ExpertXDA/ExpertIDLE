# Worker protocol eid-work-1

Каждый кадр содержит JSON в UTF-8 и четырёхбайтовый беззнаковый префикс длины
в порядке big-endian. Служебный канал отделён от stdout и stderr.
Команды принимаются только по служебному каналу. Консоль Python и DAP
используют собственные протоколы.

`worker_protocol.py` не импортирует Qt, Jedi, debugpy или приложение. До первого
запроса модуль сам не создаёт процессов, потоков, сокетов или таймеров.

Каждый запрос содержит `protocol`, UUID `request_id`/`session_id`, `kind`,
`project_id`, nullable UUID `document_id`, неотрицательную `revision` и object
`payload`. Дополнительно поддержаны `run_id` и выбранный `interpreter`. Ответ
возвращает тот же контекст и один из `started/progress/partial/completed/failed/
cancelled`. У `failed` обязателен объект `error` с `code` и безопасным `message`.
Неизвестные поля и версии отклоняются. `worker.hello` согласует список версий;
отсутствие общей версии завершает соединение, не включает молчаливый fallback.

Пределы по умолчанию: 1 МиБ на frame/строку, глубина 16, 32768 JSON-узлов.
Длина проверяется до выделения body; глубина JSON — до парсинга. Принимаются
только точные встроенные JSON-типы, конечные числа и целые до 64 бит. Нет
pickle/eval/repr неизвестных объектов, duplicate keys и unpaired surrogates.
Лимиты являются параметрами исполнителя, а не решениями пользователя.

Framing/schema unit-тесты находятся в `tests/test_worker_protocol.py`.

`WorkerManager` создаёт потоки и процессы только при submit. Максимум три
одновременных worker, 16 ожидающих задач и 32 непрочитанных результата.
Каждая принятая задача резервирует место для terminal result до drain: перегрузка
возвращается явно. Progress заменяемый, partial batches доставляются без потерь
через ограниченную очередь с backpressure. stdout/stderr хранят только последние
128 КиБ на поток; максимум 8 МиБ на 32 terminal result. Request payload после
отправки освобождается. Потоки управления завершаются после завершения задач.

Локальный control socket аутентифицируется одноразовым nonce и session UUID.
Worker удаляет credentials из окружения до вызова обработчика. Каждый ответ
проверяется по полному контексту; latest-wins и invalidation помечают старые
результаты stale. Успех требует terminal message и реального exit code 0.
На Windows и Linux дедлайн и отмена завершают только принадлежащее операции
дерево процессов до публикации terminal result. Ограничение других POSIX
систем описано в `SECURITY.md`.
Windows worker создаётся suspended, назначается Job Object KILL_ON_JOB_CLOSE
и лишь затем возобновляется: это закрывает гонку дочернего venv launcher.
Обычный exit родителя тоже закрывает Job, включая оставшихся потомков.
На Linux общий `spawn_owned` сначала создаёт отдельного subreaper: целевой
процесс наследует прежние cwd, environment, stdio и session-настройки, а
`setsid()` и double-fork не выводят потомка из дерева этого supervisor.
Supervisor открывает pidfd после проверки `/proc` identity, посылает SIGKILL
через стабильный handle и выходит только после опустошения дерева. Поэтому
terminal result публикуется после очистки, включая обычный exit корня.

Реальные subprocess-сценарии, в том числе перегрузка, поддельный stdout,
неверный nonce, несовместимая версия, cancellation и дочерние процессы:
`tests/test_worker_manager.py`. Старые kernel/analysis/workbench/Git/DAP API
сохранены и используют тот же ownership для pipe subprocess; ConPTY остаётся
отдельным транспортом. Analysis/workbench/Git не запускают свои потоки до первого
запроса и ждут работу блокирующе, без периодических idle wakeups.

Менеджер подключён к Trace, Test Explorer и Environment Manager. Их UI создаёт
сервисы лениво, а subprocess появляется только после явного Run/discovery/pip/venv.
Это не означает закрытие всей platform/performance/release acceptance: Python 3.15,
installed EXE, DWM, mixed-DPI и полный security/perf gate проверяются отдельно.
