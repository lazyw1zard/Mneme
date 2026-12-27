# Инкрементальный источник и объединённые проходы — план исполнения

> Исполняю сама с TDD и локальным spec/security review. Без субагентов/model review и без live-переключений; generic delegation template здесь не применяется.

**Цель:** после сохранения отношений быстро заметить изменение, объединять ожидающие запросы и доводить ограниченные проходы до выдачи результата, не заставляя чтение ждать и не теряя новый край.

**Архитектура:** append-only in-process индекс выдаёт стабильные snapshot-страницы. Один синхронно управляемый coalescer удерживает очередь известных exact-route scopes, один cursor на активный локальный набор и пришедшие позже изменения. Явный sink принимает проверяемый idempotency key и bounded candidate-пакет; только подтверждённая выдача снимает покрытые изменения.

**Стек:** stdlib/Python, native MnionConnection и существующий collect_slice, pytest в уже изолированном окружении.

## Мой потребительский проход

Я получаю уже сохранённые явные отношения. Сигнал не заставляет меня заново индексировать корпус или вызывать модель. Пока один проход не окончен, новые связи остаются следующим приращением. Я могу читать доступный snapshot независимо от очереди. Если выдача результата сорвалась, возвращаю тот же пакет/ключ, а не притворяюсь, что всё обработано.

Доступный новый край обязан попасть в выданное: локальный candidate якорится на одной ещё невыданной реальной связи, а не бесконечно на старом prefix. Успех покрывает лишь pending-связи, действительно присутствующие в результате. Остальные остаются в очереди; ready не означает полного осмотра.

## Граница среза

- Создать `src/mnion/branch_work.py`, `tests/test_branch_work.py` и отдельные boundary tests sink.
- Уже сохранённый batch поступает явно; in-memory индекс — реконструируемая проекция, не canonical relation writer. Полный ingest/core/MCP hook, production durable queue и automatic scope discovery не входят.
- Scopes задаёт вызывающий код как известные literal item routes; coalescing не ищет всю компоненту ради определения scope и не доказывает branch membership. Для нескольких известных scopes требуется явная адресация одного batch ко всем нужным.
- Индекс принимает только append-only значения, хранит исходные записи/направления, не меняет provenance. Одинаковое основание с другим receipt ID не увеличивает новизну. Batch validation/capacity preflight завершаются до изменения проекции.
- Snapshot держит короткую identity+revision; страницы ограничены limit, граница версии находится по монотонным позициям, без нового полного хэша/скана. Старый snapshot остаётся корректным при append.
- Один step обслуживает одну очередь за caller budget; fair tail после pending/failure, один active step, никакого timer/count ожидания. Приём новых записей не делает обхода графа.
- Новая связь-якорь уже известна при приёме и проверяется точным lookup; bounded cursor начинается с неё, затем использует старый collector. Это O(1) control overhead, не скрытая семантическая связь.
- Sink-файлы — явная offline-проверка доставки, не branch event/projection или авторское покрытие. True ack допустим только после exact readback. Retry после принятого файла не создаёт вторую копию, чужой/конфликтный файл/alias не перезаписывается.
- Queue/cursors живут внутри процесса; их production crash recovery и перевод source/read model в долговечный backend остаются следующей интеграцией. Не заявлять, что in-process очередь уже гарантирует restart recovery или новый head.

## Шаги TDD

1. `tests/test_branch_work.py`: RED для append/snapshot, отсутствия reindex, раннего сигнала без eager build, batch coalescing и budget/resume.
2. Минимальный GREEN индекс/source и coalescer; дополнительные RED до ошибок retry/поздних arrivals/fairness/непокрытых оснований.
3. RED boundary tests: реальный новый файл, exact same-key retry, конфликт/alias/oversize, failure после durable publish и до ack. GREEN Directory sink.
4. Реальный отдельный процесс на нейтральном входе: burst против немедленного одиночного обслуживания, interleaved arrivals, file readbacks; никаких default stores или моделей. Повторить под Python3.14.
5. Focused+full regression, self-review bounded work/literal inputs/no silent source fallback, актуализировать overview/results и existing Agentboard. Commit/push/readback только neutral code/docs.

Команда focused (из выбранного worktree; interpreter — disposable test env):

```sh
PYTHONPATH="$PWD/src" "$TEST_PYTHON" -m pytest -o addopts='' -q tests/test_branch_work.py tests/test_branch_work_sink.py tests/test_branch_collection.py tests/test_branch_collection_cli.py --tb=short
```

## Критерии

Нет новых связей — нет работы; одна настоящая связь достаточна для eligibility; burst не плодит очередь; capture/alias/retry не создают новизны. Изменения во время pending/выдачи сохраняются. Новая внутренняя связь не пропадает за старым ready prefix. Сбой сохраняет cursor/packet, повтор доставки возвращает тот же key/bytes. Чтение не вызывает step. Индексирование на каждом изменении не растёт с размером всего графа. Всё это — изолированный исполнимый механизм, не доказательство deployment/semantic efficacy.
