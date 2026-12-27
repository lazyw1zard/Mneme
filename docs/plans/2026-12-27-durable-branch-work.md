# Перезапуск без потери недосмотренного — план исполнения

> Исполняю сама: TDD, локальные spec/security review, реальные owned fixture-процессы. Без субагентов, моделей, live-переключений и служб; generic delegation template не применяется.

**Проверенный результат:** [README](../experiments/durable-branch-work/README.md) / [RESULTS](../experiments/durable-branch-work/RESULTS.md). 40new cases, full720PASS/1existing skip; реальные owned SIGKILL source/pending/output под3.11/3.14. Только isolated technical recovery; исходный план ниже сохранён как проверяемый контракт.

**Цель:** после остановки процесса восстановить необработанные сохранённые связи, прежнюю позицию прохода и точный неподтверждённый результат, не переписывая граф/очередь целиком при каждом изменении.

**Архитектура:** явный read-only append-only поток уже сохранённых native MnionConnection записей + собственные атомарно опубликованные технические work-receipts. Индекс/очередь остаются реконструируемой проекцией существующего CoalescingCollector. При старте — явный ограниченный replay, не скрытая горячая перестройка. Никакого нового семантического события/мниона или автоописания.

**Стек:** stdlib/Python/POSIX и текущие branch_collection/branch_work; SQLite и новые зависимости не нужны для первого проверенного recovery-среза.

## Мой проход

Я возвращаюсь после обрыва. Отсутствие сигнала в RAM не означает, что сохранённая связь обработана: источник и подтверждённая позиция позволяют найти пропущенный хвост. Если проход уже шёл, возвращаюсь к его snapshot/cursor. Если пакет уже принят, но ack не сохранился, возвращаю те же ключ и байты. Не заставляю модель восстанавливать это по истории чата.

## Контракт и пределы

- Новый `src/mnion/branch_recovery.py`: явный owned work-root, source_path и caller-known scopes. Create требует новый каталог; open не доверяет случайному существующему файлу. Нет default corpus, env-derived state или native hooks.
- Вход — только объявленный уже committed append-only поток native relation records. Его байты не меняются. Последующий production adapter обязан координировать момент успешной записи и routing; этот isolated reader не доказывает native post-write integration и не читает inline review-relations автоматически.
- Окно между source commit и signal закрывается повторным чтением ещё не принятого source-tail. Source-offset двигается только через принятый work-receipt. Alias/повторы не создают новую связность.
- Work-receipts — технические квитанции ingestion range / одного изменённого job / ack, не новые тела памяти. Они публикуются целиком в новые sequence-named файлы через существующий exclusive writer. Маленький проверенный head даёт обнаружение пропуска; он не разрешает переписать неизвестные данные.
- Никакой сериализации всего графа/очереди на каждый вход. Ingest хранит bounded диапазон/отпечаток исходных байтов; progress — один bounded cursor или готовый packet; ack — точный ключ и покрытие из packet. Предыдущие квитанции неизменны.
- Source identity и index identity сохраняются. Одинаковая версия не должна скрывать смену файла/усечение/неподдерживаемую мутацию. Начальная и replay-проверка сохраняют literal IDs/grounds/направления, включая Unicode separators в JSON-строках; разделитель JSONL — физический LF.
- После restart проекция в RAM восстанавливается из source+work receipts ограниченными явными порциями. Это cold-replay стоимость истории, не persistent indexed backend и не production startup SLA. Обычные reads не replay/repair и не вызывают сборку; состояние до catch-up явно недоступно/неполно.
- Один владелец, nonblocking owned process lock; параллельный writer не ждёт бесконечно. Новые записи в исходном потоке во время pending/выдачи подхватываются отдельно, старый snapshot не сбрасывается.
- Доставка принимает verifying sink. До внешнего вызова готовый packet/key уже записаны; ack фиксируется после успешной проверки. Cursor/technical delivery не означают branch-event/projection или авторское покрытие.
- До mkdir/replace проверять separation против source/explicit protected paths, resolved/file aliases, root containment. Managed metadata/lock/head не могут быть symlink/hardlink/чужим файлом. Unknown/corrupt bytes сохраняются; нет автоматического удаления/обнуления canonical источников.
- Live Mneme/store/config/gateway/Pulse/MCP не меняются. Реальные fault tests убивают только PID своего дочернего probe в новом scratch-root.

## TDD шаги

1. `tests/test_branch_recovery.py`: RED для source-gap/reopen, cursor/snapshot continuation, durable prepared packet, partial tail/ID retry/bounds. Минимальный GREEN source/controller/replay.
2. `tests/test_branch_recovery_boundaries.py`: RED для source replacement/truncation, unknown head/receipts, corruption/gaps и path alias/no-mutation. Не исправлять чужие/потерянные байты молча.
3. `tests/test_branch_recovery_process.py`: дочерний fixture печатает ровно marker, ждёт; parent проверяет его PID/живость и SIGKILL только ему. Три точки: source fsync до reconcile; сохранённый pending cursor; sink accepted до durable ack. Новый процесс восстанавливает и проверяет точные входные grounds/packet bytes, а не только счётчики.
4. Реальный нейтральный `docs/experiments/durable-branch-work/probe.py`, отдельные roots для Python3.11/3.14; explicit output, default-state canary и no-overwrite. Full regression/self-review, фактические результаты, overview/Agentboard, commit/push/readback.

Пример проверяемого поведения (не исполненный отчёт):

```python
work = DurableBranchWork.open(root, source_path=source, scopes=[scope])
while not work.recover(max_events=8, max_bytes=8 * 1024 * 1024)['ready']:
    pass  # explicit offline recovery, never a pre-turn reader
work.reconcile(max_rows=64)
result = work.step(verifying_sink, budget=3)
```

Успех — та же логическая недосмотренная работа/неподтверждённый packet после настоящего завершения процесса, без нового полного snapshot на каждую связь. Persistent SQL read backend, native callbacks, registry/reuse, durable branch increments/head и authorial coverage остаются последующими отдельными этапами.
