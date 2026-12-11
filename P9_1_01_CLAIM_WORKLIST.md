# P9.1-01: декомпозиция технических рекомендаций

Рабочая очередь по конкретным подпунктам аудита. Каждая запись — направление по ID, не обязательно атомарный тезис: составные предложения нужно разделять при сверке. OPEN не означает невозможность проверки. PARTIAL означает адресную сверку хотя бы части подпункта, но не закрывает его целиком; подтверждённые части и их источники находятся в P9_1_01_AUDIT_RECONCILIATION.md; остальные части остаются открытыми. СВЕРЕНО означает проверку ограниченной формулировки в строке, а не утверждение, что вся соответствующая запись каталога проверена; подробнее об источниках и оговорках см. реестр. Содержательные уточнения реестра имеют приоритет над исходным текстом подпункта: например, 62 m02 включает и отсутствие действия label, а 65 s03 не обещает бесконечное переподключение EventSource.

## Аудит 45: `q-backend-asyncio-concurrency` `j01`, `j02`, `m02`, `m03`, `s01`, `s02`, `s03`

- СВЕРЕНО **j01/j02-a**: вызов coroutine function создаёт coroutine object, который сам по себе не планируется. [Python 3.12](https://docs.python.org/3.12/library/asyncio-task.html#coroutines).
- СВЕРЕНО **j01/j02-b**: управление уступается при фактической приостановке; не приписывать её каждому `await`. [Python 3.12](https://docs.python.org/3.12/library/asyncio-task.html#awaitables).
- СВЕРЕНО **m02-a**: `cancel()` запрашивает отмену, `CancelledError` доставляется coroutine; после очистки его обычно пробрасывают. [Python 3.12](https://docs.python.org/3.12/library/asyncio-task.html#task-cancellation).
- СВЕРЕНО **m02-b**: подавление отмены может оставить `cancelled()` ложным и нарушить работу `TaskGroup`/timeout; это возможность, а не гарантия сбоя. [Task.cancel](https://docs.python.org/3.12/library/asyncio-task.html#asyncio.Task.cancel).
- СВЕРЕНО **m03**: уточнить, что отмену остальных в `TaskGroup` вызывает исключение, отличное от `CancelledError`. Источник: https://docs.python.org/3/library/asyncio-task.html#task-groups.
- СВЕРЕНО **s01-a**: `sleep(0)` приостанавливает задачу и использует оптимизированный путь; порядок других задач не гарантирован. [Python 3.11](https://docs.python.org/3.11/library/asyncio-task.html#sleeping).
- ОТЛОЖЕНО **s01-b**: `_ready` и `__sleep0()` не проверены по исходнику выбранной версии CPython; убрать из обязательного ответа. Если нужны, повторно проверить первоисточник этой версии.
- СВЕРЕНО **s02**: backpressure у `Queue(maxsize=N)`, когда заполненная очередь приостанавливает `put`. Источник: https://docs.python.org/3/library/asyncio-queue.html#asyncio.Queue.
- ОТЛОЖЕНО **s03-a**: конкретный I/O task может удерживать ресурс, но источник без примера не подтверждает, какой именно; не включать утверждение в эталон без заданного кода и его первоисточника.
- СВЕРЕНО **s03-b**: [debug mode](https://docs.python.org/3/library/asyncio-dev.html#debug-mode) фиксирует медленные callbacks, а [all_tasks](https://docs.python.org/3/library/asyncio-task.html#introspection) показывает незавершённые tasks. Это разные наблюдения; число pending не доказывает loop lag.

## Аудит 46: `q-backend-django-orm-and-queries` `j01`, `j02`, `m02`, `m03`, `s01`, `s02`, `s03`

- СВЕРЕНО **j01/s01-a**: обычные `list`/итерация заполняют кеш, срез невыполненного queryset и `repr` не заполняют полный кеш исходного queryset. [Django 5.2](https://docs.djangoproject.com/en/5.2/topics/db/queries/#when-querysets-are-not-cached). `iterator()` не кеширует на уровне queryset.
- СВЕРЕНО **j01/s01-b**: полностью вычисленный queryset позволяет `count()` использовать кеш; при незагруженном `exists()` с последующей загрузкой возможен дополнительный запрос. [Django 5.2 count](https://docs.djangoproject.com/en/5.2/ref/models/querysets/#count), [exists](https://docs.djangoproject.com/en/5.2/ref/models/querysets/#exists).
- СВЕРЕНО **j02**: исключение для явного `order_by()` без аргументов подтверждено для Django 6.1. Указать версию и синхронизировать альтернативу и evidence. Источник: https://docs.djangoproject.com/en/6.1/ref/models/querysets/#first.
- СВЕРЕНО **m02**: `annotate()` добавляет выражение на объект или группу, а группировка зависит от `values()` и порядка вызовов. Источник: https://docs.djangoproject.com/en/5.2/topics/db/aggregation/#order-of-annotate-and-values-clauses.
- СВЕРЕНО **m03**: сломанную транзакцию связывать с ошибкой БД, например `IntegrityError`. Ловить её снаружи вложенного `atomic`, после отката к savepoint. Источник: https://docs.djangoproject.com/en/5.2/topics/db/transactions/#controlling-transactions-explicitly.
- СВЕРЕНО **s02**: вычисление `select_for_update()` в autocommit на поддерживаемой СУБД вызывает `TransactionManagementError`. В SQLite блокировка не применяется. Источник: https://docs.djangoproject.com/en/5.2/ref/models/querysets/#select-for-update.
- СВЕРЕНО **s03**: `only/defer` могут вызвать дозагрузку отложенных полей. `values()` возвращает словари, исключённые поля автоматически не догружаются. Источник: https://docs.djangoproject.com/en/5.2/ref/models/querysets/#defer.

## Аудит 47: `q-backend-postgresql-indexes-and-transactions` `j01`, `m01–m03`, `s01–s03`

- СВЕРЕНО **j01-a**: HOT возможен при указанных условиях и не требует новых записей в обычных индексах. [PostgreSQL 18 §66.7](https://www.postgresql.org/docs/18/storage-hot.html). Убрать «каждый UPDATE обновляет индекс».
- СВЕРЕНО **j01-b**: индексы занимают место и имеют цену поддержки, но стоимость конкретной нагрузки нужно измерять. [PostgreSQL 18 §11.1](https://www.postgresql.org/docs/18/indexes-intro.html).
- СВЕРЕНО **m01**: индекс `(a,b)` может использоваться по `b`, в PostgreSQL 18 в том числе через skip scan, если это выгодно по статистике. Источник: https://www.postgresql.org/docs/18/indexes-multicolumn.html.
- СВЕРЕНО **m02**: снимок Repeatable Read берётся на первом операторе, не управляющем транзакцией. Источник: https://www.postgresql.org/docs/18/transaction-iso.html#XACT-REPEATABLE-READ.
- СВЕРЕНО **m03-a**: `EXPLAIN ANALYZE` исполняет оператор, включая DML. [PostgreSQL 18 EXPLAIN](https://www.postgresql.org/docs/18/sql-explain.html). Изоляция среды — мера проекта, не гарантия отката внешних эффектов.
- СВЕРЕНО **m03-b**: `loops` и actual rows помогают оценить реальное исполнение. [PostgreSQL 18 §14.1](https://www.postgresql.org/docs/18/using-explain.html); buffers проверять при соответствующей опции и версии.
- СВЕРЕНО **s01**: обычный VACUUM подготавливает место для повторного использования, ANALYZE обновляет статистику. [PostgreSQL 18 VACUUM](https://www.postgresql.org/docs/18/sql-vacuum.html), [routine vacuuming](https://www.postgresql.org/docs/18/routine-vacuuming.html). Не обещать возврат места ОС; autoanalyze имеет исключения, в том числе для partitioned parent.
- СВЕРЕНО **s02-a**: поддержка типа индекса и доступность нужных значений делают index-only scan физически возможным; выбирать план будет оптимизатор. [PostgreSQL 18 §11.9](https://www.postgresql.org/docs/18/indexes-index-only-scans.html).
- СВЕРЕНО **s02-b**: при отсутствии all-visible проверяется heap; выигрыш конкретного запроса измерять. [PostgreSQL 18 §11.9](https://www.postgresql.org/docs/18/indexes-index-only-scans.html).
- СВЕРЕНО **s03-a**: два участника, повысившие SHARE до ROW EXCLUSIVE на одной таблице, могут войти в deadlock. [PostgreSQL 18 LOCK](https://www.postgresql.org/docs/18/sql-lock.html). Это пример table-level, а не утверждение об идентичном сценарии каждого row lock.
- СВЕРЕНО **s03-b**: согласованный порядок и наиболее строгий нужный режим уменьшают риск; транзакцию после deadlock можно повторить. [PostgreSQL §13.3.4](https://www.postgresql.org/docs/18/explicit-locking.html#LOCKING-DEADLOCKS). Не обещать полного устранения всех deadlocks.

## Аудит 48: `q-backend-rest-api-http-and-idempotency` `j01–j03`, `m01–m03`, `s01–s03`

- СВЕРЕНО **j01**: safe относится к семантике запрошенного действия, побочные эффекты вроде логирования допустимы. Источник: https://www.rfc-editor.org/rfc/rfc9110.html#section-9.2.1.
- СВЕРЕНО **j02**: класс статуса сам по себе не устанавливает безопасность повтора; учитывать идемпотентность и контракт клиента. [RFC 9110 §9.2.2](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.2.2).
- СВЕРЕНО **j03**: PUT задаёт создание или замену состояния ресурса; повторный идемпотентный запрос может дать другой ответ, сохраняя предполагаемый эффект. [RFC 9110 §§9.2.2, 9.3.4](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.3.4). Не гарантировать одинаковый статус или тело.
- СВЕРЕНО **m01/s01-a**: [Internet-Draft -09 §§2.4–2.7](https://www.ietf.org/archive/id/draft-ietf-httpapi-idempotency-key-header-09.html#section-2.6) различает повтор завершённой операции и конкурентный запрос, допускает fingerprint; документ не является RFC.
- ОТЛОЖЕНО **m01/s01-b**: атомарное резервирование ключа, эффект и проверка разных payload не доказаны draft; не представлять их как требование стандарта или exactly-once. Можно описать их как отдельный локальный контракт БД с заданной областью, сроком и сбоями; внешние эффекты требуют отдельного доказательства.
- СВЕРЕНО **m02**: PATCH применяет документ изменений определённого формата. Он может менять коллекцию или выполнять операции, выходящие за обновление полей. Источник: https://www.rfc-editor.org/rfc/rfc5789.html#section-2.
- СВЕРЕНО **m03/s03-a**: `If-Match` использует сильное сравнение entity tags. [RFC 9110 §13.1.1](https://www.rfc-editor.org/rfc/rfc9110.html#section-13.1.1).
- ОТЛОЖЕНО **m03/s03-b**: RFC не доказывает конкретную реализацию атомарной проверки и блокировок. Без явно заданной СУБД, транзакции и модели отказов не делать универсальных утверждений о блокировке читателей; фиксировать и проверять отдельный пример реализации.
- СВЕРЕНО **s02**: `Retry-After` в 429 необязателен. Источник: https://www.rfc-editor.org/rfc/rfc6585.html#section-4.

## Аудит 49: `q-backend-redis-data-structures` `m02`, `m03`, `s02`, `s03`

- СВЕРЕНО **m02-a**: TTL и eviction — разные механизмы. [EXPIRE](https://redis.io/docs/latest/commands/expire/), [eviction](https://redis.io/docs/latest/develop/reference/eviction/).
- СВЕРЕНО **m02-b**: устойчивость к потере данных зависит от выбранного режима persistence и отказов, например AOF everysec может потерять данные. [Redis persistence](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/#how-durable-is-the-append-only-file). Выбор источника истины — проектное решение, не свойство продукта без конфигурации.
- СВЕРЕНО **m03**: между командами `EXEC` другой клиент не вклинивается, но ошибка при постановке в очередь и ошибка исполнения обрабатываются по-разному. Ошибка исполнения не даёт rollback уже применённых команд. Источник: https://redis.io/docs/latest/develop/using-commands/transactions/#errors-inside-a-transaction.
- СВЕРЕНО **s02-a**: многоключевая команда с ключами разных слотов вызывает CROSSSLOT; MOVED и ASK обозначают разные ситуации маршрутизации. [Redis errors](https://redis.io/docs/latest/develop/reference/errors/all/redis/#clusters).
- СВЕРЕНО **s02-b**: hash tag определяется правилами скобок и непустой подстроки; `foo{}{bar}` хешируется целиком. [Redis Cluster](https://redis.io/docs/latest/operate/oss_and_stack/reference/cluster-spec/#hash-tags).
- СВЕРЕНО **s03**: при `noeviction` на лимите отклоняются команды, добавляющие данные; `volatile-*` ведёт себя как noeviction при отсутствии подходящих ключей. [Redis eviction](https://redis.io/docs/latest/develop/reference/eviction/). Не обобщать на любую аллокацию и все записи.

## Аудит 50: `q-backend-fastapi-request-handling` `j01–j03`, `m02`, `s01`, `s02`

- СВЕРЕНО **j01**: path-параметр обязателен, default может сделать необязательным query-параметр. Источник: https://fastapi.tiangolo.com/tutorial/path-params-numeric-validations/#order-the-parameters-as-you-need.
- СВЕРЕНО **j02**: для FastAPI 0.115.12, JSON-тела в маршруте с body field и стандартного обработчика ошибка декодирования превращается в 422 до вызова endpoint. Другие ошибки разбора и обработчики могут давать иной ответ; отличать JSON, не отвечающий схеме. [Routing](https://github.com/fastapi/fastapi/blob/0.115.12/fastapi/routing.py#L245-L290) и [default handler](https://github.com/fastapi/fastapi/blob/0.115.12/fastapi/exception_handlers.py#L20-L28).
- СВЕРЕНО **j03**: кеш действует по умолчанию в рамках графа зависимостей запроса. Для конкретного использования можно указать `use_cache=False`. Источник: https://fastapi.tiangolo.com/tutorial/dependencies/sub-dependencies/#using-the-same-dependency-multiple-times.
- СВЕРЕНО **m02-a**: `response_model` фильтрует обычный возвращённый результат. [FastAPI response model](https://fastapi.tiangolo.com/tutorial/response-model/).
- СВЕРЕНО **m02-b**: готовый `Response` возвращается напрямую без этой фильтрации. [FastAPI](https://fastapi.tiangolo.com/advanced/response-directly/#return-a-response). Защита полей до возврата — требование к проектируемому endpoint.
- СВЕРЕНО **s01-a**: workers — отдельные процессы. [FastAPI workers](https://fastapi.tiangolo.com/deployment/server-workers/).
- ОТЛОЖЕНО **s01-b**: точное создание и разделение пула определяется кодом lifespan и процессной моделью, а не только страницей workers. Задать конкретный код и контекст до формулирования обязательного ответа.
- СВЕРЕНО **s02-a**: ошибки запроса и ответа различаются как `RequestValidationError` и `ResponseValidationError` в FastAPI 0.115.12. [FastAPI routing](https://github.com/fastapi/fastapi/blob/0.115.12/fastapi/routing.py#L143-L178).
- ОТЛОЖЕНО **s02-b**: фиксированный статус и обработка любого внутреннего Pydantic error не следуют из этого фрагмента; указать исключение, версии и handlers либо не включать в эталон.

## Аудит 51: `q-backend-python-types-and-objects` `j02`, `m01`, `m02`, `s01`, `s02`

- СВЕРЕНО **j02**: `is` проверяет идентичность. Убрать «сравнивает адреса» из дескриптора языка. Источник: https://docs.python.org/3/reference/expressions.html#is-not.
- СВЕРЕНО **m01**: `deepcopy` использует memo и пользовательские механизмы копирования; не обещать глубокое копирование каждого объекта. [Python copy](https://docs.python.org/3/library/copy.html#copy.deepcopy). Для произвольного `__deepcopy__` не гарантировать сохранение всех общих ссылок; проверять конкретный класс.
- СВЕРЕНО **m02**: изменяемый объект с identity hash может быть хешируемым, собственное равенство влияет на hash. [Python data model](https://docs.python.org/3/reference/datamodel.html#object.__hash__). Изменение вопроса — проектная формулировка; не делать вывод «изменяемый значит нехешируемый».
- СВЕРЕНО **s01**: `__init__` вызывается, если `__new__` вернул экземпляр `cls`, в том числе его подкласса. Источник: https://docs.python.org/3/reference/datamodel.html#object.__new__.
- СВЕРЕНО **s02-a**: `super()` продолжает поиск после указанного класса по MRO. [Python super](https://docs.python.org/3/library/functions.html#super).
- ОТЛОЖЕНО **s02-b**: выполнение каждого метода ровно один раз зависит от конкретного примера и кооперативности всех участников; без него исключить безусловное требование из эталона.

## Аудит 52: `q-backend-sql-queries-and-joins` `j03`, `m03`, `s01`, `s03`

- СВЕРЕНО **j03**: кроме ключей группировки и агрегатов PostgreSQL допускает функционально зависимые столбцы, например при группировке по PK таблицы. Источник: https://www.postgresql.org/docs/18/sql-select.html#SQL-GROUPBY.
- СВЕРЕНО **m03**: `IN` допускает список и подзапрос. [PostgreSQL 18 список](https://www.postgresql.org/docs/18/functions-comparisons.html#FUNCTIONS-COMPARISONS-IN-SCALAR), [подзапрос](https://www.postgresql.org/docs/18/functions-subquery.html#FUNCTIONS-SUBQUERY-IN). Выбор по измеренному плану — проектное решение; отдельно задавать NULL для NOT IN.
- СВЕРЕНО **s01**: `OVER()` допустим без `PARTITION BY` и `ORDER BY`; для фильтрации в PostgreSQL использовать подзапрос или CTE. Источник: https://www.postgresql.org/docs/18/tutorial-window.html.
- СВЕРЕНО **s03**: `NOT IN` с подзапросом и NULL зависит от обеих сторон и пустоты набора. [PostgreSQL 18 §9.24.3](https://www.postgresql.org/docs/18/functions-subquery.html#FUNCTIONS-SUBQUERY-NOTIN); `IS NOT DISTINCT FROM` имеет null-safe семантику [§9.2](https://www.postgresql.org/docs/18/functions-comparison.html). Задать результат для NULL слева и пустого набора в примере; не считать конструкции эквивалентными без условий.

## Аудит 53: `q-backend-docker-images-and-containers` `j01–j03`, `s02`, `s03`

- СВЕРЕНО **j01**: контейнер может быть создан, запущен или остановлен. Источник: https://docs.docker.com/reference/cli/docker/container/ls/#format-the-output---format.
- СВЕРЕНО **j02**: metadata-инструкции не создают файловый слой; входы COPY влияют на cache, поэтому в подходящем Dockerfile файлы зависимостей копируют раньше исходников. [Docker layers](https://docs.docker.com/engine/storage/drivers/#images-and-layers), [cache example](https://docs.docker.com/learn/content/how-image-layers-and-the-build-cache-work/). Эффект зависит от реальных входов и builder.
- СВЕРЕНО **j03**: `-p` публикует порт хоста; Docker на Linux с обычной bridge-сетью допускает доступ хоста к IP контейнера без публикации. [Docker bridge](https://docs.docker.com/engine/network/drivers/bridge/). Не переносить на все режимы сети и Docker Desktop.
- СВЕРЕНО **s02-a**: теги изменяемы, digest фиксирует конкретный образ. [Docker](https://docs.docker.com/build/building/best-practices/#pin-base-image-versions).
- СВЕРЕНО **s02-b**: фиксация базового образа сама по себе не фиксирует остальные входы и платформу; требование контролировать их — проектное условие воспроизводимости, не обещание идентичности результата по одному кешу. [Docker cache](https://docs.docker.com/build/cache/invalidation/).
- СВЕРЕНО **s03-a**: удаление в более позднем слое не удаляет содержимое прежнего. [Docker images and layers](https://docs.docker.com/engine/storage/drivers/#images-and-layers).
- СВЕРЕНО **s03-b**: secret mount предназначен для временной передачи секрета, ARG/ENV не подходят для этого. [Docker build secrets](https://docs.docker.com/build/building/secrets/). Не обещать отсутствие секретов в логах, артефактах и build cache без отдельной проверки команды и экспорта.

## Аудит 54: `q-backend-git-branches-and-merge` `j02`, `m01`, `m03`, `s01`

- СВЕРЕНО **j02**: merge может быть fast-forward, отразить это и в альтернативе. Источник: https://git-scm.com/docs/git-merge#Documentation/git-merge.txt---ff.
- СВЕРЕНО **m01-a**: Git демонстрирует маркеры при текстовом конфликте. [git-merge](https://git-scm.com/docs/git-merge#_true_merge).
- СВЕРЕНО **m01-b**: `git add --resolved` может отметить unmerged paths без маркеров, включая binary и удаления. [git-add --resolved](https://git-scm.com/docs/git-add#Documentation/git-add.txt---resolved). Конкретное разрешение rename/delete зависит от выбранного результата; не предписывать одну команду для всех случаев.
- СВЕРЕНО **m03-a**: `merge --squash` подготавливает изменения для обычного commit без записи merge commit. [git-merge](https://git-scm.com/docs/git-merge#Documentation/git-merge.txt---squash).
- СВЕРЕНО **m03-b**: interactive rebase умеет объединять коммиты и переписывает выбранную историю. [git-rebase: interactive](https://git-scm.com/docs/git-rebase#_interactive_mode). Дальнейший push и его разрешённость зависят от состояния удалённой ветки и policy; `merge --squash` не является тем же действием.
- СВЕРЕНО **s01**: merge base — лучший общий предок, при criss-cross их может быть несколько. [git-merge-base](https://git-scm.com/docs/git-merge-base#_discussion). Сценарий с графом — проектное решение, которое нужно проверить при подготовке вопроса.

## Аудит 55: `q-backend-architecture-component-boundaries` `m02`, `s02`, `s03`

- СВЕРЕНО **m02-a**: messaging ослабляет временную связанность сервисов и вносит зависимость от брокера и обработки. [Messaging pattern](https://microservices.io/patterns/communication-style/messaging.html).
- ОТЛОЖЕНО **m02-b**: конкретная доступность, fallback и поведение переполненной очереди зависят от реализации; сформулировать их как явные условия сценария, не обещать автоматически.
- СВЕРЕНО **s02**: [shared database pattern](https://microservices.io/patterns/data/shared-database.html) описывает связанность сервисов через общие таблицы и схемы. Общий сервер без общего владения таблицами не доказывает этот сценарий; состав изменения и координацию релизов задать явно.
- СВЕРЕНО **s03-a**: major version в REST URI — политика Google, не универсальный HTTP-стандарт. [AIP-185](https://google.aip.dev/185).
- СВЕРЕНО **s03-b**: совместимость оценивается направлением старый клиент/новый сервер; допустимость дополнительного поля зависит от клиента. [AIP-180](https://google.aip.dev/180). Проверка конкретной реализации — отдельное условие.

## Аудит 61: `q-frontend-accessibility-accessible-elements` `j01`, `m02`, `m03`, `s01–s03`

- СВЕРЕНО **j01**: функциональный `alt` нужен, если изображение вносит необходимую часть имени ссылки или кнопки. При соседнем тексте с тем же именем изображение может получить пустой `alt`. Источник: https://www.w3.org/WAI/tutorials/images/functional/.
- СВЕРЕНО **m02-a**: WCAG 2.2 определяет 4,5:1 для текста и 3:1 для крупного текста с исключениями. [§1.4.3](https://www.w3.org/TR/2024/REC-WCAG22-20241212/#contrast-minimum).
- СВЕРЕНО **m02-b**: 3:1 для необходимых визуальных признаков и значимых частей графики имеет исключения, включая inactive components. [§1.4.11](https://www.w3.org/TR/2024/REC-WCAG22-20241212/#non-text-contrast).
- СВЕРЕНО **m03**: возвращать фокус на инициатор, а если он исчез или следующий логический шаг другой — в предусмотренную точку. Источник: https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/.
- СВЕРЕНО **s01**: `assertive` задаёт высокий приоритет, фактическое прерывание зависит от AT. Отдельно оговорить поведение `role=alert`. Источник: https://www.w3.org/TR/wai-aria-1.2/#alert.
- СВЕРЕНО **s02**: уровни WCAG кумулятивны; условия распространяются на целые страницы и полные процессы. [WCAG 2.2 §5.2](https://www.w3.org/TR/2024/REC-WCAG22-20241212/#conformance-reqs). Не приравнивать отдельную автоматическую проверку к соответствию.
- СВЕРЕНО **s03**: APG содержит примеры реализации. Они служат исходной точкой, которую проверяют в целевом браузере и AT. Источник: https://www.w3.org/WAI/ARIA/apg/about/at-support-tables/#perform-your-own-tests.

## Аудит 62: `q-frontend-html-semantics` `m01`, `m02`, `s03`

- СВЕРЕНО **m01**: `header/footer` дают `banner/contentinfo` в соответствующем контексте страницы. Внутри секции те же элементы могут не быть landmarks. Источник: https://www.w3.org/TR/html-aria/#el-header.
- СВЕРЕНО **m02**: активация `label` зависит от платформы: может активировать, фокусировать или не выполнить действия. [HTML Standard](https://html.spec.whatwg.org/multipage/forms.html#the-label-element).
- СВЕРЕНО **s03-a**: явно связанный скрытый узел может участвовать в имени согласно правилам traversal. [AccName 1.2 §4.3.2](https://www.w3.org/TR/accname-1.2/#computation-steps).
- ОТЛОЖЕНО **s03-b**: сравнение произвольных режимов visually hidden требует конкретного DOM/CSS и пошаговой проверки алгоритма; не переносить результат на все способы скрытия.

## Аудит 63: `q-frontend-css-layout` `j02`, `m02`, `s01`, `s02`

- СВЕРЕНО **j02**: ограничения `width/height` не распространяются на inline replaced elements как на non-replaced inline. [CSS 2.2 §§10.2–10.3.2](https://www.w3.org/TR/CSS22/visudet.html#the-width-property), [§10.5–10.6.2](https://www.w3.org/TR/CSS22/visudet.html#the-height-property). Не обобщать на каждый элемент и режим layout.
- СВЕРЕНО **m02**: containing block для `absolute` может задать и статический предок с `transform`, `contain` и рядом других свойств. Контекст наложения проверяется отдельно. Источник: https://www.w3.org/TR/css-position-3/#def-cb.
- СВЕРЕНО **s01-a**: правило смешанных схлопывающихся margins учитывает наибольший положительный и наибольший модуль отрицательного. [CSS 2.2 §8.3.1](https://www.w3.org/TR/CSS22/box.html#collapsing-margins).
- СВЕРЕНО **s01-b**: `overflow: clip` сам не создаёт formatting context, но вычисление зависит от обеих осей. [CSS Overflow 3](https://www.w3.org/TR/css-overflow-3/#valdef-overflow-clip).
- ОТЛОЖЕНО **s01-c**: соседние внешние отступы и тип BFC нужно вывести из конкретного дерева и стилей; не обещать отсутствие схлопывания для любого внешнего соседа.
- СВЕРЕНО **s02-a**: min-content inline size учитывает доступные soft wrap opportunities. [CSS Sizing 3](https://www.w3.org/TR/css-sizing-3/#min-content-inline-size).
- СВЕРЕНО **s02-b**: `1fr` вне `minmax` подразумевает automatic minimum; `minmax(0,1fr)` меняет минимум track. [CSS Grid 1](https://www.w3.org/TR/css-grid-1/#fr-unit). Устранение переполнения содержимого зависит от его стилей; сравнение с длинным словом — сценарий для проверки.

## Аудит 64: `q-frontend-react-components-and-state` `j01–j03`, `m02`, `s02`

- СВЕРЕНО **j01**: state — снимок данного рендера; `memo` может пропускать повторный рендер при неизменных props без гарантии. [State snapshot](https://react.dev/learn/state-as-a-snapshot), [memo](https://react.dev/reference/react/memo). Не утверждать, что изменение props само по себе всегда или никогда вызывает render.
- СВЕРЕНО **j02**: setter ставит обновление в очередь, React может пропустить одинаковое значение по `Object.is`; мутированный объект с прежней ссылкой может не вызвать обновление. [React useState](https://react.dev/reference/react/useState#setstate). Не утверждать, что React всегда избегает вызова компонента.
- СВЕРЕНО **j03-a**: отсутствие key в примере вызывает предупреждение; случайный ключ при render пересоздаёт элементы и может терять ввод. [React](https://react.dev/learn/rendering-lists#rules-of-keys).
- ОТЛОЖЕНО **j03-b**: документация не гарантирует отсутствие предупреждения для каждого нестабильного key; не использовать отсутствие предупреждения как обязательное свойство.
- СВЕРЕНО **m02**: указать все реактивные зависимости. Cleanup выполняется перед повторным setup и при размонтировании, Strict Mode в разработке добавляет цикл setup/cleanup. Источник: https://react.dev/reference/react/useEffect#parameters.
- СВЕРЕНО **s02**: updater получает предыдущее значение из очереди. Проверять это на нескольких обновлениях в одном обработчике. Источник: https://react.dev/learn/queueing-a-series-of-state-updates.

## Аудит 65: `q-frontend-http-rest-data-exchange` `j01`, `m01`, `m03`, `s01`, `s03`

- СВЕРЕНО **j01**: HTTP/1.1 имеет start line, headers и необязательное тело; иные версии не описывать автоматически тем же wire format. [RFC 9112 §2.1](https://www.rfc-editor.org/rfc/rfc9112.html#section-2.1). Выбор формулировки вопроса — policy.
- СВЕРЕНО **m01-a**: preflight использует OPTIONS с origin и проверяемым методом/необходимыми заголовками; существует отдельный кеш preflight. [Fetch §3.3](https://fetch.spec.whatwg.org/#cors-protocol).
- СВЕРЕНО **m01-b**: credentials и ответ сервера проверяются по правилам Fetch и CORS, сам preflight не включает credentials. [Fetch §3.3.5](https://fetch.spec.whatwg.org/#cors-protocol-and-credentials). Не гарантировать одинаковую политику cookies во всех браузерах.
- СВЕРЕНО **m03/s01-a**: credentials mode влияет на CORS-запрос и обработку ответа. [Fetch §3.3.5](https://fetch.spec.whatwg.org/#cors-protocol-and-credentials).
- ОТЛОЖЕНО **m03/s01-b**: правила SameSite и Secure конкретной редакции cookie-спецификации ранее не сопоставлены с конкретным сценарием; задать origin/site и cookie-атрибуты, затем проверить первоисточник, либо исключить эти атрибуты из обязательного ответа.
- ОТЛОЖЕНО **m03/s01-c**: утверждение «CORS никогда не помогает против CSRF» слишком широко: non-simple header и строгая CORS policy могут быть частью защиты. Без конкретной модели не обещать защиту и не отвергать её категорически; нужна проверка первоисточника выбранного механизма.
- СВЕРЕНО **s03-a**: [RFC 9112 §9.3](https://www.rfc-editor.org/rfc/rfc9112.html#section-9.3) допускает persistent соединения HTTP/1.1; это не гарантия переиспользования каждого соединения.
- СВЕРЕНО **s03-b**: [HTML EventSource](https://html.spec.whatwg.org/multipage/server-sent-events.html#the-eventsource-interface) предусматривает восстановление в указанных случаях, но не при закрытии или fatal error. WebSocket send описан [отдельно](https://websockets.spec.whatwg.org/#dom-websocket-send); автоматическое восстановление не предполагать без контракта клиента.

## Аудит 66: `q-frontend-javascript-events-and-promises` `j01`, `j03`, `s02`

- СВЕРЕНО **j01**: dispatch устанавливает AT_TARGET для цели; при `bubbles=false` обратный проход по предкам пропускается. [DOM Standard](https://dom.spec.whatwg.org/#concept-event-dispatch). Не путать target phase с отсутствием capture на предках.
- СВЕРЕНО **j03-a**: HTML ставит Promise jobs в очередь microtasks. [HTML](https://html.spec.whatwg.org/multipage/webappapis.html#hostenqueuepromisejob).
- ОТЛОЖЕНО **j03-b**: полный порядок конкретного таймера и promise с учётом host event loop здесь не сверен; без зафиксированного кода и host не требовать универсальный порядок. Pending promise отдельно не обещает готовности до таймера.
- СВЕРЕНО **s02-a**: Fetch использует abort reason, при отсутствии подходящей причины предусмотрен AbortError. [Fetch abort](https://fetch.spec.whatwg.org/#abort-fetch).
- ОТЛОЖЕНО **s02-b**: прекращение клиентского ожидания не доказывает отмену уже произведённого серверного эффекта; серверный сценарий и его контракт определить отдельно.

## Аудит 67: `q-frontend-build-modules-and-bundlers` `j02`, `m01`, `m02`, `s01`

- СВЕРЕНО **j02-a**: ECMAScript определяет граф source text modules и его связывание. [ECMA-262 16th §16.2.1.7](https://www.ecma-international.org/wp-content/uploads/ECMA-262_16th_edition_june_2025.pdf#page=403). Не обещать простой порядок исполнения циклов и top-level await.
- СВЕРЕНО **j02-b**: code splitting для динамического импорта описан webpack как функция сборщика. [webpack](https://webpack.js.org/guides/code-splitting/#dynamic-imports); необходимость бандлера для конкретного проекта — решение с заданными целевыми средами.
- СВЕРЕНО **m01-a**: `import()` возвращает promise загрузки/оценки модуля; конкретный chunk является решением сборщика. [ECMAScript import()](https://tc39.es/ecma262/#sec-import-calls).
- СВЕРЕНО **m01-b**: webpack использует dynamic import для code splitting. [webpack](https://webpack.js.org/guides/code-splitting/#dynamic-imports); отдельный chunk не является гарантией синтаксиса JavaScript.
- СВЕРЕНО **m02**: `usedExports` и `sideEffects` — разные оптимизации webpack. [webpack](https://webpack.js.org/guides/tree-shaking/#clarifying-tree-shaking-and-sideeffects). Не объявлять production mode универсальным условием для всех сборщиков.
- СВЕРЕНО **s01-a**: Node ESM предоставляет создание require через `module.createRequire()`. [Node ESM](https://nodejs.org/api/esm.html#no-require-exports-or-moduleexports).
- ОТЛОЖЕНО **s01-b**: в браузере зависит от конкретного host/bundler; без заданной среды не переносить Node API на браузер. Пример с бандлером проверять отдельно.

## Аудит 68: `q-frontend-browser-rendering` `m01`, `m02`, `s01`

- СВЕРЕНО **m01-a**: внешний module script без async выполняется после разбора и `defer` на него не влияет. [HTML script](https://html.spec.whatwg.org/multipage/scripting.html#the-script-element).
- ОТЛОЖЕНО **m01-b**: точная таблица classic parser-inserted script с async/defer зависит от конкретных атрибутов и источника; без её сверки ограничить эталон явно заданным примером.
- СВЕРЕНО **m02**: [Chrome: forced synchronous layouts](https://web.dev/articles/avoid-large-complex-layouts-and-layout-thrashing#avoid_forced_synchronous_layouts) показывает принудительный layout при чтении после записи и группировку чтений/записей. Не обещать, что один `requestAnimationFrame` предотвращает любой forced layout.
- СВЕРЕНО **s01-a**: DevTools позволяет исследовать слои. [Chrome DevTools](https://developer.chrome.com/docs/devtools/performance/reference#layers).
- ОТЛОЖЕНО **s01-b**: конкретный путь transform/opacity и цена слоёв зависят от браузера, свойств и содержимого; этот источник не гарантирует отсутствие layout/paint. Требовать измерение заданного примера, не универсальный результат.

## Аудит 69: `q-frontend-typescript-typing` `j01`, `j03`, `s01`, `s03`

- СВЕРЕНО **j01**: в простом примере `const count = 0` получает литеральный тип, `let count = 0` — расширенный number. [TypeScript 2.1](https://www.typescriptlang.org/docs/handbook/release-notes/typescript-2-1.html#better-inference-for-literal-types). Явная аннотация и контекст могут изменять пример.
- СВЕРЕНО **j03**: union допускает значение любого из членов, структурная совместимость может допускать пересечение. [TypeScript union](https://www.typescriptlang.org/docs/handbook/2/everyday-types.html#union-types), [compatibility](https://www.typescriptlang.org/docs/handbook/type-compatibility.html). Выбрать явно размеченный пример для narrowing.
- СВЕРЕНО **s01**: распределение условного типа по union появляется у проверяемого голого параметра `T`; `[T] extends [U]` подавляет распределение. Добавить оба примера в эталон. Источник: https://www.typescriptlang.org/docs/handbook/2/conditional-types.html#distributive-conditional-types.
- СВЕРЕНО **s03-a**: module augmentation ограничен существующими declarations и не добавляет default export. [TypeScript handbook](https://www.typescriptlang.org/docs/handbook/declaration-merging.html#module-augmentation).
- ОТЛОЖЕНО **s03-b**: эффект конкретного augmentation на runtime нельзя выводить из одного объявления; без исполняемого примера не утверждать, что метод уже реализован.

## Аудит 70: `q-frontend-testing-ui-tests` `j02`, `s02` и `q-qa-ui-automation-selector-stability` `m01`, `s02`

- СВЕРЕНО **role/name**: role locator не заменяет проверку доступности. [Playwright](https://playwright.dev/docs/locators#locate-by-role).
- СВЕРЕНО **description**: `aria-describedby` участвует в вычислении описания, отличного от имени. [AccName §4.2](https://www.w3.org/TR/accname-1.2/#description-computation). Проверку клавиатуры и фокуса предусмотреть отдельно как критерий тестового сценария.

## Аудит 76: `q-qa-api-contract-testing` `m01`, `m02`, `s01`, `s02`

- СВЕРЕНО **m01**: `format` в JSON Schema 2020-12 по умолчанию может быть аннотацией. Проверка форматов зависит от диалекта и валидатора. Источник: https://json-schema.org/draft/2020-12/json-schema-validation#section-7.2.
- СВЕРЕНО **m02-a**: Pact описывает контракт consumer и его проверку provider. [How Pact works](https://docs.pact.io/getting_started/how_pact_works/#provider-verification).
- ОТЛОЖЕНО **m02-b**: термины «интеграционный тест» и «контрактный тест» не имеют единственной заданной гранулярности в этом источнике; не требовать как универсальное определение запрет тестировать пару компонентов.
- СВЕРЕНО **s01**: брокер хранит контракты и результаты; блокирует выпуск правило CI, например `can-i-deploy` для целевых версий. Источник: https://docs.pact.io/pact_broker/overview/#can-i-deploy.
- СВЕРЕНО **s02**: совместимость старого клиента с новым сервером — направленная policy. [AIP-180](https://google.aip.dev/180). Проверка строгого клиента на новом ответе — проектный пример; не гарантировать совместимость добавленного поля с произвольным клиентом.

## Аудит 77: `q-qa-sql-data-verification` `j03`, `m03`, `s01–s03`

- СВЕРЕНО **j03**: LEFT JOIN добавляет NULL правой стороны при несовпадении. [PostgreSQL 18 §7.2](https://www.postgresql.org/docs/18/queries-table-expressions.html#QUERIES-JOIN). Для проверки отсутствия совпадения использовать правое поле, гарантированно NOT NULL, либо `NOT EXISTS` с тем же явно заданным predicate; nullable поле может дать ложноположительный результат.
- СВЕРЕНО **m03/s01-a**: в PostgreSQL Read Committed берёт snapshot оператора, Repeatable Read — первого не управляющего транзакцией оператора. [PostgreSQL 18 §13.2](https://www.postgresql.org/docs/18/transaction-iso.html).
- ОТЛОЖЕНО **m03/s01-b**: стабильность чтения реплики зависит от границ транзакции и реализации, а не одного слова «реплика». Нужен конкретный engine и сценарий; не засчитывать реплику как гарантию snapshot.
- СВЕРЕНО **s02-a**: `EXCEPT` удаляет дубликаты, `EXCEPT ALL` сохраняет разность кратностей. [PostgreSQL 18 SELECT](https://www.postgresql.org/docs/18/sql-select.html#SQL-EXCEPT). Два направления проверяют равенство мультимножеств для выбранных столбцов.
- СВЕРЕНО **s02-b**: `IS NOT DISTINCT FROM` сравнивает NULL как значение. [PostgreSQL §9.2](https://www.postgresql.org/docs/18/functions-comparison.html).
- ОТЛОЖЕНО **s02-c**: приведённые источники не сопоставляют полностью NULL в EXCEPT с `NOT EXISTS` для конкретного запроса; не утверждать эквивалентность. Задать наборы с NULL и дубликатами и проверить семантику до формирования эталона.
- СВЕРЕНО **s03**: «ноль нарушений — PASS» относится к стандартному порогу dbt. С кастомными `warn_if/error_if` прогон может завершиться предупреждением или успехом при ненулевом числе нарушений. Источник: https://docs.getdbt.com/reference/resource-configs/severity.

## Аудит 78: `q-qa-pytest-fixtures` `j02`, `m02`, `s01`

- СВЕРЕНО **j02**: после успешного `yield` очистка идёт при завершении scope, в том числе после упавшего теста. Источник: https://docs.pytest.org/en/8.0.x/how-to/fixtures.html#yield-fixtures-recommended.
- СВЕРЕНО **m02**: `request.param` читает параметр внутри фикстуры, тест получает результат фикстуры. Источник: https://docs.pytest.org/en/8.0.x/how-to/fixtures.html#parametrizing-fixtures.
- СВЕРЕНО **s01**: код после `yield` не выполняется, если эта фикстура упала до `yield`; уже успешно поднятые фикстуры финализируются. Регистрировать cleanup после каждого успешного изменения состояния или разбивать setup на отдельные фикстуры. Удалить совет дублировать очистку. Источник: https://docs.pytest.org/en/8.0.x/how-to/fixtures.html#handling-errors-for-yield-fixture.

## Аудит 79: `q-qa-python-fundamentals` `j02`, `m03`, `s02`, `s03`

- СВЕРЕНО **j02**: обязательные keyword-only параметры могут следовать за keyword-only параметрами с default. Указать, что порядок в примере относится к позиционным параметрам. Источник: https://docs.python.org/3/reference/compound_stmts.html#function-definitions.
- СВЕРЕНО **m03**: после успешного `__enter__` вызывается `__exit__`; освобождение конкретного ресурса определяется контрактом менеджера. Источник: https://docs.python.org/3/reference/compound_stmts.html#the-with-statement.
- СВЕРЕНО **s02**: переопределение `__eq__` в классе без явно сохранённого или заданного `__hash__` обычно даёт `__hash__ = None`. Говорить о хешируемости экземпляра. Источник: https://docs.python.org/3/reference/datamodel.html#object.__hash__.
- СВЕРЕНО **s03-a**: free-threaded сборка может работать с GIL либо без него; неподдерживающее расширение может его включить. [Python free threading](https://docs.python.org/3/howto/free-threading-python.html#the-global-interpreter-lock-in-free-threaded-python).
- СВЕРЕНО **s03-b**: `asyncio.to_thread` может применять C-расширения, отпускающие GIL, и для CPU-bound работы. [Python 3.12](https://docs.python.org/3.12/library/asyncio-task.html#asyncio.to_thread). Выбрать конкретный сценарий, не гарантировать ускорение.

## Аудит 80: `q-qa-http-methods-and-statuses` `j01–j03`, `m02`, `m03`, `s01–s03`

- СВЕРЕНО **j01/s02**: safe относится к запрошенному действию, идемпотентность — к предполагаемому эффекту повторов. [RFC 9110 §§9.2.1–9.2.2](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.2).
- СВЕРЕНО **j02**: класс 3xx шире перенаправления на другой URL, пример — 304. Источник: https://www.rfc-editor.org/rfc/rfc9110.html#section-15.4.5.
- СВЕРЕНО **j03**: 201 может указывать созданный ресурс через `Location` или через URI запроса; 204 исключает содержимое. Источник: https://www.rfc-editor.org/rfc/rfc9110.html#section-15.3.2.
- СВЕРЕНО **m02-a**: 401 требует challenge. [RFC 9110 §15.5.2](https://www.rfc-editor.org/rfc/rfc9110.html#section-15.5.2).
- СВЕРЕНО **m02-b**: 403 не требует наличия credentials, сервер может скрыть ресурс 404. [RFC 9110 §15.5.4](https://www.rfc-editor.org/rfc/rfc9110.html#section-15.5.4).
- СВЕРЕНО **m02-c**: 410 указывает вероятно постоянную недоступность. [RFC 9110 §15.5.11](https://www.rfc-editor.org/rfc/rfc9110.html#section-15.5.11).
- СВЕРЕНО **m03/s01**: добавить RFC 6585, `Retry-After` у 429 и 503 факультативен. Источник: https://www.rfc-editor.org/rfc/rfc6585.html#section-4.
- СВЕРЕНО **s03**: сервер может скрывать существование ресурса ответом 404 вместо 403. [RFC 9110 §15.5.4](https://www.rfc-editor.org/rfc/rfc9110.html#section-15.5.4). Проверка согласованности с контрактом сокрытия — проектный критерий.

## Аудит 81: `q-qa-docker-test-environment` `j01`, `m01–m03`, `s01`, `s02`

- СВЕРЕНО **j01**: включить остановленный контейнер в определение. Источник: https://docs.docker.com/reference/cli/docker/container/ls/#format-the-output---format.
- СВЕРЕНО **m01**: короткий `depends_on` задаёт порядок; `service_healthy` связывает старт с healthcheck. Источник: https://docs.docker.com/compose/how-tos/startup-order/.
- СВЕРЕНО **m02**: жизненный цикл volume отделён от контейнера. [Docker volumes](https://docs.docker.com/engine/storage/volumes/#a-volumes-lifecycle). Новый изолированный volume, схема или проверенный сброс — варианты проектной подготовки чистого теста.
- СВЕРЕНО **m03**: `down -v` удаляет именованные тома Compose и присоединённые anonymous volumes, external не удаляются. [Compose down](https://docs.docker.com/reference/cli/docker/compose/down/). Применять пример только к явно изолированному одноразовому проекту.
- СВЕРЕНО **s01**: различать runner в Compose-сети и runner на хосте. Первый использует имя сервиса и внутренний порт, второй — опубликованный порт при соответствующей конфигурации. Источник: https://docs.docker.com/compose/how-tos/networking/#default-network-and-service-discovery.
- СВЕРЕНО **s02**: для гарантии идентичного входного образа фиксировать digest, поскольку версионный тег может быть переназначен. Источник: https://docs.docker.com/build/building/best-practices/#pin-base-image-versions.

## Аудит 82: `q-qa-test-design-equivalence-classes` `j02`, `m01`

- СВЕРЕНО **j02/m01**: [ISTQB CTFL 4.0.1 §4.2.2](https://istqb.org/wp-content/uploads/2024/11/ISTQB_CTFL_Syllabus_v4.0.1.pdf#page=40) различает 2-value и 3-value. Для явно целого диапазона 18–65 с неограниченными внешними классами 2-value даёт 17, 18, 65, 66; выбранная постановка — проектное решение, не цитата syllabus.

## Аудит 83: `q-qa-ui-automation-selector-stability` `j01`, `m03`

- СВЕРЕНО **j01**: убрать «CSS быстрее» из альтернативы. Сравнить возможности и устойчивость, скорость оставлять измеряемым свойством инструмента. Источник: https://playwright.dev/docs/locators#locating-elements.
- СВЕРЕНО **m03**: в Playwright `frameLocator` задаёт контекст iframe; обычные локаторы Playwright проходят открытый Shadow DOM, XPath и закрытые shadow roots имеют ограничения. Источник: https://playwright.dev/docs/locators#locate-in-shadow-dom.

## Аудит 84: `q-qa-ci-pipeline-checks` `j03`, `s01`

- СВЕРЕНО **j03**: указать платформу и область. В GitHub Actions `strategy.fail-fast` относится к матрице job. Пропуск зависимых job после сбоя — другое поведение. Источник: https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idstrategyfail-fast.
- СВЕРЕНО **s01**: checks и review зависят от правил и bypass; пропущенный job может удовлетворять required check. [GitHub protection](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches), [skipped checks](https://docs.github.com/en/enterprise-cloud@latest/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks#handling-skipped-but-required-checks). Проверка исполнения и результата gate — проектное требование для конкретной конфигурации.

## Аудит 90: `q-devops-kubernetes-workloads-and-services` `j02`, `j03`, `m01–m03`, `s02`, `s03`

- СВЕРЕНО **j02**: kubelet может перезапустить контейнер в том же Pod согласно restartPolicy. [Pod lifecycle](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/#container-restarts). ReplicaSet поддерживает желаемое число Pods и создаёт замену при необходимости. [ReplicaSet](https://kubernetes.io/docs/concepts/workloads/controllers/replicaset/#replicas). Не приписывать standalone Pod собственный ReplicaSet.
- СВЕРЕНО **j03/s02-a**: EndpointSlice содержит condition ready, а `publishNotReadyAddresses` меняет её интерпретацию. [EndpointSlice](https://kubernetes.io/docs/concepts/services-networking/endpoint-slices/#conditions), [Service API](https://kubernetes.io/docs/reference/kubernetes-api/core/service-v1/).
- СВЕРЕНО **j03/s02-b**: DNS normal и headless Service возвращает разные адреса согласно типу. [Kubernetes DNS](https://kubernetes.io/docs/concepts/services-networking/dns-pod-service/#services). Задать selector и конфигурацию, не считать неготовый endpoint отсутствующим.
- СВЕРЕНО **m01**: реализация LoadBalancer зависит от провайдера/класса; документация показывает и внутренний балансировщик с provider-specific настройками. [Kubernetes Service](https://kubernetes.io/docs/concepts/services-networking/service/#internal-load-balancer). Не обещать внешний адрес без реализации.
- СВЕРЕНО **m02**: readiness регулирует доступность для трафика, liveness после `failureThreshold` приводит к перезапуску контейнера. Источник: https://kubernetes.io/docs/concepts/workloads/pods/probes/#configure-probes.
- СВЕРЕНО **m03**: base64 относится к представлению `data`, а защита хранилища и доступ через API — отдельные меры. Источник: https://kubernetes.io/docs/concepts/configuration/secret/#constraints-on-secret-names-and-data.
- СВЕРЕНО **s03-a**: для контейнерного варианта Guaranteed требуются положительные равные requests/limits CPU и памяти; существует отдельный Pod-level вариант. [Kubernetes QoS](https://kubernetes.io/docs/concepts/workloads/pods/pod-qos/#guaranteed).
- СВЕРЕНО **s03-b**: node-pressure eviction учитывает превышение requests, Priority и относительное превышение; QoS не является алгоритмом сортировки. [Pod selection](https://kubernetes.io/docs/concepts/scheduling-eviction/node-pressure-eviction/#pod-selection-for-kubelet-eviction).
- ОТЛОЖЕНО **s03-c**: приведённые разделы не определяют все механизмы CPU throttling и OOM; для их обязательного сравнения нужна версия Kubernetes, сценарий cgroup и соответствующий источник.

## Аудит 91: `q-devops-iac-declarative-changes` `j02`, `m03`, `s01–s03`

- СВЕРЕНО **j02**: `terraform apply` без файла строит новый план. Для применения просмотренного использовать `terraform plan -out=...` и передать файл в `apply`. Источник: https://developer.hashicorp.com/terraform/cli/commands/apply#saved-plan-mode.
- СВЕРЕНО **m03**: `terraform refresh` устарел и меняет state. Для диагностики применять `plan` или `plan -refresh-only`; изменения state принимать отдельно. Источник: https://developer.hashicorp.com/terraform/cli/commands/refresh.
- СВЕРЕНО **s01**: блокировка работает, если backend её поддерживает и она включена. Источник: https://developer.hashicorp.com/terraform/language/state/locking.
- СВЕРЕНО **s02**: `sensitive` скрывает вывод; state и plan могут содержать значение. Получение секретного значения по ссылке из менеджера тоже может записать его в state. Где поддерживается, использовать ephemeral/write-only механизмы, отдельно защищать state и сохранённый план. Источник: https://developer.hashicorp.com/terraform/language/manage-sensitive-data.
- СВЕРЕНО **s03**: `moved` переносит уже управляемый объект между адресами, `import` привязывает существующий внешний объект. CLI workspaces не являются границей учётных данных и доступа для окружений. Источник: https://developer.hashicorp.com/terraform/language/block/moved.

## Аудит 92: `q-devops-networking-dns-and-tcp` `j02`, `j03`, `m01–m03`, `s02`, `s03`

- СВЕРЕНО **j02**: [RFC 9293 §3.5](https://www.rfc-editor.org/rfc/rfc9293.html#section-3.5) описывает handshake; [RFC 7413 §3](https://www.rfc-editor.org/rfc/rfc7413.html#section-3) допускает данные при Fast Open. Не утверждать универсальное «данные только после handshake»; для обычного сценария указать отсутствие Fast Open.
- СВЕРЕНО **j03-a**: TCP connection идентифицируется парой локального и удалённого sockets. [RFC 9293 §3.1](https://www.rfc-editor.org/rfc/rfc9293.html#section-3.1).
- СВЕРЕНО **j03-b**: [Python socket example](https://docs.python.org/3/library/socket.html#example) описывает повторный `accept()` для обслуживания более чем одного клиента; ввод-вывод идёт на новом сокете. Это пример API, а не утверждение о неограниченном числе соединений.
- СВЕРЕНО **m01-a**: AAAA содержит IPv6-адрес. [RFC 3596 §2.1](https://www.rfc-editor.org/rfc/rfc3596.html#section-2.1).
- СВЕРЕНО **m01-b**: обычный CNAME на zone apex несовместим с необходимыми SOA/NS. [RFC 1034 §§3.6.2, 4.2.1](https://www.rfc-editor.org/rfc/rfc1034.html#section-4.2.1). Абсолютное утверждение о запрете любых других записей неверно: в подписанной зоне [RFC 4035 §2.5](https://www.rfc-editor.org/rfc/rfc4035.html#section-2.5) предусматривает RRSIG/NSEC и допускает определённый KEY; это не устраняет конфликт с SOA/NS apex. ALIAS/ANAME — отдельные provider-specific механизмы.
- СВЕРЕНО **m02-a**: TCP определяет надёжный упорядоченный поток, UDP имеет восьмибайтовый заголовок. [RFC 9293 §2.2](https://www.rfc-editor.org/rfc/rfc9293.html#section-2.2), [RFC 768](https://www.rfc-editor.org/rfc/rfc768.html).
- ОТЛОЖЕНО **m02-b**: реальная задержка и полная стоимость приложения зависят от сценария; не обещать UDP быстрее. Подтверждение обработки приложением требует отдельного прикладного протокола.
- СВЕРЕНО **m03**: TCP предусматривает TIME-WAIT после активного закрытия и повторное подтверждение повторного FIN. [RFC 9293 §§3.6, 3.10.7](https://www.rfc-editor.org/rfc/rfc9293.html#section-3.6). Не обобщать длительность на все реализации.
- СВЕРЕНО **s02-a**: `cwnd` и окно приёмника ограничивают отправку, применяются различные механизмы восстановления. [RFC 5681 §§2–3](https://www.rfc-editor.org/rfc/rfc5681.html#section-3).
- СВЕРЕНО **s02-b**: [RFC 6298 §5](https://www.rfc-editor.org/rfc/rfc6298.html#section-5) описывает таймер RTO, retransmit и удвоение timeout; [RFC 5681 §3.2](https://www.rfc-editor.org/rfc/rfc5681.html#section-3.2) описывает fast retransmit после трёх duplicate ACK без ожидания timeout. Это описанные RFC алгоритмы, не гарантия каждого современного стека.
- СВЕРЕНО **s03-a**: BIND `dig +trace` трассирует делегирование от корня. [BIND manual](https://bind9.readthedocs.io/en/latest/manpages.html#dig-dns-lookup-utility).
- ОТЛОЖЕНО **s03-b**: остальные утилиты и конкретный результат для кеша/DNSSEC/сетевых ошибок требуют собственных справок и сценария; не обобщать их по одному `dig`.

## Аудит 93: `q-devops-linux-processes-and-permissions` `j03`, `m02`

- СВЕРЕНО **j03-a**: SIGKILL нельзя перехватить, заблокировать или игнорировать. [Linux signal(7)](https://man7.org/linux/man-pages/man7/signal.7.html).
- ОТЛОЖЕНО **j03-b**: немедленность завершения процесса при непрерываемом ожидании приведённым разделом не подтверждена; не делать её обязательной без проверенного сценария и источника ядра.
- СВЕРЕНО **m02**: `umask` снимает биты `mode & ~umask`, без арифметического вычитания. При default ACL родительского каталога расчёт меняется. Источник: https://man7.org/linux/man-pages/man2/umask.2.html.

## Аудит 94: `q-devops-docker-images-and-containers` `j01`, `m02`, `m03`

- СВЕРЕНО **j01**: включить созданные и остановленные экземпляры. Источник: https://docs.docker.com/reference/cli/docker/container/ls/#format-the-output---format.
- СВЕРЕНО **m02**: обычный volume управляется Docker, но local driver может использовать NFS. [Docker volumes](https://docs.docker.com/engine/storage/volumes/#create-a-service-which-creates-an-nfs-volume). Перенос конфигурации и данных — отдельные задачи; не предполагать физически локальный диск по имени драйвера.
- СВЕРЕНО **m03**: в описанной bridge-конфигурации контейнеры одной сети и хост Linux могут обращаться к контейнеру без публикации порта. [Docker bridge](https://docs.docker.com/engine/network/drivers/bridge/). Указать слушающий адрес, сетевой режим и среду; не переносить на все настройки Docker Desktop.

## Аудит 95: `q-devops-scripting-shell-and-error-handling` `m01`, `m02`, `m03`, `s01`, `s03`

- СВЕРЕНО **m01-a**: `set -u` реагирует на expansion unset с исключениями, пустое установленное значение допустимо. [Bash manual §4.3.1](https://www.gnu.org/software/bash/manual/bash.pdf#page=83); доступен прочитанный фрагмент поисковой выдачи, не прямое открытие PDF, поэтому при подготовке evidence проверить редакцию.
- СВЕРЕНО **m01-b**: `pipefail` возвращает статус крайней справа команды с ненулевым кодом, либо 0. [Bash Pipelines](https://www.gnu.org/software/bash/manual/html_node/Pipelines.html). Это семантика Bash, не произвольного `/bin/sh`.
- СВЕРЕНО **m02/s03-a**: GNU mktemp создаёт временный ресурс; `-u` только выдаёт имя и небезопасен для последующего создания. [GNU Coreutils §18.4](https://gnu.org/software/coreutils/manual/coreutils.pdf#page=187). Доступен текст поисковой выдачи, прямое открытие PDF не удалось; закрепить версию и повторить при evidence.
- СВЕРЕНО **m02/s03-b**: SIGKILL нельзя перехватить. [Linux signal(7)](https://man7.org/linux/man-pages/man7/signal.7.html). Следовательно trap не гарантирует cleanup после SIGKILL.
- ОТЛОЖЕНО **m02/s03-c**: обработка TERM/INT и exit status зависит от конкретной программы и версии Bash; без первоисточника точного сценария не фиксировать универсальный обработчик. Регистрация cleanup после успешного создания — предлагаемая политика, авария машины не гарантирует исполнение shell.
- ОТЛОЖЕНО **m03/s01-a**: тезис о появлении `pipefail` в POSIX.1-2024 не подтверждён: прямые обращения к POSIX Issue 7 и Issue 8 возвращают ошибку инструмента. Не включать его в эталон до доступа к нормативным разделам обеих редакций.
- СВЕРЕНО **m03/s01-b**: Bash документирует `pipefail` в [Pipelines](https://www.gnu.org/software/bash/manual/html_node/Pipelines.html). Без подтверждения других shell задавать конкретный Bash и версию; не переносить поведение на произвольный `/bin/sh`.

## Аудит 96: `q-devops-observability-logs-and-metrics` `j03`, `m01`, `s01`, `s02`

- СВЕРЕНО **j03**: Prometheus counter монотонен между сбросами, например перезапуском. Histogram даёт приближённые квантили и среднее через sum/count. Источник: https://prometheus.io/docs/practices/histograms/.
- СВЕРЕНО **m01**: исправить RED на *request rate*, errors, duration и дать прямые источники RED и USE. Источник: https://www.brendangregg.com/usemethod.html.
- СВЕРЕНО **s01-a**: trace context передаёт `traceparent`. [W3C Trace Context](https://www.w3.org/TR/trace-context/#traceparent-header).
- СВЕРЕНО **s01-b**: OpenTelemetry links позволяют выражать дополнительные причинные связи в том числе для batch/asynchronous processing. [OpenTelemetry data model](https://opentelemetry.io/docs/specs/otel/trace/data-model/#links). Не утверждать единственный parent для всех связанных операций.
- СВЕРЕНО **s02**: при SLO 99,9% доля error budget 0,1% для того же множества запросов и окна. [Google SRE: error budget policy](https://sre.google/workbook/error-budget-policy/). Действия при исчерпании задаёт отдельная политика команды.

## Аудит 97: `q-devops-security-secrets-and-access` `j02`, `m03`, `s02`

- СВЕРЕНО **j02**: `.gitignore` предотвращает добавление ещё не отслеживаемого файла. Если реальный секрет уже попал в историю, его отзывают или ротируют; удаление файла не решает утечку. Источник: https://docs.github.com/en/code-security/tutorials/remediate-leaked-secrets/remediating-a-leaked-secret.
- СВЕРЕНО **m03**: в эталоне назвать Argon2id и уникальную соль как предпочтительный вариант по OWASP. bcrypt допустим с оговоркой о legacy и ограничении длины входа. Источник: https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html#password-hashing-algorithms.
- СВЕРЕНО **s02**: workflow получает OIDC-токен идентичности и обменивает его у провайдера на короткоживущие credentials. Существенны ограничения trust policy по репозиторию, workflow или окружению, audience и полномочиям. Источник: https://docs.github.com/en/actions/concepts/security/openid-connect#how-oidc-integrates-with-github-actions.

## Аудит 98: `q-devops-databases-backup` `j02`, `j03`, `s02`

- СВЕРЕНО **j02-a**: PostgreSQL описывает переносимость SQL dump между архитектурами и в более новые версии с оговорками. [PostgreSQL 18](https://www.postgresql.org/docs/18/backup-dump.html).
- ОТЛОЖЕНО **j02-b**: универсальное преимущество по скорости не доказано и зависит от объёма, формата, средств и параллелизма; удалить его из безусловного эталона либо измерять заданный сценарий.
- СВЕРЕНО **j03**: проверка manifest/checksum выявляет часть проблем до restore; полноценное восстановление доказывает пригодность копии в конкретном сценарии. Источник: https://www.postgresql.org/docs/18/app-pgverifybackup.html.
- СВЕРЕНО **s02**: RTO и RPO — цели по времени восстановления и допустимой потере данных. [Google Cloud DR planning](https://docs.cloud.google.com/architecture/dr-scenarios-planning-guide). Измеренное восстановление и фактическую потерю сравнивать с целями и проверять инварианты; один успешный сценарий не доказывает все будущие восстановления.

## Аудит 99: `q-devops-git-branching` `j02`, `s02`, `s03` и `q-qa-git-branches` `s02`

- СВЕРЕНО **DevOps j02**: fast-forward возможен при отношении предка и соответствующей настройке; после расхождения `--ff-only` откажется, обычный merge может потребовать разрешения конфликта. Источник: https://git-scm.com/docs/git-merge#Documentation/git-merge.txt---ff.
- СВЕРЕНО **Оба s02**: reflog удалённой ветки обычно удаляется вместе с ней. Искать hash в `HEAD` reflog или других сохранившихся ссылках/клонах. Источник: https://git-scm.com/docs/git-branch.
- СВЕРЕНО **DevOps s03-a**: Nx поддерживает независимые версии проектов. [Nx releases](https://nx.dev/docs/features/manage-releases). Не считать их обязательными для любого монорепозитория.
- ОТЛОЖЕНО **DevOps s03-b**: распространение версий по транзитивным зависимостям и повтор после частичной публикации зависят от конкретного инструмента, версии и политики; задать их и проверить документацию до включения в эталон.

