# P8 — план реализации для независимого ревью

Статус: APPROVED_FOR_IMPLEMENTATION. База: исследование исходников без запуска тестов, Docker, STT, эмулятора и сборки. Все команды далее выполняются на Mac из корня проекта, если отдельно не указано. Истинность фактических условий проверяется во время исполнения. P0–P7 реализованы программно; последнее ревью P4–P7 REVIEW_PASSED / TESTS_PENDING, 417 backend до трёх последних исправлений, mobile 145 passed / 2 skipped / 9 deselected — сведения заказчика, не воспроизведены. Миграции рабочей БД и последние исправления не проверены. P9 не ослаблять. Статусы ниже относятся к плану, выполнение P8 ещё не начиналось.

## Порядок без циклов

Каждая стрелка здесь обозначает техническую зависимость. Ограничение на одновременную работу с `mobile/build/flutter` относится к расписанию.

| Шаг | Строгие предпосылки |
|---|---|
| P8.1-01 | — |
| P8.2-01, P8.3-02, подготовка QA-файлов P8.4-01 | P8.1-01 |
| P8.3-01, P8.5-00 | P8.2-01 |
| P8.2-02 | P8.2-01, P8.3-01 |
| P8.4-02 | P8.2-01, P8.3-01, подготовка QA-файлов P8.4-01 |
| P8.2-03 | P8.2-02 (проверенный backup или подтверждённая свежая установка), P8.3-01 |
| P8.4-01, P8.7-00 | P8.2-03, P8.3-01 |
| P8.3-03 | P8.5-00, установленные mobile зависимости |
| P8.5-02 | P8.5-00, P8.4-02, PASS P8.3-03 и отдельный Flet device harness |
| P8.6-01 | P8.2-01, P8.3-02, P8.7-00 |
| P8.7-01 | P8.6-01, P8.5-00, P8.4-02 |
| P8.5-01 | P8.7-01 (установка/обновление), P8.4-02 (controlled), P8.4-01 (live smoke) |
| P8.7-02 | P8.3-03, P8.4-01, P8.4-02, P8.5-01, P8.5-02, P8.7-01 |
| P9 | P8.7-02. Критерии финальной приёмки заданы в MASTER_PLAN и TEST_STRATEGY |

При доступной среде выполнять тяжёлые фазы последовательно: backend suite → backup/migrate → интеграция → host fakes → device-mode UI → подписанные сборки → release AVD. Повторять heavy preflight перед каждой. При BLOCKED host можно собирать и статически проверять кандидат. Для публикации нужны все обязательные результаты. На Mac не держать QA AVD во время сборки и миграций. Между QA-фазами останавливать собственные idle процессы при низком ресурсе. Не менять глобальные лимиты OrbStack. Повторять A01 только после связанных исправлений одним проходом.

## Общий договор исполнения

DeepSeek V4.1 Flash исполняет согласованный план после независимого ревью и разрешения на реализацию. Владелец решает вопросы доступа, риска для данных и внешних обязательств. Пробел технического плана возвращается на адресное ревью с evidence. Исполнитель не проектирует альтернативную архитектуру и не меняет требования. При противоречии/дефекте без однозначного исправления — BLOCKED конкретного шага, сохранить диагностику, продолжить независимое; API и архитектуру не менять без согласования. Никаких commit/push, prune, удаления томов, чужих контейнеров, пользовательских данных, повторной установки исправных инструментов и ненужной загрузки моделей. Тяжёлые операции последовательно. Секреты, токены, пароли, данные пользователей и содержимое аудио в отчёты не писать. Артефакты P8 хранить в `experiments/p8/` с правами 700; приватные резервные копии — только внутри защищённой `.local/`, не в отчётах. Результат PASS только с evidence, FAIL/BLOCKED не превращать в PASS. При неизвестной версии среды — диагностировать, не выбирать новую технологию самостоятельно.

## P8.1 — документация и базовое состояние

### P8.1-01 — инвентаризация и актуализация статусов

**Назначение:** зафиксировать честную отправную точку и исправить устаревшие статусы после последних трёх исправлений.

**Зависимости:** нет.

**Исходное состояние:** в проекте нет Git-метаданных в текущем дереве; отчёты P0–P7 и исправлений есть в `docs/plans/`, настоящий план P8 и матрица находятся в backend/p8_planning/. Проверенные в этой сессии результаты исполнения отсутствуют. Не путать программную реализацию и приёмку.

**Читать:** `docs/MASTER_PLAN.md` (P4–P9), `docs/ARCHITECTURE.md`, `docs/PRODUCT_SPECIFICATION.md`, `docs/TEST_STRATEGY.md`, `docs/plans/P{0,1,2,3,4,5,6,7}_EXECUTION_REPORT.md`, `docs/plans/P4_P5_FIX{,_2,_3}_REPORT.md`, `docs/plans/P6_FIX_REPORT.md`, `docs/plans/P7_FIX_REPORT.md`, `backend/apps/catalog/importing.py`, `backend/apps/interviews/{models.py,worker.py}`, `backend/apps/interviews/migrations/0009_job_updated_at_clock.py`.

**Изменить:** `docs/MASTER_PLAN.md`, `docs/ARCHITECTURE.md`, `docs/TEST_STRATEGY.md`, `docs/plans/P8_EXECUTION_REPORT.md` — только статусы и фактические расхождения со ссылками на код; истории не переписывать. Если нет прав — BLOCKED документации и сохранить черновик в `backend/p8_planning/`.

**Алгоритм:** 1. Создать приватную директорию артефактов. 2. Сохранить перечень файлов, дату и контрольные суммы исходников, исключив `.env`, ключи, данные пользователей, кэши, build, venv. 3. Сверить документы с кодом; записать таблицу «утверждённое требование / текущий код / фактический результат / действие». 4. Исправить противоречивые статусы: P4/P5 implemented, качество STT и экспертная оценка GigaChat в P9; последние backend тесты pending; P6/P7 реализованы, устройство и release не подтверждены. Не изменять критерии P9. 5. Пополнять отчёт по мере выполнения, с точными командами без секретов и PASS/FAIL/BLOCKED.

**Команды:**
```bash
cd /Users/redcollar/PycharmProjects/mobile-ai-interview
umask 077
mkdir -p experiments/p8/artifacts .local/p8
chmod 700 experiments/p8 .local/p8
find backend/apps backend/config backend/tests mobile/aiinterview mobile/tests scripts docs content -type f \( -name '*.py' -o -name '*.md' -o -name '*.json' -o -name '*.yaml' \) ! -path '*/__pycache__/*' -print | LC_ALL=C sort > experiments/p8/artifacts/source-files.txt
find scripts infra -type f ! -path '*/__pycache__/*' ! -name '*.pyc' -print >> experiments/p8/artifacts/source-files.txt
printf '%s\n' backend/Dockerfile backend/pyproject.toml backend/uv.lock mobile/pyproject.toml mobile/uv.lock >>experiments/p8/artifacts/source-files.txt
LC_ALL=C sort -u -o experiments/p8/artifacts/source-files.txt experiments/p8/artifacts/source-files.txt
while IFS= read -r p; do shasum -a 256 "$p"; done < experiments/p8/artifacts/source-files.txt > experiments/p8/artifacts/source-sha256.txt
```

**Ожидается:** список и SHA-256 исходных файлов, статус без заявлений о непройденных проверках.

**Ошибки:** отсутствие прав/файла — записать путь и остановить этот шаг; не менять разрешения чужих директорий. Повторить один раз после устранения причины.

**Регрессии:** вручную проверить, что нет PASS для свежего backend suite, реального микрофона Honor и экспертной оценки.

**Артефакты:** `experiments/p8/artifacts/source-files.txt`, `source-sha256.txt`, `docs/plans/P8_EXECUTION_REPORT.md`.

**Приёмка:** таблица расхождений и все указанные статусы согласованы с источниками, P9 сохранён.

## P8.2 — инфраструктура и актуализация backend

### P8.2-01 — ресурсы и инвентаризация окружения

**Назначение:** определить доступность Docker, портов, env и компонентов без вывода секретов.

**Зависимости:** P8.1-01.

**Исходное состояние:** `infra/compose.yaml`: postgres 18.6, redis 8.10.3, backend, worker, dispatcher, sweeper, recovery, proxy; фиксированные volume names. Скрипты используют context `orbstack`. TLS опубликован на loopback и конкретном LAN IP. Состояние контейнеров неизвестно.

**Читать:** `scripts/{lib/common.sh,preflight,up,setup,stt-start,stt-status}`, `infra/compose.yaml`, `backend/config/settings.py`, `.env.example`, `native_stt/README.md`.

**Изменить:** NO_CODE_CHANGES.

**Алгоритм:** только наличие обязательных ключей; значения не печатать. Сохранить запущенные контейнеры проекта и их состояние; не останавливать посторонние. Если проект уже запущен, зафиксировать, какие компоненты были запущены. Порты и конфликты проверить без вывода секретов. STT и GigaChat конфигурацию сверить по именам из examples и settings; отсутствие обязательного ключа — BLOCKED соответствующей проверки.

**Команды:**
```bash
cd /Users/redcollar/PycharmProjects/mobile-ai-interview
set -o pipefail
./scripts/preflight --heavy | tee experiments/p8/artifacts/preflight.txt
docker --context orbstack compose --env-file .env -p aiinterview -f infra/compose.yaml ps -a > experiments/p8/artifacts/compose-before.txt
docker --context orbstack ps --format '{{.Names}} {{.Status}} {{.Ports}}' > experiments/p8/artifacts/containers-before.txt
docker --context orbstack compose --env-file .env -p aiinterview -f infra/compose.yaml config --quiet
docker --context orbstack compose --env-file .env -p aiinterview -f infra/compose.yaml config --format json |
  .venv/bin/python -c '
import json, sys
for p in json.load(sys.stdin)["services"]["proxy"]["ports"]:
    print(p["host_ip"], p["published"], p["target"])
' >experiments/p8/artifacts/ports.txt
# Сверить указанные listeners через lsof и proxy inspect. Аналогично STT, по порту из .env.
for f in .env .env.test .local/tls/ca.crt .local/tls/server.crt .local/tls/server.key; do test -f "$f" && printf '%s present\n' "$f" || printf '%s MISSING\n' "$f"; done
openssl x509 -in .local/tls/server.crt -noout -dates -ext subjectAltName
```

**Результат:** preflight PASS (>=10 GiB, >=20% свободной памяти по скрипту), известны свои контейнеры и конфликты; секреты не напечатаны.

**Ошибки:** Docker/context недоступен, занятый чужой порт, невалидные env/TLS или ресурсный gate — BLOCKED; не менять и не останавливать чужое. После исправления одна повторная диагностика.

**Регрессии:** в `compose-before.txt` нет паролей; compare список до/после всего P8.

**Артефакты:** `experiments/p8/artifacts/{preflight,compose-before,containers-before,ports}.txt`.

**Приёмка:** gate пройден и первоначальные сервисы точно установлены.

### P8.2-02 — backup и проверка восстановления

**Назначение:** до миграции получить согласованный снимок PostgreSQL и доказать восстановление отдельно.

**Зависимости:** P8.2-01 и P8.3-01. Агент подтверждает источник БД по mounts, project labels и активным соединениям без вывода секретов. Владелец подтверждает окно только при наличии затрагиваемых внешних пользователей.

**Исходное состояние:** постоянный volume `aiinterview_postgres_data`; существование и данные БД неизвестны. Текущие фоновые задачи могут изменять БД и media.

**Читать:** `infra/compose.yaml`, `scripts/lib/common.sh`, `backend/apps/interviews/audio/storage.py`.

**Изменить:** исходники не меняются. Защищённые снимки внутри `.local/p8`, с umask 077; никакого сохранения сырых логов db/tar в публичный отчёт.

**Процедура:** одна Bash-сессия `set -euo pipefail`, без xtrace. До окна записать реальные имена, labels и mount destinations трёх томов из Compose, отсутствие внешних RW-монтов и клиентов, имена сервисов и образы. Проверить `docker volume ls` с прямым кодом выхода. Fresh: все три тома и контейнеры проекта отсутствуют, свободны имена и сеть, перейти в P8.2-03. Частично созданное окружение, чужие mounts, внешние tablespaces/WAL, другой PG major или неизвестные писатели → BLOCKED до диагностики, каждый существующий том сохраняется. Окно недоступности согласовать только если затронуты пользователи или процессы владельца. Закрыть ingress, дать очереди завершиться без отмен и оставить writers выключенными. При досрочном выходе до начала migrate применить блок отмены ниже. До остановки проверить, что есть место для архивов и восстановленных копий на хосте и в OrbStack поверх резерва preflight.

```bash
umask 077
D=(docker --context orbstack)
C=(env -i PATH="$PATH" HOME="$HOME" TMPDIR="${TMPDIR:-/tmp}" "${D[@]}" compose --env-file .env -p aiinterview -f infra/compose.yaml)
B=$(mktemp -d "$PWD/.local/p8/snapshot.XXXXXX")
R="aiinterview-p8-restore-${B##*.}"
phase() {
  printf '%s\n' "$1" >"$B/phase.next"
  mv -f "$B/phase.next" "$B/phase"
}
phase inventory
"${C[@]}" ps --services --filter status=running >"$B/running"
shasum -a 256 .env infra/compose.yaml infra/proxy/nginx.conf .local/redis/redis.conf \
  .local/tls/server.crt .local/tls/server.key .local/tls/ca.crt >"$B/config.sha256"
: >"$B/images"
: >"$B/containers"
for service in backend worker dispatcher sweeper recovery proxy postgres redis; do
  cid=$("${C[@]}" ps -aq "$service")
  if [ -n "$cid" ]; then
    image=$("${D[@]}" inspect --format '{{.Image}}' "$cid")
    printf '%s %s\n' "$service" "$image" >>"$B/images"
    id=$("${D[@]}" inspect --format '{{.Id}}' "$cid")
    printf '%s %s\n' "$service" "$id" >>"$B/containers"
  fi
done
snapshot_volumes=(postgres redis media)
for v in "${snapshot_volumes[@]}"; do
  actual=$("${D[@]}" volume inspect --format '{{index .Labels "com.docker.compose.project"}}|{{index .Labels "com.docker.compose.volume"}}' "aiinterview_${v}_data")
  test "$actual" = "aiinterview|${v}_data"
  "${D[@]}" ps -aq --filter "volume=aiinterview_${v}_data" |
    while IFS= read -r cid; do
      test "$("${D[@]}" inspect --format '{{index .Config.Labels "com.docker.compose.project"}}' "$cid")" = aiinterview
    done
done
"${D[@]}" network inspect aiinterview_internal --format '{{range .Containers}}{{println .Name}}{{end}}' >"$B/network-before.txt"
# Сопоставить контейнеры сети и владельцев/назначение всех mounts со своим Compose.
# Существующий volume с неподготовленным PGDATA нельзя передавать штатному entrypoint.
pg_id=$(awk '$1=="postgres" {print $2}' "$B/containers")
PG=$(awk '$1=="postgres" {print $2}' "$B/images")
test -n "$pg_id" && test -n "$PG"
pgdata=$("${D[@]}" inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$pg_id" |
  sed -n 's/^PGDATA=//p')
case "$pgdata" in /var/lib/postgresql/*) ;; *) exit 1 ;; esac
"${D[@]}" run --pull=never --rm --network none --read-only --entrypoint sh \
  --mount type=volume,source=aiinterview_postgres_data,target=/var/lib/postgresql,readonly,volume-nocopy \
  "$PG" -ec 'test "$(cat "$1/PG_VERSION")" = 18 && test -s "$1/global/pg_control"' sh "$pgdata" \
  >"$B/pgdata-preflight.log" 2>&1
phase closing-ingress
"${C[@]}" stop -t 120 proxy backend
"${C[@]}" up -d --no-deps --no-build --no-recreate --wait --wait-timeout 90 postgres
src() {
  "${C[@]}" exec -T postgres sh -ec 'exec "$@" -U "$POSTGRES_USER" -d "$POSTGRES_DB"' sh "$@"
}
queue_state() {
  src psql -XqAt -v ON_ERROR_STOP=1 <<'SQLQUEUE'
SELECT CASE WHEN to_regclass('public.interviews_job') IS NULL THEN 'SELECT 0'
  ELSE 'SELECT count(*) FROM interviews_job WHERE state IN (''pending'',''processing'')' END
\gexec
SELECT CASE WHEN to_regclass('public.interviews_joboutbox') IS NULL THEN 'SELECT 0'
  ELSE 'SELECT count(*) FROM interviews_joboutbox WHERE published_at IS NULL' END
\gexec
SQLQUEUE
}
expected_empty=$(printf '0\n0')
for attempt in {1..30}; do
  queue=$(queue_state)
  if [ "$queue" = "$expected_empty" ]; then break; fi
  sleep 10
done
test "$queue" = "$expected_empty"
stop_started_epoch=$(date +%s)
"${C[@]}" stop -t 120 dispatcher recovery sweeper worker
stop_finished_epoch=$(date +%s)
queue_after=$(queue_state)
test "$queue_after" = "$expected_empty"
: >"$B/stop-gate.txt"
for service in proxy backend dispatcher recovery sweeper worker; do
  if grep -Fxq "$service" "$B/running"; then
    cid=$("${C[@]}" ps -aq "$service")
    state=$("${D[@]}" inspect --format '{{.State.Running}} {{.State.OOMKilled}} {{.State.ExitCode}}' "$cid")
    case "$state" in
      'false false 0'|'false false 143') ;;
      'false false 137')
        case "$service" in dispatcher|recovery|sweeper) ;; *) exit 1 ;; esac
        # Errata 2026-12-07: drainage уже подтверждён; OOM=false; SIGKILL после
        # заданного stop-timeout; у сервисов нет собственного persistent state
        # (sweeper использует только общий media volume для идемпотентной очистки).
        test $((stop_finished_epoch - stop_started_epoch)) -ge 120
        mounts=$("${D[@]}" inspect --format '{{range .Mounts}}{{.Type}}:{{.Name}}:{{.Destination}} {{end}}' "$cid")
        case "$service" in
          dispatcher|recovery) test -z "$(printf '%s' "$mounts" | tr -d ' ')" ;;
          sweeper) case "$mounts" in
            *"volume:aiinterview_media_data:/app/private-media"*) ;;
            *) exit 1 ;;
          esac ;;
        esac
        printf '%s %s elapsed_s=%s queue=%s mounts=%s\n' \
          "$service" "$state" "$((stop_finished_epoch - stop_started_epoch))" \
          "$(printf '%s' "$queue_after" | tr '\n' '/')" "$mounts" >>"$B/stop-gate.txt"
        ;;
      *) exit 1 ;;
    esac
  fi
done
src psql -XAt -v ON_ERROR_STOP=1 -c "SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend' AND pid<>pg_backend_pid()" | grep -Fx 0
src psql -XAt -v ON_ERROR_STOP=1 -c "SELECT count(*) FROM pg_tablespace WHERE spcname NOT IN ('pg_default','pg_global')" | grep -Fx 0
PG=$(awk '$1=="postgres" {print $2}' "$B/images")
REDIS=$(awk '$1=="redis" {print $2}' "$B/images")
test -n "$PG" && test -n "$REDIS"
for service in postgres redis; do
  case "$service" in
    postgres) keys=POSTGRES_DB,POSTGRES_USER,POSTGRES_PASSWORD,PGDATA ;;
    redis) keys=REDIS_PASSWORD ;;
    *) continue ;;
  esac
  cid=$("${C[@]}" ps -aq "$service")
  test -n "$cid"
  "${D[@]}" inspect --format '{{json .Config.Env}}' "$cid" |
    .venv/bin/python -c '
import json, sys
wanted = set(sys.argv[1].split(","))
values = dict(entry.split("=", 1) for entry in json.load(sys.stdin))
if not wanted <= values.keys() or any(not values[k] or "\n" in values[k] or "\r" in values[k] for k in wanted):
    sys.exit("FAIL: container environment")
for key in sorted(wanted):
    print(key + "=" + values[key])
' "$keys" >"$B/$service.env"
done
```

> **Errata stop-gate (одобрено владельцем, 2026-12-07).** Проверка выше разрешает только
> `false false 0` и `false false 143`. Фактически `dispatcher`, `recovery` и `sweeper` —
> Python management commands, запущенные как PID 1 без SIGTERM-handler; ядро игнорирует
> default action для PID 1, поэтому `compose stop -t 120` завершает их SIGKILL с
> `ExitCode=137` (`OOMKilled=false`). Новое правило: для `dispatcher`, `recovery` и
> `sweeper` допускается `false false 137` только при одновременном выполнении всех
> условий: (1) drainage подтверждён до остановки — 0 pending/processing и 0
> неопубликованных outbox; (2) `.State.OOMKilled=false`; (3) остановка произошла по
> истечении заданного stop-timeout; (4) сервис stateless и не имеет собственного
> persistent state; (5) evidence записан в `$B/stop-gate.txt`. Для `backend`, `worker`,
> `proxy`, `postgres`, `redis` allowlist не меняется (`0|143`). Область действия — только
> stop-gate P8.2-02; данные, миграции и критерии P8.2-03 не ослабляются. Статус плана
> остаётся `APPROVED_FOR_IMPLEMENTATION`.

Сохранить функции сравнения. Физический снимок сохраняет весь кластер PostgreSQL с ролями, всеми БД, ACL и конфигурацией. Redis копируется после штатной остановки с AOF/RDB. Проверяемый экземпляр из тех же образов запускается в `--network none`, без портов и с отдельными volumes. Перед архивацией убедиться, что `PGDATA` находится внутри `/var/lib/postgresql`, `pg_wal` и внешняя конфигурация не вынесены за том. Документация PostgreSQL требует остановки при файловой копии. [PostgreSQL 18](https://www.postgresql.org/docs/18/backup-file.html)

```bash
schema() {
  "$1" pg_dump --schema-only |
    sed '/^\\restrict /d; /^\\unrestrict /d'
}
capture() {
  local runner=$1 output=$2 mode=${3:-normal}
  mkdir "$output"
  schema "$runner" >"$output/schema"
  "$runner" psql -XqAt -v ON_ERROR_STOP=1 -v p8_mode="$mode" -v p8_old_migration_id="${OLD_MIGRATION_ID:-0}" -v p8_plan="${MIGRATION_KEYS:-}" -v p8_ct="${OLD_CT_ID:-0}" -v p8_perm="${OLD_PERM_ID:-0}" >"$output/data" <<'SQL'
SET TIME ZONE 'UTC';
SET DateStyle TO 'ISO, YMD';
SET bytea_output TO 'hex';
SET extra_float_digits TO 3;
SELECT format(
    $q$SELECT %L, count(*) FROM ONLY %I.%I AS t %s;
       SELECT %L, h FROM
         (SELECT encode(sha256(convert_to((%s)::text, 'UTF8')), 'hex') AS h
            FROM ONLY %I.%I AS t %s) x ORDER BY h COLLATE "C"$q$,
    n.nspname||'.'||c.relname,n.nspname,c.relname,row_predicate,
    n.nspname||'.'||c.relname,
    CASE WHEN :'p8_mode'='expected' AND n.nspname='public' THEN
      CASE c.relname
        WHEN 'interviews_answer' THEN CASE WHEN keys && ARRAY['interviews.0002','interviews.0003','interviews.0004'] THEN
          'to_jsonb(t) || jsonb_build_object(''error_job_id'', ' ||
          CASE WHEN 'interviews.0004'=ANY(keys) THEN
            'CASE WHEN EXISTS (SELECT 1 FROM public.interviews_job j WHERE j.id=(' || existing_error_job || ') AND j.stage NOT IN (''transcription'',''decision'',''evaluation'')) THEN NULL::uuid ELSE '
            ELSE '' END ||
          CASE WHEN 'interviews.0003'=ANY(keys) THEN
            'COALESCE((' || existing_error_job || '), CASE WHEN t.state=''failed'' THEN (SELECT j.id FROM public.interviews_job j JOIN public.interviews_interviewitem i ON i.id=t.item_id JOIN public.interviews_interview v ON v.id=i.interview_id WHERE j.answer_id=t.id AND j.state=''failed'' AND i.state=''failed'' AND j.generation=v.generation AND j.stage IN (''transcription'',''decision'',''evaluation'') AND (SELECT count(*) FROM public.interviews_job k WHERE k.answer_id=t.id AND k.state=''failed'')=1) END)'
            ELSE existing_error_job END ||
          CASE WHEN 'interviews.0004'=ANY(keys) THEN ' END)' ELSE ')' END
          ELSE 'to_jsonb(t)' END
        WHEN 'interviews_interviewitem' THEN 'to_jsonb(t)' ||
          CASE WHEN 'interviews.0002'=ANY(keys) THEN ' || jsonb_build_object(''clarification_declined_at'', NULL::timestamptz)' ELSE '' END ||
          CASE WHEN 'interviews.0006'=ANY(keys) THEN ' || jsonb_build_object(''decision'', NULL::jsonb)' ELSE '' END
        WHEN 'interviews_job' THEN 'to_jsonb(t)' ||
          CASE WHEN 'interviews.0005'=ANY(keys) THEN ' || jsonb_build_object(''physical_attempts'', 0)' ELSE '' END ||
          CASE WHEN 'interviews.0006'=ANY(keys) THEN ' || jsonb_build_object(''oauth_attempts'', 0, ''schema_retries'', 0)' ELSE '' END ||
          CASE WHEN 'interviews.0007'=ANY(keys) THEN ' || jsonb_build_object(''republish_count'', 0)' ELSE '' END ||
          CASE WHEN 'interviews.0008'=ANY(keys) THEN
            ' || jsonb_build_object(''queue_deadline'', CASE WHEN state=''pending'' AND deadline IS NULL THEN created_at + interval ''3600 seconds'' ELSE NULL END)'
            ELSE '' END
        WHEN 'catalog_question' THEN CASE WHEN keys && ARRAY['catalog.0002','catalog.0003'] THEN
          'CASE WHEN EXISTS (SELECT 1 FROM public.catalog_questionrevision r WHERE r.id=t.active_revision_id AND r.question_id<>t.id) THEN to_jsonb(t) || jsonb_build_object(''active_revision_id'', NULL::uuid) ELSE to_jsonb(t) END'
          ELSE 'to_jsonb(t)' END
        WHEN 'catalog_questionrevision' THEN CASE WHEN 'catalog.0004'=ANY(keys) THEN
          'to_jsonb(t) || jsonb_build_object(''sources'', ''[]''::jsonb)' ELSE 'to_jsonb(t)' END
        WHEN 'accounts_accountdeletion' THEN CASE WHEN 'accounts.0003'=ANY(keys) THEN
          'to_jsonb(t) || jsonb_build_object(''attempts'', 0, ''last_attempt_at'', NULL::timestamptz, ''last_error'', '''')'
          ELSE 'to_jsonb(t)' END
        ELSE 'to_jsonb(t)'
      END
    ELSE 'to_jsonb(t)' END,
    n.nspname,c.relname,row_predicate)
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
CROSS JOIN (SELECT string_to_array(:'p8_plan', ',') AS keys) plan
CROSS JOIN LATERAL (SELECT CASE WHEN 'interviews.0002'=ANY(keys) THEN 'NULL::uuid'
  ELSE 't.error_job_id' END AS existing_error_job) base
CROSS JOIN LATERAL (
    SELECT CASE WHEN :'p8_mode'<>'normal' AND n.nspname='public' THEN CASE c.relname
      WHEN 'django_migrations' THEN format('WHERE id<=%L', :'p8_old_migration_id')
      WHEN 'django_content_type' THEN format('WHERE id<=%L', :'p8_ct')
      WHEN 'auth_permission' THEN format('WHERE id<=%L', :'p8_perm')
      ELSE '' END ELSE '' END AS row_predicate
) projection
WHERE c.relkind IN ('r','p','m') AND n.nspname !~ '^pg_' AND n.nspname<>'information_schema'
AND NOT (:'p8_mode'='actual' AND 'interviews.0005'=ANY(coalesce(keys, ARRAY[]::text[]))
  AND n.nspname='public' AND c.relname IN ('interviews_audiocleanup','interviews_joboutbox'))
ORDER BY n.nspname COLLATE "C",c.relname COLLATE "C"
\gexec
SELECT format('SELECT %L,last_value,is_called FROM %I.%I',n.nspname||'.'||c.relname,n.nspname,c.relname)
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE c.relkind='S' AND n.nspname !~ '^pg_'
ORDER BY n.nspname COLLATE "C",c.relname COLLATE "C"
\gexec
SQL
}
capture src "$B/source"
if grep -Fxq redis "$B/running"; then
  "${C[@]}" exec -T redis sh -ec 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli --raw CONFIG GET dir' >"$B/redis-dir"
  test "$(tail -1 "$B/redis-dir")" = /data
fi
"${C[@]}" stop -t 120 redis postgres
for service in postgres redis; do
  cid=$("${C[@]}" ps -aq "$service")
  test -n "$cid"
  test "$("${D[@]}" inspect --format '{{.State.Running}} {{.State.OOMKilled}} {{.State.ExitCode}}' "$cid")" = 'false false 0'
done
read_volume() {
  "${D[@]}" run --rm --network none --read-only --entrypoint tar \
    --mount "type=volume,source=$1,target=/source,readonly" "$PG" \
    --sort=name --numeric-owner -C /source -cpf - .
}
write_volume() {
  "${D[@]}" run --rm -i --network none --entrypoint tar \
    --mount "type=volume,source=$1,target=/target,volume-nocopy" "$PG" \
    --numeric-owner -xpf - -C /target <"$2"
}
volumes_before=$("${D[@]}" volume ls --format '{{.Name}}')
for v in "${snapshot_volumes[@]}"; do
  test -z "$("${D[@]}" ps -q --filter "volume=aiinterview_${v}_data")"
  ! grep -Fxq "$R-$v" <<<"$volumes_before" || exit 1
  read_volume "aiinterview_${v}_data" >"$B/$v.tar"
  test -s "$B/$v.tar"
  tar -tf "$B/$v.tar" >/dev/null
  "${D[@]}" volume create --label "p8.snapshot=${B##*/}" "$R-$v" >/dev/null
  write_volume "$R-$v" "$B/$v.tar"
  # Сравниваются байты файлов, порядок, режим, UID/GID, ссылки и mtime из tar.
  read_volume "$R-$v" | cmp -s "$B/$v.tar" -
done
(cd "$B" && shasum -a 256 postgres.tar redis.tar media.tar >sha256 && shasum -a 256 -c sha256)
"${D[@]}" run -d --name "$R" --network none --cpus .75 --memory 1024m \
  --env-file "$B/postgres.env" \
  --mount "type=volume,source=$R-postgres,target=/var/lib/postgresql,volume-nocopy" \
  "$PG" >"$B/restore.cid"
ready=0
for i in {1..60}; do
  if "${D[@]}" exec "$R" pg_isready -h 127.0.0.1 >/dev/null; then ready=1; break; fi
  sleep 1
done
test "$ready" = 1
db() {
  "${D[@]}" exec -i "$R" sh -ec 'exec "$@" -U "$POSTGRES_USER" -d "$POSTGRES_DB"' sh "$@"
}
capture db "$B/restored-db"
cmp -s "$B/source/schema" "$B/restored-db/schema"
cmp -s "$B/source/data" "$B/restored-db/data"
"${D[@]}" stop -t 90 "$R" >/dev/null
"${D[@]}" run -d --name "$R-redis-check" --network none --cpus .25 --memory 192m \
  --mount "type=volume,source=$R-redis,target=/data,volume-nocopy" \
  --mount "type=bind,source=$PWD/.local/redis/redis.conf,target=/usr/local/etc/redis/redis.conf,readonly" \
  --env-file "$B/redis.env" "$REDIS" redis-server /usr/local/etc/redis/redis.conf >"$B/restore-redis.cid"
ready=0
for i in {1..60}; do
  if "${D[@]}" exec "$R-redis-check" sh -ec 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli --raw ping' | grep -Fxq PONG; then ready=1; break; fi
  sleep 1
done
test "$ready" = 1
"${D[@]}" exec "$R-redis-check" sh -ec 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli --raw INFO persistence' |
  tr -d '\r' >"$B/restored-redis.persistence"
grep -Fxq 'loading:0' "$B/restored-redis.persistence"
grep -Fxq 'aof_enabled:1' "$B/restored-redis.persistence"
"${D[@]}" stop -t 90 "$R-redis-check" >/dev/null
phase snapshot-verified
```

При утрате Bash-сессии использовать только сохранённый каталог `snapshot.*` конкретного запуска, повторно объявить `D`, `C`, `R`, `snapshot_volumes`, `phase`, `read_volume`, `write_volume` и `src` из этого пакета. Массив `C` строится из того же файла и project name. Проверить `config.sha256`, принадлежность исходных volumes и `sha256` перед любым cutover. `phase` нельзя устанавливать вручную из предположения о предыдущем шаге. Если `ingress-pending` или `ingress-open`, применять только процедуру после ingress. Если файл отсутствует или повреждён, сохранить текущий runtime и остановиться до сверки состояния. Не запускать одновременно два исполнения P8.

Для проверки Redis перед остановкой исходного сервиса сверить, что `CONFIG GET dir` указывает `/data`, AOF/RDB не вынесены, а у проверочной копии `INFO persistence` показывает `loading:0` и `aof_enabled:1`. Остановленные одноразовые restore-контейнеры можно снять по записанным IDs без `-v` после проверок. Если каталог данных нестандартен, запрещено развернуть пустую БД как восстановление. Источник и восстановленные volumes остаются изолированными до решения о cutover.

**Проверка сохранности для существующей схемы.** Ветка допускает актуальную БД и зависимые хвосты `accounts.0002–0003`, `catalog.0002–0004`, `evaluation.0002`, `interviews.0002–0009`. Все начальные миграции приложений и все зависимости Django должны быть применены. Существующие тома относятся к существующей установке, даже если база пуста. Неизвестная, дублирующаяся или непоследовательная история, отсутствующая начальная миграция, ожидающая миграция Django или расхождение истории с DDL → BLOCKED по P8.2-03. Для `catalog.0002/0003` нормализуется только доказанная чужая ссылка. `catalog.0004` добавляет `[]`, включая исторические ревизии; исторические sources заполняются на стадии seed. `interviews.0009` сохраняет каждое поле, включая `updated_at`.

```bash
"${C[@]}" run --rm --no-deps -T -e 'PGOPTIONS=-c default_transaction_read_only=on' \
  backend python - >"$B/approved-migrations.pending" <<'PYPLAN'
import sys
import django

django.setup()
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

executor = MigrationExecutor(connection)
loader = executor.loader
loader.check_consistent_history(connection)
unknown = loader.applied_migrations.keys() - loader.disk_migrations.keys()
if unknown:
    sys.exit("BLOCKED: unknown applied migrations " + repr(sorted(unknown)))
allowed = {
    ("accounts", "0002_user_uniq_user_email_ci"),
    ("accounts", "0003_accountdeletion_attempts_and_more"),
    ("catalog", "0002_questionrevision_uniq_revision_question_id"),
    ("catalog", "0003_cleanup_invalid_active_revisions"),
    ("catalog", "0004_questionrevision_sources"),
    ("evaluation", "0002_evaluation_evaluation_score_0_100"),
    ("interviews", "0002_answer_error_job_and_more"),
    ("interviews", "0003_backfill_answer_error_job"),
    ("interviews", "0004_clear_unsupported_error_job"),
    ("interviews", "0005_audiocleanup_job_physical_attempts_joboutbox"),
    ("interviews", "0006_job_llm_budgets_item_decision"),
    ("interviews", "0007_job_republish_count"),
    ("interviews", "0008_job_queue_deadline"),
    ("interviews", "0009_job_updated_at_clock"),
}
for migration, backwards in executor.migration_plan(loader.graph.leaf_nodes()):
    key = migration.app_label, migration.name
    if backwards or key not in allowed:
        sys.exit("BLOCKED: unsupported delta " + ".".join(key))
    print("|".join(key))
PYPLAN
LC_ALL=C sort "$B/applied-migrations" | uniq -d >"$B/duplicate-migrations"
test ! -s "$B/duplicate-migrations"
mv "$B/approved-migrations.pending" "$B/approved-migrations"
OLD_MIGRATION_ID=$(src psql -XAt -v ON_ERROR_STOP=1 -c 'SELECT coalesce(max(id),0) FROM django_migrations')
[[ "$OLD_MIGRATION_ID" =~ ^[0-9]+$ ]]
MIGRATION_KEYS=$(awk -F'|' '{printf "%s%s.%s", sep, $1, substr($2,1,4); sep=","}' "$B/approved-migrations")
OLD_CT_ID=$(src psql -XAt -v ON_ERROR_STOP=1 -c 'SELECT coalesce(max(id),0) FROM django_content_type')
OLD_PERM_ID=$(src psql -XAt -v ON_ERROR_STOP=1 -c 'SELECT coalesce(max(id),0) FROM auth_permission')
[[ "$OLD_CT_ID" =~ ^[0-9]+$ && "$OLD_PERM_ID" =~ ^[0-9]+$ ]]
cat >"$B/permission-delta.py" <<'PYPERM'
import sys
import django

django.setup()
from django.apps import apps
from django.contrib.auth.models import Permission
from django.contrib.auth.management import _get_all_permissions
from django.contrib.contenttypes.models import ContentType

phase, ct_id, perm_id = sys.argv[1:]
ct_qs = ContentType.objects.all()
p_qs = Permission.objects.all()
rows = []
if phase == "expected":
    if int(ct_id) < 0 or int(perm_id) < 0:
        sys.exit("invalid migration baseline")
    existing_ct = set(ct_qs.values_list("app_label", "model"))
    existing_p = set(p_qs.values_list("content_type__app_label", "content_type__model", "codename"))
    for model in apps.get_models():
        opts = model._meta
        key = opts.app_label, opts.model_name
        if key not in existing_ct:
            rows.append(("ct", *key))
        for codename, name in _get_all_permissions(opts):
            if (*key, codename) not in existing_p:
                rows.append(("perm", *key, codename, name))
else:
    rows += [("ct", *r) for r in ct_qs.filter(id__gt=int(ct_id)).values_list("app_label", "model")]
    rows += [("perm", *r) for r in p_qs.filter(id__gt=int(perm_id)).values_list(
        "content_type__app_label", "content_type__model", "codename", "name")]
for row in sorted(rows):
    print("|".join(row))
PYPERM
if [ -s "$B/approved-migrations" ]; then
  "${C[@]}" run --rm --no-deps -T backend python - expected "$OLD_CT_ID" "$OLD_PERM_ID" \
    <"$B/permission-delta.py" >"$B/permissions.expected"
else
  : >"$B/permissions.expected"
fi
capture src "$B/expected" expected
while IFS='|' read -r app name; do
  "${C[@]}" run --rm --no-deps -T -e 'PGOPTIONS=-c default_transaction_read_only=on' \
    backend python manage.py sqlmigrate "$app" "$name" >"$B/$app-$name.sql"
done <"$B/approved-migrations"
```

Сопоставить сохранённый `migrate --plan` с `approved-migrations`. После допуска P8.2-03 и выполненного для непустого плана `migrate --noinput`, до seed:

> **Errata media-gate (одобрено владельцем, 2026-12-07).** Проверки
> `read_volume aiinterview_media_data | cmp -s "$B/media.tar" -` (post-migrate,
> после первого и после второго импорта) сравнивают байты tar. Docker обновляет
> mtime корневого каталога тома при каждом монтировании, поэтому для пустого
> media-тома побайтовое сравнение принципиально недостижимо, хотя содержимое не
> меняется (в снимке и в томе только `./`, 0 файлов). Новое правило — сравнение
> содержимого через манифест: отсортированный список записей с типом, путём,
> размером, правами, владельцем и SHA-256 для regular files; mtime каталогов
> исключается; для пустого тома требуется 0 записей (кроме корня) с обеих сторон.
> Манифест исходного состояния извлекается из сохранённого `$B/media.tar`,
> текущий — чтением тома; сравнение `cmp -s` манифестов. Область — только
> media-проверки P8.2-03; схема, counts, sequences, permissions, DDL и БД не
> ослабляются. Статус плана остаётся `APPROVED_FOR_IMPLEMENTATION`.

```bash
media_manifest() {
  local tarfile=$1 output=$2
  backend/.venv/bin/python - "$tarfile" "$output" <<'PYMANIFEST'
import hashlib
import json
import sys
import tarfile

source, dest = sys.argv[1:]
rows = []
with tarfile.open(source, "r:") as archive:
    for member in archive.getmembers():
        name = member.name
        while name.startswith("./"):
            name = name[2:]
        if name in ("", "."):
            continue
        if name.startswith("/") or ".." in name.split("/"):
            sys.exit("BLOCKED: unsafe media path")
        if member.isfile():
            kind = "file"
        elif member.isdir():
            kind = "dir"
        elif member.issym():
            kind = "symlink"
        elif member.islnk():
            kind = "hardlink"
        else:
            kind = "other"
        digest = ""
        if kind == "file":
            handle = archive.extractfile(member)
            if handle is None:
                sys.exit("BLOCKED: missing media file")
            digest = hashlib.sha256(handle.read()).hexdigest()
        rows.append({
            "path": name,
            "type": kind,
            "size": member.size,
            "mode": oct(member.mode & 0o7777),
            "uid": member.uid,
            "gid": member.gid,
            "sha256": digest,
            "linkname": member.linkname if kind in ("symlink", "hardlink") else "",
        })
rows.sort(key=lambda row: row["path"])
with open(dest, "w", encoding="utf-8") as out:
    for row in rows:
        out.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")
PYMANIFEST
}
media_gate() {
  local label=$1
  media_manifest "$B/media.tar" "$B/media.manifest.$label.expected"
  read_volume aiinterview_media_data >"$B/media.$label.current.tar"
  media_manifest "$B/media.$label.current.tar" "$B/media.manifest.$label.current"
  cmp -s "$B/media.manifest.$label.expected" "$B/media.manifest.$label.current"
  test "$(wc -l <"$B/media.manifest.$label.expected")" = "$(wc -l <"$B/media.manifest.$label.current")"
}
```

```bash
case ",$MIGRATION_KEYS," in
  *,interviews.0005,*)
    src psql -XAt -v ON_ERROR_STOP=1 -c \
      'SELECT (SELECT count(*) FROM interviews_audiocleanup)+(SELECT count(*) FROM interviews_joboutbox)' | grep -Fx 0 ;;
esac
capture src "$B/migrated" actual
"${C[@]}" run --rm --no-deps -T backend python - actual "$OLD_CT_ID" "$OLD_PERM_ID" \
  <"$B/permission-delta.py" >"$B/permissions.actual"
cmp -s "$B/permissions.expected" "$B/permissions.actual"
for stage in expected migrated; do
  sed -E '/^public\.(django_migrations|django_content_type|auth_permission)_id_seq\|/d' \
    "$B/$stage/data" >"$B/data.$stage"
done
check_sequence() {
  local name=$1 n=$2 prior called before after
  before=$(sed -n "s/^public.${name}|//p" "$B/expected/data")
  after=$(sed -n "s/^public.${name}|//p" "$B/migrated/data")
  if [ "$n" = 0 ]; then
    test "$before" = "$after"
  else
    IFS='|' read -r prior called <<<"$before"
    [[ "$prior" =~ ^[0-9]+$ && "$called" =~ ^[tf]$ ]]
    [ "$called" = t ] || prior=$((prior-1))
    test "$after" = "$((prior+n))|t"
    test "$(src psql -XAt -v ON_ERROR_STOP=1 -c "SELECT increment_by FROM pg_sequences WHERE schemaname='public' AND sequencename='$name'")" = 1
  fi
}
check_sequence django_content_type_id_seq "$(awk -F'|' '$1 == "ct" {n++} END {print n+0}' "$B/permissions.actual")"
check_sequence auth_permission_id_seq "$(awk -F'|' '$1 == "perm" {n++} END {print n+0}' "$B/permissions.actual")"
cmp -s "$B/data.expected" "$B/data.migrated"
src psql -XAt -v ON_ERROR_STOP=1 -c \
  "SELECT app,name FROM django_migrations WHERE id>$OLD_MIGRATION_ID ORDER BY id" >"$B/new-migrations"
cmp -s "$B/approved-migrations" "$B/new-migrations"
check_sequence django_migrations_id_seq "$(awk 'END {print NR}' "$B/approved-migrations")"
diff -u "$B/source/schema" "$B/migrated/schema" >"$B/schema-delta" || test "$?" = 1
media_gate post-migrate
```

Проверить структуру diff по сохранённому `sqlmigrate`: `catalog.0002` добавляет `uniq_revision_question_id` и валидированный составной `fk_question_active_revision_owned`, `catalog.0003` не меняет схему, `catalog.0004` добавляет `sources jsonb NOT NULL`. `accounts.0003` добавляет три поля account deletion и уникальность по `user_id`. `accounts.0002` добавляет регистронезависимый unique email, `evaluation.0002` ограничивает score. `interviews.0002` добавляет nullable поля, 0003 заполняет только однозначную failed-задачу с тем же generation, 0004 очищает только неподдерживаемую ссылку, 0005 создаёт две пустые таблицы и счётчик, 0006–0008 добавляют поля и их заявленные значения, `0009` меняет Django default. Если ограничение не проходит на старых данных, данные не нормализовать автоматически: сохранить пробы и оставить ingress закрытым. Перед запуском проверить составной FK и на уже применённом каталоге. При пустом плане `cmp -s "$B/source/schema" "$B/migrated/schema"` обязателен. Любой неожиданный diff или неверный digest блокирует ingress.

**Первый и второй seed.** До и после первого импорта заполнить `$B/seed-before.jsonl` и `$B/seed-after.jsonl`, используя функцию ниже. Для свежей установки использовать свежий `B` из P8.2-03, объявить `src`, `schema`, `capture` как выше и сделать исходный снимок после migrate. Функцию `seed` объявить из P8.2-03 до запуска блока. Служебные таблицы и sequences вне каталога сравниваются автоматически. Для seed сохраняются полные старые и новые строки каталога в закрытом каталоге, чтобы отдельно проверить разрешённые изменения каждой строки.


```bash
catalog_rows() {
  src psql -XqAt -v ON_ERROR_STOP=1 <<'SQLCAT'
SELECT format('SELECT jsonb_build_array(%L, id, to_jsonb(t)) FROM %I.%I t ORDER BY id',
              c.relname, n.nspname, c.relname)
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND c.relkind='r' AND c.relname LIKE 'catalog\_%'
ORDER BY c.relname
\gexec
SQLCAT
}
catalog_rows >"$B/seed-before.jsonl"
capture src "$B/seed-input"
seed --check
seed
catalog_rows >"$B/seed-after.jsonl"
capture src "$B/seed1"
sed '/^public.catalog_/d' "$B/seed-input/data" >"$B/seed-input.non-catalog"
sed '/^public.catalog_/d' "$B/seed1/data" >"$B/seed1.non-catalog"
cmp -s "$B/seed-input.non-catalog" "$B/seed1.non-catalog"
cmp -s "$B/seed-input/schema" "$B/seed1/schema"
media_gate seed1
PYTHONPATH="$PWD/backend" DJANGO_SETTINGS_MODULE=config.settings DJANGO_SECRET_KEY=p8-offline \
  POSTGRES_PASSWORD=p8-offline REDIS_PASSWORD=p8-offline \
  backend/.venv/bin/python - "$B/seed-before.jsonl" "$B/seed-after.jsonl" "${HISTORY_ROOT:-}" <<'PYSEED'
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

def require(condition, label):
    if not condition:
        sys.exit("FAIL seed: " + label)

import django
django.setup()
from apps.catalog.content import load_catalog_content
from apps.catalog.importing import (
    _agreed_sources, _immutable_fields_match, _source_candidates, _source_payload,
    question_uuid,
)

def read(name):
    result = {}
    with Path(name).open() as handle:
        for line in handle:
            table, pk, row = json.loads(line)
            result[(table, pk)] = row
    return result

old, new = map(read, sys.argv[1:3])
current = load_catalog_content(Path("content"))
history = [load_catalog_content(Path(sys.argv[3]))] if sys.argv[3] else []
candidates = _source_candidates([current, *history])
current_questions = {str(question_uuid(q.question_id)): q for q in current.questions}

def rows(table):
    return {key[1]: row for key, row in new.items() if key[0] == "catalog_" + table}

def ns(row):
    return SimpleNamespace(**row)

specs, techs, topics = rows("specialization"), rows("technology"), rows("topic")
questions, revisions = rows("question"), rows("questionrevision")
links = rows("specializationtopic")
spec_id = {row["slug"]: pk for pk, row in specs.items()}
tech_id = {row["slug"]: pk for pk, row in techs.items()}
topic_id = {(techs[row["technology_id"]]["slug"], row["slug"]): pk for pk, row in topics.items()}
rev_id = {(row["question_id"], row["revision"]): pk for pk, row in revisions.items()}
expected_fields = {}
for item in current.specializations:
    expected_fields[("catalog_specialization", spec_id[item.slug])] = {"name": item.name}
for tech in current.technologies:
    expected_fields[("catalog_technology", tech_id[tech.slug])] = {"name": tech.name}
    for item in tech.topics:
        expected_fields[("catalog_topic", topic_id[(tech.slug, item.slug)])] = {"name": item.name}
link_ids = {(row["specialization_id"], row["topic_id"]): pk for pk, row in links.items()}
for spec in current.specializations:
    for ref in spec.topics:
        link = link_ids[(spec_id[spec.slug], topic_id[(ref.technology_slug, ref.topic_slug)])]
        expected_fields[("catalog_specializationtopic", link)] = {}

def question_context(question):
    topic = topics[question["topic_id"]]
    return SimpleNamespace(pk=question["id"], level=question["level"],
                           specialization=ns(specs[question["specialization_id"]]),
                           topic=SimpleNamespace(slug=topic["slug"], technology=ns(techs[topic["technology_id"]])))

for pk, entry in current_questions.items():
    q = questions[pk]
    require(q["specialization_id"] == spec_id[entry.specialization_slug]
            and q["topic_id"] == topic_id[(entry.technology_slug, entry.topic_slug)]
            and q["level"] == entry.level, "question identity")
    revision_pk = rev_id[(pk, entry.version)]
    require(_immutable_fields_match(ns(revisions[revision_pk]), entry), "revision body")
    before = old.get(("catalog_question", pk), {})
    expected_fields[("catalog_question", pk)] = {
        "active_revision_id": revision_pk if entry.verified else before.get("active_revision_id"),
    }
    key = ("catalog_questionrevision", revision_pk)
    versions = candidates[(question_uuid(entry.question_id), entry.version)]
    if key not in old:
        blank = ns({**revisions[revision_pk], "sources": []})
        expected_fields[key] = {"sources": ((_agreed_sources(question_context(q), blank, versions) or [])
                                           if entry.verified else _source_payload(entry))}

for (table, pk), before in old.items():
    if table != "catalog_questionrevision":
        continue
    question_id = before["question_id"]
    versions = candidates.get((UUID(question_id), before["revision"]), [])
    value = _agreed_sources(question_context(questions[question_id]), ns(before), versions)
    if value is not None:
        expected_fields[(table, pk)] = {"sources": value}

require(not (old.keys() - new.keys()), "removed catalog row")
require((new.keys() - old.keys()) <= expected_fields.keys(), "unexpected new catalog row")
for key, actual in new.items():
    fields = expected_fields.get(key, {})
    if key in old:
        before = old[key]
        require(actual == {**before, **fields}, "existing row delta")
    else:
        require(all(actual.get(field) == value for field, value in fields.items()), "new row values")
print(f"PASS catalog input and exact delta, {len(new) - len(old)} added")
PYSEED
# Второй импорт запускается той же функцией с тем же history root.
seed
capture src "$B/seed2"
cmp -s "$B/seed1/data" "$B/seed2/data"
cmp -s "$B/seed1/schema" "$B/seed2/schema"
media_gate seed2
```

Первый импорт проверяется по конечному набору ожидаемых включений и точным изменениям старых строк. Старые `sources` сохраняются. Новые `sources` и backfill для исторической ревизии сверяются с совпавшими кандидатами и строгим правилом `_agreed_sources`. Для запуска Python сверки использовать установленный backend/.venv. Она читает только локальные входные файлы и не открывает БД. Второй импорт — точный digest всех строк и sequences. Существующую media проверить после каждого импорта через `media_gate seed1`/`media_gate seed2` (manifest содержимого, не байты tar). В свежей media подтвердить отсутствие файлов до открытия ingress. В оба импорта передать одинаковый history root, если такой источник есть.

**До сборки** сверить `$B/images` со списком имеющихся контейнеров. Для существующей системы сохранить данные о runtime и pinned images; если backend/Redis ещё не существовали, rollback ограничивается проверенным восстановлением PostgreSQL и media в отдельные volumes с закрытым входом. После открытия входа автоматического rollback нет. Для существующей среды перед cutover на новую схему сохранить snapshot, дождаться drainage или остановиться, если остаются pending/processing jobs и неопубликованный outbox, с которыми требуется отдельное решение. Команда чтения очереди после freeze: `src psql -XAt -v ON_ERROR_STOP=1 -c "SELECT count(*) FROM interviews_job WHERE state IN ('pending','processing'); SELECT count(*) FROM interviews_joboutbox WHERE published_at IS NULL;"`. Требуются два нуля. Это исключает переключение БД при выполняющихся worker jobs; Redis не очищать.

**Отмена до миграции.** Если manifest, restore, drainage или допуск P8.2-03 не прошёл, выполнить в том же Bash после проверки неизменности исходных томов. Допустим `phase` только `closing-ingress` или `snapshot-verified`. Для прежнего proxy взять `PORT` из исходной конфигурации P8.2-01. Если уже был вызван `migrate --noinput` либо первый seed, использовать rollback ниже.

```bash
(
set -euo pipefail
case "$(cat "$B/phase")" in closing-ingress|snapshot-verified) ;; *) exit 1 ;; esac
trap 'rc=$?; if [ "$rc" -ne 0 ]; then "${C[@]}" stop -t 30 proxy >&2 || true; fi' EXIT
shasum -a 256 -c "$B/config.sha256" >/dev/null
while read -r service id; do
  actual=$("${C[@]}" ps -aq "$service")
  test -n "$actual"
  test "$("${D[@]}" inspect --format '{{.Id}}' "$actual")" = "$id"
  expected_image=$(awk -v svc="$service" '$1==svc {print $2}' "$B/images")
  test -n "$expected_image"
  test "$("${D[@]}" inspect --format '{{.Image}}' "$actual")" = "$expected_image"
done <"$B/containers"
for service in postgres redis backend dispatcher recovery sweeper worker proxy; do
  if grep -Fxq "$service" "$B/running"; then "${C[@]}" start "$service"; fi
done
for service in postgres redis; do
  if ! grep -Fxq "$service" "$B/running"; then "${C[@]}" stop -t 30 "$service"; fi
done
"${C[@]}" ps --services --filter status=running | LC_ALL=C sort >"$B/resumed"
LC_ALL=C sort "$B/running" >"$B/running.sorted"
cmp -s "$B/running.sorted" "$B/resumed"
if grep -Fxq proxy "$B/running"; then
  curl -fsS --noproxy '*' --cacert .local/tls/ca.crt --max-time 10 \
    --retry 5 --retry-connrefused --retry-delay 2 \
    --output /dev/null "https://localhost:${PORT:?original TLS port required}/health/live"
fi
phase resumed
)
```

Если proxy был включён, дополнительно зафиксировать результат прежнего TLS readiness. `compose start` сохраняет конфигурацию и образ существующего контейнера после сборки новых образов. При неоднозначном состоянии держать ingress закрытым и использовать согласованное восстановление.

**Команды отката до открытия ingress.** Автоматически вернуть подтверждённое исходное состояние только при закрытом ingress и отсутствии новых пользовательских записей после снимка. Сначала остановить все сервисы изменённого проекта. Проверенные отдельные volumes и исходные образы подключить тем же project name через override. После открытия ingress сначала сохранить новый снимок текущего состояния и получить решение владельца о согласовании старых и новых данных.

```bash
test "$(cat "$B/phase")" = mutation-pending
(cd "$B" && shasum -a 256 -c sha256)
shasum -a 256 -c "$B/config.sha256" >/dev/null
proxy_id=$("${C[@]}" ps -aq proxy)
if [ -n "$proxy_id" ]; then
  test "$("${D[@]}" inspect --format '{{.State.Running}}' "$proxy_id")" = false
fi
phase rollback-pending
"${C[@]}" stop -t 120 proxy backend dispatcher recovery sweeper worker redis postgres
for v in "${snapshot_volumes[@]}"; do
  test "$("${D[@]}" volume inspect --format '{{index .Labels "p8.snapshot"}}' "$R-$v")" = "${B##*/}"
  test -z "$("${D[@]}" ps -q --filter "volume=$R-$v")"
  # Повторно положить исходные байты, поскольку проверочные БД и Redis уже запускались.
  # Использовать новые пустые тома, см. блок ниже. Сохранить все проверочные копии.
done
RB="$R-cutover"
volumes_before=$("${D[@]}" volume ls --format '{{.Name}}')
for v in "${snapshot_volumes[@]}"; do
  ! grep -Fxq "$RB-$v" <<<"$volumes_before" || exit 1
  "${D[@]}" volume create --label "p8.snapshot=${B##*/}" "$RB-$v" >/dev/null
  write_volume "$RB-$v" "$B/$v.tar"
  read_volume "$RB-$v" | cmp -s "$B/$v.tar" -
done
RB_FILE="$B/rollback.yaml"
{
  printf 'services:\n'
  while read -r service image; do
    tag="$RB-$service:local"
    "${D[@]}" image tag "$image" "$tag"
    printf '  %s:\n    image: %s\n    pull_policy: never\n' "$service" "$tag"
  done <"$B/images"
  printf 'volumes:\n'
  for v in "${snapshot_volumes[@]}"; do
    printf '  %s_data:\n    name: %s-%s\n    external: true\n' "$v" "$RB" "$v"
  done
} >"$RB_FILE"
RB_C=("${C[@]}" -f "$RB_FILE")
"${RB_C[@]}" config --quiet
resume_failed() {
  status=$?
  if [ "$status" -ne 0 ]; then
    "${RB_C[@]}" stop -t 120 proxy backend dispatcher recovery sweeper worker >/dev/null 2>&1 || true
  fi
}
trap resume_failed EXIT
for service in postgres redis backend dispatcher recovery sweeper worker proxy; do
  if grep -Fxq "$service" "$B/running"; then
    grep -Eq "^$service sha256:[[:xdigit:]]{64}$" "$B/images"
    "${RB_C[@]}" up -d --no-deps --no-build --wait --wait-timeout 120 "$service"
    if [ "$service" = backend ]; then
      "${RB_C[@]}" exec -T backend python manage.py wait_for_schema --timeout 60
    fi
  fi
done
"${RB_C[@]}" ps --services --filter status=running | LC_ALL=C sort >"$B/rollback-running"
LC_ALL=C sort "$B/running" >"$B/running.sorted"
cmp -s "$B/running.sorted" "$B/rollback-running"
if grep -Fxq proxy "$B/running"; then
  curl -fsS --noproxy '*' --max-time 10 --cacert .local/tls/ca.crt \
    --output /dev/null "https://localhost:$PORT/health/ready"
fi
phase rollback-complete
trap - EXIT
```

Зарегистрировать `$RB_FILE` как обязательный Compose override для дальнейшего управления этой установкой. Штатные команды без override адресуют другие тома. При FAIL оставить ingress и writers выключенными, все снимки и тома сохранены. Для fresh-install до ingress остановить созданные сервисы, сохранить созданные тома и диагностику, повтор в том же окружении только после определения точки остановки.

**Приёмка:** восстановлены три изолированных тома и проверены PostgreSQL и Redis. Совпадают схема, мультимножество всех строк с counts, sequences и media. Миграция и два импорта проверяются следующим пакетом; приватные материалы до P9, внешние отчёты без данных.

### P8.2-03 — миграция, каталог и запуск

**Назначение:** применить актуальную схему и каталог, восстановить работу сервисов.

**Зависимости:** P8.2-02 PASS или подтверждённая проверенная ветка fresh-install; P8.3-01 PASS до первой миграции существующей БД.

**Исходное состояние:** миграции включая `interviews.0009` существуют; фактически применённые неизвестны. `seed_catalog` поддерживает `--check` и `--history-root`; источник исторической ревизии нельзя подменять современным.

**Читать:** `scripts/{up,migrate,seed}`, `backend/apps/catalog/management/commands/seed_catalog.py`, `backend/apps/catalog/importing.py`, `backend/apps/common/readiness.py`.

**Изменить:** NO_CODE_CHANGES.

**Алгоритм:** собрать только проектные backend images, показать `migrate --plan`, сохранить counts и источники исторических ревизий; выполнить миграцию, сравнить counts, seed --check, seed дважды; повтор не создаёт revisions и не заменяет исторические источники. Запустить существующие компоненты, проверить HTTP health, TLS health с CA, PostgreSQL, Redis, worker/dispatcher/sweeper/recovery и native STT отдельно. Фоновая работа должна быть восстановлена только после схемы.

**Допуск до записи.** Выполнять блоки в Bash с `set -euo pipefail` и `umask 077`. Для существующей установки нужен `phase=snapshot-verified` из P8.2-02, SHA-256 снимка и исходной конфигурации должны совпасть. Fresh-install подтверждается только инвентаризацией P8.2-02 без контейнеров, сети и трёх томов проекта. Объявить `C`, `src`, `schema` и `capture` как в P8.2-02, сбросить `R` и создать новый приватный `B=$(mktemp -d "$PWD/.local/p8/fresh.XXXXXX")`. Ошибка инвентаризации, существующие ресурсы или неоднозначность → BLOCKED, применение запрещено.

```bash
./scripts/preflight --heavy
# Existing: начать с неизменных экземпляров из snapshot. Fresh создаёт новые.
if [ -n "${R:-}" ]; then
  test "$(cat "$B/phase")" = snapshot-verified
  (cd "$B" && shasum -a 256 -c sha256)
  shasum -a 256 -c "$B/config.sha256" >/dev/null
  "${C[@]}" up -d --no-recreate --no-deps --wait --wait-timeout 90 postgres
else
  "${C[@]}" up -d --no-deps --wait --wait-timeout 90 postgres
fi
"${C[@]}" build backend worker dispatcher sweeper recovery
if [ -n "${R:-}" ]; then
  src psql -XAt -v ON_ERROR_STOP=1 -c \
    'SELECT app,name FROM public.django_migrations ORDER BY app,name,id' \
    >"$B/applied-migrations" 2>"$B/history.stderr"
fi
"${C[@]}" run --rm --no-deps -T -e 'PGOPTIONS=-c default_transaction_read_only=on' \
  backend python manage.py migrate --plan >"$B/migrate-plan.txt" 2>"$B/migrate-plan.stderr"
```

**Существующая БД.** Выполнить preflight и расчёт ожидаемого состояния из P8.2-02. Сохранить stderr Python и SQL в приватном `$B/preflight.stderr`. Проверить, что сначала пройдены согласованность графа и allowlist, затем выполнить DDL gate ниже. Он строит эталон исключительно для **уже применённой** истории, без копирования данных. Это один локальный прогон DDL на пустой PostgreSQL в отдельном контейнере с тем же PG image ID и без сети. Образы не загружать. Проектный PostgreSQL и его volumes в эталонный контейнер не передаются.

```bash
(
  set -euo pipefail
  PG=$(awk '$1=="postgres" {print $2}' "$B/images")
  APP=$("${D[@]}" image inspect --format '{{.Id}}' aiinterview-backend)
  REF=$("${D[@]}" run --pull=never -d --rm --network none --cpus .5 --memory 512m \
    --tmpfs /var/lib/postgresql:rw,size=256m \
    -e POSTGRES_DB=p8_ddl -e POSTGRES_USER=p8_ddl -e POSTGRES_HOST_AUTH_METHOD=trust "$PG")
  trap '"${D[@]}" stop -t 30 "$REF" >/dev/null' EXIT
  ready=0
  for attempt in {1..60}; do
    if "${D[@]}" exec "$REF" pg_isready -h 127.0.0.1 -U p8_ddl -d p8_ddl >/dev/null; then
      ready=1
      break
    fi
    sleep 1
  done
  test "$ready" = 1
  "${D[@]}" run --pull=never --rm -i --network "container:$REF" --cpus .5 --memory 384m \
    -e DJANGO_SETTINGS_MODULE=config.settings -e DJANGO_SECRET_KEY=p8-ddl-only \
    -e POSTGRES_HOST=127.0.0.1 -e POSTGRES_DB=p8_ddl -e POSTGRES_USER=p8_ddl \
    -e POSTGRES_PASSWORD=p8-ddl-only -e REDIS_PASSWORD=p8-ddl-only \
    "$APP" python -c '
import sys
import django

django.setup()
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

with connection.cursor() as cursor:
    cursor.execute("SELECT current_database(), current_user")
    if cursor.fetchone() != ("p8_ddl", "p8_ddl"):
        sys.exit("BLOCKED: wrong DDL database")
selected = {tuple(line.strip().split("|")) for line in sys.stdin if line.strip()}
executor = MigrationExecutor(connection)
if not selected or executor.loader.applied_migrations:
    sys.exit("BLOCKED: invalid DDL baseline")
graph = executor.loader.graph
plan = [(migration, backwards) for migration, backwards in executor.migration_plan(graph.leaf_nodes())
        if (migration.app_label, migration.name) in selected]
keys = {(migration.app_label, migration.name) for migration, _ in plan}
parents = {parent.key for key in keys for parent in graph.node_map[key].parents}
if keys != selected or not parents <= keys or any(backwards for _, backwards in plan):
    sys.exit("BLOCKED: inconsistent DDL reference history")
executor.migrate(sorted(keys - parents), plan=plan)
if set(executor.recorder.applied_migrations()) != selected:
    sys.exit("BLOCKED: DDL reference history mismatch")
' <"$B/applied-migrations" >"$B/ddl-reference.log" 2>&1
  dump_opts=(--schema-only --no-owner --no-acl --no-comments --no-security-labels)
  src pg_dump "${dump_opts[@]}" | sed '/^\\restrict /d; /^\\unrestrict /d' >"$B/ddl-source.sql"
  "${D[@]}" exec "$REF" pg_dump -U p8_ddl -d p8_ddl "${dump_opts[@]}" |
    sed '/^\\restrict /d; /^\\unrestrict /d' >"$B/ddl-expected.sql"
  diff -u "$B/ddl-expected.sql" "$B/ddl-source.sql" >"$B/ddl.diff"
)
```

Для актуальной БД пустой `approved-migrations` разрешает перейти к проверке сохранности и seed без вызова `migrate --noinput`. Для допустимого непустого хвоста сравнить список с `migrate-plan.txt` и применить его целиком. DDL gate сравнивает структуру, включая таблицы, колонки, ограничения, индексы и sequences. Владельцы и ACL сохранены в физическом снимке и контролируются существующим сравнением схемы. Любая ошибка построения или diff блокируют применение.

**Чистая установка.** Проверить отсутствие существующих прикладных объектов и журнала в только что созданной PostgreSQL:

```bash
test "$(src psql -XAt -v ON_ERROR_STOP=1 -c "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema'")" = 0
"${C[@]}" run --rm --no-deps -T -e 'PGOPTIONS=-c default_transaction_read_only=on' \
  backend python - >"$B/fresh-migrations" 2>"$B/fresh-plan.stderr" <<'PYFRESH'
import sys
import django

django.setup()
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

executor = MigrationExecutor(connection)
graph = executor.loader.graph
plan = executor.migration_plan(graph.leaf_nodes())
keys = {(m.app_label, m.name) for m, _ in plan}
if (executor.recorder.has_table() or not keys or keys != set(graph.nodes)
        or len(keys) != len(plan) or any(backwards for _, backwards in plan)):
    sys.exit("BLOCKED: fresh graph")
for key in sorted(keys):
    print("|".join(key))
PYFRESH
```

Ожидается полный прямой граф. После миграции сравнить фактическую историю с `fresh-migrations`, проверить `migrate --check` и отсутствие пользовательских строк до seed.

**Применение.** Только после завершения всех проверок своей ветки последним действием preflight выполнить `printf '%s\n' PASS >"$B/migration-preflight"`. Любое прерывание до применения требует заново проверить выбранную ветку, baseline и конфигурацию. При BLOCKED записать причину, список применённых и ожидающих миграций, DDL/diff и stderr в `$B` в той мере, в которой их удалось получить. Сохранить архивы, контрольные суммы и volumes. Для существующей установки, пока фаза `snapshot-verified`, выполнить «Отмену до миграции» из P8.2-02: вернуть исходные контейнеры с исходными образами и томами через `compose start`, proxy последним, сверить исходный набор и прежний TLS. Если проверка идентичности или возврат не прошли, закрыть ingress и сохранить диагностику. Для fresh-install остановить только созданные сервисы и сохранить тома. До адресного решения по обнаруженному состоянию запрещены `--fake`, `--fake-initial`, reverse, правка истории вручную и удаление данных.

```bash
test "$(cat "$B/migration-preflight")" = PASS
if [ -n "${R:-}" ]; then
  test "$(cat "$B/phase")" = snapshot-verified
  test -f "$B/approved-migrations"
  shasum -a 256 -c "$B/config.sha256" >/dev/null
  phase mutation-pending
  if [ -s "$B/approved-migrations" ]; then
    "${C[@]}" run --rm --no-deps backend python manage.py migrate --noinput
  fi
else
  test -s "$B/fresh-migrations"
  "${C[@]}" run --rm --no-deps backend python manage.py migrate --noinput
fi
"${C[@]}" run --rm --no-deps backend python manage.py migrate --check
if [ -z "${R:-}" ]; then
  src psql -XAt -v ON_ERROR_STOP=1 -c 'SELECT app,name FROM public.django_migrations' |
    LC_ALL=C sort >"$B/fresh-applied"
  cmp -s "$B/fresh-migrations" "$B/fresh-applied"
  src psql -XAt -v ON_ERROR_STOP=1 -c \
    'SELECT (SELECT count(*) FROM accounts_user)+(SELECT count(*) FROM interviews_interview)+(SELECT count(*) FROM interviews_job)' |
    grep -Fx 0
fi
```

Для существующей БД с исходными Django таблицами выполнить post-migrate comparison из P8.2-02 сейчас. Для обоих вариантов применять первый и второй seed в точках, указанных в блоке сравнения выше. Использовать одну функцию, а в первой точке вызвать `seed --check` и `seed`, во второй точке — `seed`:

```bash
seed() {
  if [ -n "${HISTORY_ROOT:-}" ]; then
    test -d "$HISTORY_ROOT"
    "${C[@]}" run --rm --no-deps -T -v "$HISTORY_ROOT:/p8-history:ro" backend \
      python manage.py seed_catalog --history-root /p8-history "$@"
  else
    "${C[@]}" run --rm --no-deps -T backend python manage.py seed_catalog "$@"
  fi
}
```

Сохранить второй снимок, сравнить с первым. Только после PASS включить API и workers. Proxy после запуска backend перезапустить для повторного резолвинга upstream:

```bash
# Если доступность STT не подтверждается, отметить отдельно; API текста сохраняется.
./scripts/stt-start || printf '%s\n' 'BLOCKED native STT startup'
"${C[@]}" up -d --no-build --wait --wait-timeout 120 backend
"${C[@]}" exec -T backend python manage.py wait_for_schema --timeout 60
"${C[@]}" up -d --no-build --wait --wait-timeout 90 worker dispatcher sweeper recovery
if [ -n "${R:-}" ]; then phase ingress-pending; fi
"${C[@]}" up -d --no-build --wait --wait-timeout 90 proxy
"${C[@]}" restart proxy
if [ -n "${R:-}" ]; then phase ingress-open; fi
"${C[@]}" ps
"${C[@]}" exec -T worker celery -A config inspect ping --timeout 10
./scripts/stt-status
```

**Ожидается:** `migrate --plan` соответствует ожидаемым миграциям; вторая seed сообщает `создано ревизий=0` и `backfilled_sources=0`; schema readiness PASS, сервисы доступны. Сравнить counts и контрольные суммы снимков данных до/после; для новых данных seed учитывать ожидаемые добавления.

**Ошибки:** несовпадение или потеря данных — остановить собственные writers, сохранить логи с редактированием секретов и BLOCKED; не продолжать live-сценарии. Восстановление только в отдельную БД; восстановление рабочей БД и последствия потери новых записей отдельно согласовать. Один диагностический повтор после устранения определённой причины.

**Регрессии:** `backend/tests/test_migrations.py`, `test_catalog_import.py`, `test_implementation_review_regressions.py`; выполняются в изолированном тестовом окружении P8.3.

**Артефакты:** миграционный план, counts, seed summaries, readiness и версии образов. Частные файлы с SQL diff и данными остаются внутри snapshot.

**Приёмка:** все миграции применены, сведения о сохранности зафиксированы, каталог идемпотентен, каждый сервис проверен. Для dispatcher/sweeper/recovery снять повторный статус после 65 с и ограниченные обезличенные логи, подтвердить обработку controlled jobs по P8.4. Проверить TLS readiness с curl --cacert и HTTP только health. Не считать вывод up доказательством GigaChat.

## P8.3 — отложенные автоматические проверки

### P8.3-01 — backend и контракт

> **Errata (одобрено владельцем, 2026-12-07).** В блоке генерации временного Compose
> shape guard ниже использовал подстрочный `marker = f"  {service}:\n"` и
> `if compose.count(marker) != 1`. В текущем `infra/compose.test.yaml` это выражение
> даёт ложное совпадение с `depends_on` (отступ 6 пробелов содержит подстроку с 2
> пробелами), поэтому генератор завершался `FAIL: test Compose shape changed` и
> ресурсные лимиты не применялись. Одобренное исправление: сопоставление только
> определения сервиса в начале строки —
> `re.findall(rf"^  {service}:$", compose, flags=re.MULTILINE)` требует ровно одно
> совпадение, а вставка выполняется через
> `re.sub(rf"^  {service}:$", lambda m: m.group(0) + f"\n    cpus: {cpu}\n    mem_limit: {memory}", compose, count=1, flags=re.MULTILINE)`.
> Область действия — только приватный sandbox-генератор в `.local/p8`; тело проверок,
> `scripts/test` и проект не затронуты. Статус плана остаётся
> `APPROVED_FOR_IMPLEMENTATION`.

**Назначение:** один полный прогон актуального backend на PostgreSQL без изменения рабочей БД и без остановки работающего тестового проекта.

**Зависимости:** P8.1-01 и P8.2-01 (ресурсный gate). Независим от миграции рабочей БД.

**Исходное состояние:** `scripts/test` использует `aiinterview-test`, фиксированные `aiinterview_test_internal`, `aiinterview_test_postgres_data`, `aiinterview_test_redis_data`, и при выходе делает `down --remove-orphans`, даже при ошибке. Поэтому запускать только если проект тестов не запущен и нет посторонних контейнеров в его сети. `-p` само по себе изоляцию не гарантирует. Django runner создаёт test DB; production volumes не используются.

**Читать:** `scripts/test`, `infra/compose.test.yaml`, `backend/tests/{test_implementation_review_regressions,test_catalog_import,test_concurrency,test_lock_order,test_isolation,test_migrations,test_contract_schema,test_p4_p5_fix_3}.py`.

**Изменить:** NO_CODE_CHANGES. Исполнение использует временную копию штатного `scripts/test` с неизменным телом проверок. Ограничения ресурсов задаются во временном Compose. Текущий suite применяет миграции к proxy DB внутри своего проекта и использует отдельную Django test DB. Правки production DB, перезапуск занятых backend/proxy и совместный Redis исключены.

**Две ветки:** из Bash в корне (`set -euo pipefail; umask 077`), в выделенном окне выполнения. Заполнить `BRANCH=A` только если `aiinterview-test` отсутствует целиком (включая его остановленные контейнеры, network и оба volume), и никто не запустит его параллельно. Если он работает или сохранились ресурсы, выбрать `BRANCH=B`. Ошибка связи с Docker — BLOCKED исполнения. В B полный набор запускается на новом стеке, существующий сохраняет IDs и uptime. В A тоже используются новые credentials, TLS и resource limits. Для сравнения зафиксировать закрытый inventory before/after:

```bash
./scripts/preflight --heavy
D=(docker --context orbstack)
test_inventory() {
  "${D[@]}" ps -aq --filter label=com.docker.compose.project=aiinterview-test |
    while IFS= read -r id; do
      "${D[@]}" inspect --format '{{.Id}} {{.State.Running}} {{.State.StartedAt}} {{.RestartCount}}' "$id"
    done | LC_ALL=C sort
  "${D[@]}" network ls --filter label=com.docker.compose.project=aiinterview-test --format '{{.ID}} {{.Name}}'
  "${D[@]}" volume ls --filter label=com.docker.compose.project=aiinterview-test --format '{{.Name}}'
  "${D[@]}" network ls --filter name='^aiinterview_test_internal$' --format '{{.ID}} {{.Name}}'
  "${D[@]}" volume ls --filter name='^aiinterview_test_(postgres|redis)_data$' --format '{{.Name}}'
}
test_inventory > experiments/p8/artifacts/test-before.txt
origin=$PWD
sandbox=$(mktemp -d "$origin/.local/p8/suite.XXXXXX")
case "${BRANCH:?use A or B}" in
  A) test ! -s experiments/p8/artifacts/test-before.txt
     project=aiinterview-test
     resource_prefix=aiinterview_test_ ;;
  B) suffix=$(openssl rand -hex 6)
     project="aiinterview-test-p8-$suffix"
     resource_prefix="aiinterview_test_p8_${suffix}_" ;;
  *) exit 1 ;;
esac
mkdir "$sandbox/infra" "$sandbox/scripts"
for name in backend content docs .venv; do ln -s "$origin/$name" "$sandbox/$name"; done
ln -s "$origin/infra/proxy" "$sandbox/infra/proxy"
cp "$origin/scripts/validate_openapi.py" "$sandbox/scripts/"
ln -s "$origin/scripts/lib" "$sandbox/scripts/lib"
cp "$origin/.env.test.example" "$sandbox/.env.test.example"
.venv/bin/python - "$project" "$resource_prefix" "$sandbox" <<'PYTEST'
from pathlib import Path
import re
import sys

project, prefix, sandbox = sys.argv[1:]
dest = Path(sandbox)
compose = Path("infra/compose.test.yaml").read_text()
compose = re.sub(r"^name: aiinterview-test$", f"name: {project}", compose,
                 flags=re.MULTILINE).replace("name: aiinterview_test_", f"name: {prefix}")
for service, cpu, memory in (
    ("postgres", ".75", "1024m"), ("redis", ".25", "192m"),
    ("backend", "1.25", "1024m"), ("proxy", ".25", "128m"),
):
    # errata 2026-12-07: подстрочный count ложно совпадает с depends_on;
    # сопоставляется только определение сервиса в начале строки.
    matches = re.findall(rf"^  {service}:$", compose, flags=re.MULTILINE)
    if len(matches) != 1:
        sys.exit(f"FAIL: test Compose shape changed ({service}: {len(matches)})")
    compose = re.sub(
        rf"^  {service}:$",
        lambda m: m.group(0) + f"\n    cpus: {cpu}\n    mem_limit: {memory}",
        compose, count=1, flags=re.MULTILINE,
    )
(dest / "infra/compose.test.yaml").write_text(compose)
script = Path("scripts/test").read_text()
marker = 'TEST_PROJECT="aiinterview-test"'
if script.count(marker) != 1:
    sys.exit("FAIL: test helper changed")
(dest / "scripts/test").write_text(script.replace(marker, f'TEST_PROJECT="{project}"'))
PYTEST
run_status=0
env -i PATH="$PATH" HOME="$HOME" TMPDIR="${TMPDIR:-/tmp}" \
  ROOT_DIR="$sandbox" LOCAL_DIR="$sandbox/.local" AIINTERVIEW_DOCKER_CONTEXT=orbstack \
  bash "$sandbox/scripts/test" >"$sandbox/suite.log" 2>&1 || run_status=$?
test_inventory > experiments/p8/artifacts/test-after.txt
if [ "$BRANCH" = B ]; then
  cmp -s experiments/p8/artifacts/test-before.txt experiments/p8/artifacts/test-after.txt
fi
remaining=$("${D[@]}" ps -aq --filter "label=com.docker.compose.project=$project")
test -z "$remaining"
remaining=$("${D[@]}" network ls --filter "label=com.docker.compose.project=$project" --format '{{.ID}}')
test -z "$remaining"
test "$run_status" = 0
grep -Fxq 'test: PASS' "$sandbox/suite.log"
```

В конце A допускаются новые штатные тестовые volumes, сеть и контейнеры отсутствуют после trap. В B инвентаризация исходного проекта совпадает. Сохранять созданные volumes с привязкой к каталогу запуска и credentials. Для повторного прогона использовать новую ветку B. Если контейнеры остались после прерывания, `docker --context orbstack compose --env-file "$sandbox/.env.test" -p "$project" -f "$sandbox/infra/compose.test.yaml" down --remove-orphans --timeout 10` после проверки project label, без `-v`. В отчёт допускать только проверенные выдержки из закрытого suite.log (команды, итоговые counts, имена тестов, причины skipped и validator result). Временные bind mount корней `backend/content/docs` и proxy указывают на текущий checkout; OUT/DB/TLS изолированы. Если Docker context недоступен, другие независимые задачи сохраняют свой статус.

**Ожидается:** нулевой exit, `test: PASS`, отчёт Django без неожиданных skipped; validator принимает текущий документ и отклоняет повреждённый. Покрываются исторические sources, no-key блокировки, database clock, 0009 preservation, deadline/lease/retry и конкурентные регрессии.

**Ошибки:** неготовый Docker — BLOCKED без запуска скрипта. При падении определить конкретный тест по имени и логу без секретов; единственный повтор затронутого теста после исправления, полный — после завершения всех исправлений. Не считать skip PASS.

**Регрессии:** в частности `tests.test_implementation_review_regressions`, `tests.test_catalog_import`, `tests.test_concurrency`, `tests.test_lock_order`, `tests.test_isolation`, `tests.test_migrations` через штатный test runner внутри безопасного тестового проекта; полный набор включает их.

**Артефакты:** закрытый `$sandbox/suite.log`, отредактированная сводка, первоначальная и конечная инвентаризация тестовых контейнеров, список skipped с причинами.

**Приёмка:** полный актуальный набор прошёл на PostgreSQL; ранее работающие проекты остались работать, фиксированные тестовые volumes не удалены.

### P8.3-02 — mobile unit и APK verifier

**Зависимости:** P8.1-01; достаточно установленного mobile/.venv. Запуск из корня без Docker, AVD и backend. Маркер выделяет только mobile unit/API и P6 verifier:

```bash
set -o pipefail
export PYTHONPATH="$PWD/mobile"
P=("$PWD/mobile/.venv/bin/python" -m pytest -o addopts=)
"${P[@]}" mobile/tests --collect-only -q -m 'not (ui or live_ui or live_ui_success)'
"${P[@]}" mobile/tests -m 'not (ui or live_ui or live_ui_success)' -q -rs \
  | tee experiments/p8/artifacts/mobile-unit.log
```

PASS: exit 0, ненулевой набор, `test_apk_validation.py` выполнен, причины всех skips в выбранном наборе записаны. Исключённые UI-тесты прослеживаются по независимым P8.3-03 и P8.5-02.

### P8.3-03 — Android Flet test host с фейками

**Зависимости:** готовый host AVD по P8.5-00, mobile/.venv и отдельный Flutter client с драйвером `runFletHostTest` из Flet 1.1.4. Для ранее подготовленного QA-окружения путь клиента записан в `.local/p8/flet-client-path`. Команды выполнять из корня проекта в отдельном subshell после heavy preflight. Не использовать плагин `flet_host_settle`.

A07 использует отдельный QA device harness, созданный `provision_test_host` с `runFletDeviceTest` и проверяемый в P8.5-02. Host mode получает `FLET_TEST_APP_URL`, device mode получает `FLET_TEST_SERVER_URL`.

Для A06 на Android использовать [драйвер host-теста](stage4_diagnostics/a06_android_app_test.dart) как `integration_test/app_test.dart` приватного клиента. Он регистрирует `TestTextInput` только на время теста. Это исключает изменение видимой области системной IME при синтетическом вводе `WidgetTester.enterText`. Самостоятельный Dart-зонд запускать отдельно и убирать из `integration_test` перед pytest. Flet запускает весь этот каталог.

```bash
ROOT_DIR=$PWD
P0_DIR="$ROOT_DIR/experiments/p0"
MOBILE_DIR="$ROOT_DIR/mobile"
export HOME="${P0_HOME:-$P0_DIR/home}"
export ANDROID_HOME="${ANDROID_HOME:-$P0_DIR/android-sdk}"
export ANDROID_SDK_ROOT="$ANDROID_HOME"
export JAVA_HOME="${JAVA_HOME:-$(find "$P0_DIR/jdk" -maxdepth 3 -type d -name Home | head -1)}"
export GRADLE_USER_HOME="${GRADLE_USER_HOME:-$P0_DIR/gradle}"
export FLET_CACHE_DIR="${FLET_CACHE_DIR:-$P0_DIR/flet-build-cache}"
export PUB_CACHE="${PUB_CACHE:-$P0_DIR/pub-cache}"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$P0_DIR/uv-cache}"
export FLET_TEST_DISABLE_FVM=1
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$HOME/flutter/3.47.9/bin:$PATH"
test -n "$serial"
export FLET_TEST_DEVICE_MODE=0 FLET_TEST_PLATFORM=android FLET_TEST_DEVICE="$serial"
IFS= read -r a06_host < "$ROOT_DIR/.local/p8/flet-client-path"
rg -q 'runFletHostTest' "$a06_host/integration_test/app_test.dart"
export FLET_TEST_FLUTTER_APP_DIR="$a06_host"
export FLET_TEST_USE_HTTP=0
set -o pipefail
(
  cd "$MOBILE_DIR"
  .venv/bin/python -m pytest -o addopts= tests/test_ui.py -m ui -q -rs
) | tee "$ROOT_DIR/experiments/p8/artifacts/mobile-host.log"
```

PASS: exit 0, ненулевой набор, все предусмотренные fake/host кейсы прошли. Если host, AVD или Flet toolchain отсутствуют, BLOCKED этой задачи. Сохранить serial, версии и итог pytest. APK и device harness независимы. Тяжёлые фазы запускать последовательно. Диагностика текущих сбоев описана в [отчёте этапа 4](stage4_diagnostics/P8_STAGE_4_FOLLOWUP.md).

## P8.4 — интеграция backend, STT и GigaChat

### P8.4-01 — контракт сценариев и реальные сервисы

**Назначение:** подтвердить end-to-end взаимодействие через HTTPS и реальные фоновые задачи с минимальным числом разрешённых GigaChat вызовов.

**Зависимости:** P8.2-03, P8.3-01 для live. Подготовить два QA-файла до P8.4-02 независимо от live и провайдера. Ресурсоёмкие задачи последовательно. Только синтетические учётные записи и подготовленное аудио без персональных данных.

**Исходное состояние:** API расположен под `/api/v1`; маршруты `backend/apps/api/urls.py`; модели состояний `backend/apps/interviews/models.py`. `native_stt` использует локальную модель, не скачивает её; доступность и конфигурация GigaChat не проверены. Мобильное приложение отдельно проверяется через UI.

**Читать:** `docs/openapi.json`, `backend/apps/{accounts,interviews,catalog}/views.py`, `backend/apps/interviews/{services,worker,outbox}.py`, `backend/apps/evaluation/llm/`, `native_stt/README.md`, `scripts/stt-{start,status}`.

**Изменить:** добавить QA-драйвер и изолированные fixtures по P8.4. Для аудио брать существующий синтетический fixture только после проверки формата; не выдумывать транскрипцию.

**Алгоритм:** зарегистрировать двух отдельных пользователей, логин и ротацию токена/отзыв. Выдать согласие, получить каталог и реальные UUID, создать тренировку на один вопрос и собеседование; текстовый и голосовой путь покрыть минимальным числом submit. Для каждой операции записать timestamp, HTTP code, ID и состояния без текста, токенов, файлов, паролей. Использовать уникальный `Idempotency-Key` на действие, один раз повторить тот же запрос и убедиться в одном объекте и одной задаче. Проверить недоступность чужого ресурса для второго пользователя. Poll ответа до терминального состояния, ограничить ожидание реальными deadline конфигурации; не делать новые запросы к провайдеру ради получения другой семантики уточнения. Рекомендации и источники проверять по сохранённой revision, а не переименовывать источники. Завершить сессии, историю и статистику. Ошибки 429 соблюдать по Retry-After; live GigaChat только если подтверждён бесплатный доступ.

**Контракт запросов:** `Authorization: Bearer <access>`, `Content-Type: application/json`, для операций с идемпотентностью заголовок `Idempotency-Key` согласно OpenAPI. Секреты вводятся через приватный процесс/файл 0600, не в аргументах shell и не в сохранённых логах.

| Метод и путь | Payload | Успех | Инвариант |
|---|---|---|---|
| POST `/auth/register` | `{"email":"<unique>","password":"<private>","name":"P8"}` | 201 | user создан; ответ не является login |
| POST `/auth/login` | `{"email":"<unique>","password":"<private>"}` | 200 | access/refresh; сохранить только приватно |
| POST `/auth/refresh` | `{"refresh":"<refresh>"}` | 200 | rotation; старый refresh больше не работает |
| POST `/auth/logout` | `{"refresh":"<new refresh>"}` | 204 | сессия отозвана |
| POST `/consents` | `{"version":"<CONSENT_VERSION>"}` | 201 | согласие конкретного пользователя |
| GET `/catalog?level=junior` | — | 200 | специализация, темы и UUID из ответа |
| POST `/interviews` | `{"mode":"training","specialization_id":"<uuid>","level":"junior","topic_ids":["<uuid>"],"question_count":1}` | 201 | active, один item awaiting_main |
| POST `/items/{id}/answers` | `{"kind":"main","text":"Тестовый ответ"}` | 201 | answer transcript_ready, без STT job |
| POST `/items/{id}/answers` | multipart `kind=main`, `file=<WAV/M4A>` | 202 | answer transcribing, transcription job pending/processing |
| GET `/answers/{id}` | — | 200 | audio → transcript_ready после STT |
| PATCH `/answers/{id}` | `{"text":"Исправленный текст"}` | 200 | сохранён изменённый текст |
| POST `/answers/{id}/submit` | `{}` | 202 | answer submitted; item decision_pending или evaluation_pending, outbox/job |
| POST `/answers/{id}/retry` | `{}` | 202 при допустимом failed | восстановление соответствующей стадии, без дубликата |
| POST `/items/{id}/skip` | `{}` | 200 | awaiting_main → skipped; отказ от clarification → evaluation_pending |
| POST `/interviews/{id}/finish` | `{}` | 200 | completed/partial/cancelled по текущим оценённым item |
| GET `/interviews`, `/interviews/active`, `/interviews/{id}`, `/statistics`, `/me` | — | 200 | только данные владельца, корректные агрегаты |
| DELETE `/me/audio` | — | 202 | cleanup durable; audio исчезает, текст и оценки остаются |

**Файл исполнителя:** `experiments/p8/p8_integration.py`. Создать дословно из блока ниже. Скрипт запускается из корня установленным `.venv/bin/python` с jsonschema (тот же env, что OpenAPI validator). Поддерживает только HTTPS с переданным CA; клиент обращается напрямую, без системных прокси и redirect. Профиль `live` выполняет ровно один submit для реального оценивания и одну реальную STT-транскрипцию; профиль `controlled` выполняет оба голосовой и текстовый циклы, в том числе ответ на уточнение, на стенде ниже. Максимальный клиентский срок 180 с для LLM и 660 с для STT; превышение завершает прогон без повторного submit. До live получить разрешение на использование аккаунта и проверить доступный лимит без генерации. Резерв P8 — одна evaluation job, ≤3 generation, ≤2 OAuth на job и ≤2 OAuth для expiry, всего ≤4 OAuth. Проверить целые эффективные budgets worker и cap до submit. Файл reservation создаётся до первого submit и сохраняется при любом исходе, включая timeout. Same-key replay использует тот же logical job. Удалять reservation, повторно submit/retry или подавать live UI-текст на оценку в P8 запрещено. Submit в training создаёт одну evaluation job; ветка clarification проверяется в controlled interview. При недоступной квоте сценарий BLOCKED до первого submit.

```python
import argparse
import http.client
import json
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import re
import secrets
import signal
import ssl
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from jsonschema import Draft202012Validator, FormatChecker, RefResolver


class Failure(Exception):
    pass


def check(condition, label):
    if not condition:
        raise Failure(label)


class Driver:
    def __init__(self, options):
        self.options = options
        self.origin = urlsplit(options.origin)
        check(
            self.origin.scheme == "https"
            and self.origin.hostname in {"localhost", "127.0.0.1"}
            and self.origin.path in {"", "/"}
            and not any((self.origin.username, self.origin.password,
                         self.origin.query, self.origin.fragment)),
            "origin",
        )
        self.context = ssl.create_default_context(cafile=options.ca)
        self.spec = json.loads(Path("docs/openapi.json").read_text())
        self.resolver = RefResolver.from_schema(self.spec)
        self.end = time.monotonic() + 1500

    def request(self, method, route, expected, token=None, *, oid=None,
                data=None, key=None, audio=None, deadline=None):
        path = route if route.startswith("/health/") else "/api/v1" + (
            route.format(id=oid) if oid else route
        )
        if route == "/catalog":
            path += "?level=junior"
        headers = {"Accept": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token["access"]
        if key:
            headers["Idempotency-Key"] = key
        body = None
        if data is not None:
            body = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
        if audio is not None:
            boundary = "p8-" + uuid4().hex
            body = (
                f'--{boundary}\r\nContent-Disposition: form-data; name="kind"\r\n\r\nmain\r\n'
                f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="p8.wav"\r\n'
                'Content-Type: audio/wav\r\n\r\n'
            ).encode() + audio + f"\r\n--{boundary}--\r\n".encode()
            headers["Content-Type"] = "multipart/form-data; boundary=" + boundary
        deadline = min(self.end, deadline or self.end)
        for attempt in range(3):
            remaining = deadline - time.monotonic()
            check(remaining > 0, "HTTP deadline")
            conn = http.client.HTTPSConnection(
                self.origin.hostname, self.origin.port or 443,
                context=self.context, timeout=min(15, remaining),
            )
            try:
                conn.request(method, path, body=body, headers=headers)
                response = conn.getresponse()
                code = response.status
                after = response.getheader("Retry-After")
                raw = response.read(2 * 1024 * 1024 + 1)
            finally:
                conn.close()
            label = f"{method} {route}"
            print(f"{label} HTTP {code}", flush=True)
            check(len(raw) <= 2 * 1024 * 1024, "HTTP body limit")
            if code == 429 and expected != 429:
                check(bool(after) and len(after) <= 64, "Retry-After")
                if re.fullmatch(r"[0-9]{1,6}", after):
                    delay = int(after)
                else:
                    date = parsedate_to_datetime(after)
                    check(date.tzinfo is not None, "Retry-After timezone")
                    delay = max(0, (date - datetime.now(timezone.utc)).total_seconds())
                check(attempt < 2 and time.monotonic() + delay < deadline
                      and delay <= 30, "bounded Retry-After")
                time.sleep(delay)
                continue
            check(code == expected, label)
            result = json.loads(raw) if raw else None
            if route.startswith("/health/"):
                return result
            definition = self.spec["paths"][route][method.lower()]["responses"][str(code)]
            if "$ref" in definition:
                _, definition = self.resolver.resolve(definition["$ref"])
            schema = definition.get("content", {}).get("application/json", {}).get("schema")
            if schema:
                validator = Draft202012Validator(
                    schema, resolver=self.resolver, format_checker=FormatChecker()
                )
                check(validator.is_valid(result), label + " response schema")
            return result
        raise Failure("HTTP retry limit")

    def poll(self, route, oid, token, inspect, seconds):
        deadline = min(self.end, time.monotonic() + seconds)
        while time.monotonic() < deadline:
            value = self.request("GET", route, 200, token, oid=oid, deadline=deadline)
            if inspect(value):
                return value
            time.sleep(min(2, max(0, deadline - time.monotonic())))
        raise Failure("poll deadline " + route)

    def account(self):
        login = {"email": f"p8-{uuid4().hex}@example.com",
                 "password": "Aa9!" + secrets.token_urlsafe(24)}
        self.request("POST", "/auth/register", 201, data={**login, "name": "P8 QA"})
        return self.request("POST", "/auth/login", 200, data=login)

    def catalog_selection(self, token):
        catalog = self.request("GET", "/catalog", 200, token)
        result = next(((s["id"], t["id"]) for s in catalog["specializations"]
                       for t in s["topics"] if s["slug"] == "backend"
                       and t["technology"]["slug"] == "postgresql"
                       and t["slug"] == "indexes-and-transactions"
                       and t["available_count"] >= 3), None)
        check(result is not None, "catalog index fixture")
        return result

    def evidence(self, cases):
        with Path(self.options.evidence).open("x", encoding="utf-8") as handle:
            json.dump(cases, handle)

    def fault(self, token, spec, topic, audio):
        iid, item = self.start(token, "training", 1, spec, topic)
        stt = self.options.profile == "stt-outage"
        aid = self.answer(token, item, "main", audio=audio) if stt else self.answer(
            token, item, "main", "Я использую индекс по колонке.")
        if not stt:
            self.submit(token, aid)

        def failed(value):
            allowed = {"transcribing", "failed"} if stt else {"submitted", "failed"}
            check(value["state"] in allowed, "fault answer state")
            return value["state"] == "failed"

        result = self.poll("/answers/{id}", aid, token, failed, 120)
        check(result["error"]["error"]["code"] == "SERVICE_UNAVAILABLE", "fault public code")  # errata 2026-12-07
        current = self.detail(token, iid)["items"][0]
        check(current["state"] == "failed" and current["evaluation"] is None,
              "failed without evaluation")
        self.finish(token, iid, "cancelled")
        if stt:
            self.request("DELETE", "/me/audio", 202, token, key=str(uuid4()))
        self.evidence({"fault": self.options.profile, "answer": aid})
        print(f"PASS HTTP {self.options.profile}; DB gate separate", flush=True)

    def detail(self, token, iid):
        return self.request("GET", "/interviews/{id}", 200, token, oid=iid)

    def start(self, token, mode, count, spec, topic):
        data = {"mode": mode, "level": "junior", "specialization_id": spec,
                "topic_ids": [topic], "question_count": count}
        key = str(uuid4())
        first = self.request("POST", "/interviews", 201, token, data=data, key=key)
        replay = self.request("POST", "/interviews", 201, token, data=data, key=key)
        self.request("POST", "/interviews", 409, token,
                     data={**data, "question_count": count + 1}, key=key)
        check(first == replay and first["state"] == "active"
              and first["mode"] == mode and first["specialization_id"] == spec
              and first["level"] == "junior" and first["topic_ids"] == [topic]
              and first["question_count"] == count and len(first["items"]) == count
              and first["items"][0]["state"] == "awaiting_main", "interview create")
        check(self.request("GET", "/interviews/active", 200, token)["id"] == first["id"],
              "active interview")
        return first["id"], first["items"][0]["id"]

    def answer(self, token, item, kind, text=None, audio=None):
        data = {"kind": kind, "text": text} if audio is None else None
        status = 201 if audio is None else 202
        key = str(uuid4())
        call = lambda: self.request("POST", "/items/{id}/answers", status, token,
                                    oid=item, data=data, key=key, audio=audio)
        initial = call()
        check(call() == initial, "answer replay")
        check(initial["state"] == ("transcript_ready" if audio is None else "transcribing"),
              "answer initial state")
        return initial["id"]

    def submit(self, token, aid):
        if self.options.profile == "live":
            with Path(self.options.live_reservation).open("x", encoding="utf-8") as guard:
                guard.write(aid + "\n")
        key = str(uuid4())
        call = lambda: self.request("POST", "/answers/{id}/submit", 202, token,
                                    oid=aid, data={}, key=key)
        first = call()
        check(call() == first and first["answer"]["state"] == "submitted"
              and first["item_state"] in {"decision_pending", "evaluation_pending"},
              "submit replay")

    def evaluation(self, token, iid, allow_clarification):
        def inspect(value):
            state = value["items"][0]["state"]
            allowed = {"decision_pending", "evaluation_pending", "evaluated"}
            if allow_clarification:
                allowed.add("awaiting_clarification")
            check(state in allowed, "LLM state")
            return state == "evaluated" or (
                allow_clarification and state == "awaiting_clarification")

        return self.poll("/interviews/{id}", iid, token, inspect, 180)

    def finish(self, token, iid, state):
        result = self.request("POST", "/interviews/{id}/finish", 200, token,
                              oid=iid, data={}, key=str(uuid4()))
        check(result["state"] == state, "finish state")
        return result

    def run(self):
        o = self.options
        audio_file = Path(o.wav)
        check(audio_file.is_file() and 44 < audio_file.stat().st_size <= 20 * 1024 * 1024,
              "fixture size")
        audio = audio_file.read_bytes()
        check(audio[:4] == b"RIFF" and audio[8:12] == b"WAVE", "fixture format")
        self.request("GET", "/health/ready", 200)
        self.request("GET", "/me", 401)
        a = self.account()
        if o.profile.endswith("-outage"):
            self.request("POST", "/consents", 201, a, data={"version": o.consent},
                         key=str(uuid4()))
            self.fault(a, *self.catalog_selection(a), audio)
            self.request("POST", "/auth/logout", 204, a, data={"refresh": a["refresh"]})
            return
        b = self.account()
        previous = a["refresh"]
        a = self.request("POST", "/auth/refresh", 200, data={"refresh": previous})
        self.request("POST", "/auth/refresh", 401, data={"refresh": previous})
        spec, topic = self.catalog_selection(a)
        iid, item = self.start(a, "training", 1, spec, topic)
        aid = self.answer(a, item, "main", "Я использую индекс по колонке.")
        refused = self.request(
            "POST", "/answers/{id}/submit", 403, a, oid=aid, data={}, key=str(uuid4()))
        check(refused["error"]["code"] == "CONSENT_REQUIRED", "consent gate")
        check(self.request("GET", "/answers/{id}", 200, a, oid=aid)["state"]
              == "transcript_ready", "consent refusal kept draft")
        for token in (a, b):
            self.request("POST", "/consents", 201, token, data={"version": o.consent},
                         key=str(uuid4()))
            check(self.request("GET", "/me", 200, token)["consent_version"] == o.consent,
                  "consent")
        self.request("GET", "/interviews/{id}", 404, b, oid=iid)
        self.request("GET", "/answers/{id}", 404, b, oid=aid)
        self.submit(a, aid)
        current = self.evaluation(a, iid, False)
        check(current["items"][0]["evaluation"] is not None, "visible training score")
        training = self.finish(a, iid, "completed")
        a = self.request("POST", "/auth/refresh", 200, data={"refresh": a["refresh"]})
        b = self.request("POST", "/auth/refresh", 200, data={"refresh": b["refresh"]})

        vid, vitem = self.start(a, "interview", 2, spec, topic)
        voice = self.answer(a, vitem, "main", audio=audio)
        def transcript_ready(value):
            check(value["state"] in {"transcribing", "transcript_ready"}, "STT state")
            return value["state"] == "transcript_ready"
        transcript = self.poll("/answers/{id}", voice, a, transcript_ready, 660)
        check(bool(transcript["transcript"].strip()), "nonempty STT transcript")
        edited = "Уточнённая транскрипция синтетического ответа."
        patched = self.request("PATCH", "/answers/{id}", 200, a, oid=voice,
                               data={"text": edited}, key=str(uuid4()))
        check(patched["transcript"] == edited, "edited transcript")
        a = self.request("POST", "/auth/refresh", 200, data={"refresh": a["refresh"]})
        b = self.request("POST", "/auth/refresh", 200, data={"refresh": b["refresh"]})
        clarification = None
        if o.profile == "controlled":
            self.submit(a, voice)
            state = self.evaluation(a, vid, True)
            first = state["items"][0]
            check(first["state"] == "awaiting_clarification"
                  and first["clarification"] == "Какой тип индекса используется?"
                  and state["clarifications_used"] == 1, "controlled clarification")
            clarification = self.answer(a, vitem, "clarification", "Индекс B-tree.")
            self.submit(a, clarification)
            state = self.evaluation(a, vid, False)
            check(state["state"] == "active" and state["items"][0]["evaluation"] is None,
                  "hidden interview evaluation")
            closed = self.finish(a, vid, "partial")
            check(closed["items"][0]["evaluation"]["score"] == 100, "controlled score")

        self.request("DELETE", "/me/audio", 202, a, key=str(uuid4()))
        after = self.request("GET", "/answers/{id}", 200, a, oid=voice)
        check(after["transcript"] == edited, "preserved transcript")
        if o.profile == "live":
            closed = self.finish(a, vid, "cancelled")
        check(self.detail(a, iid)["items"][0]["evaluation"] == training["items"][0]["evaluation"],
              "preserved evaluation")
        check(self.detail(a, vid)["items"][0]["evaluation"] == closed["items"][0]["evaluation"],
              "preserved interview evaluation")
        history = self.request("GET", "/interviews", 200, a)["items"]
        check({row["id"] for row in history} == {iid, vid}, "owner history")
        check(self.request("GET", "/interviews", 200, b)["items"] == [], "isolated history")
        expected = {iid} if o.profile == "live" else {iid, vid}
        stats = self.request("GET", "/statistics", 200, a)
        check(stats["completed_interviews"] == len(expected)
              and {row["interview_id"] for row in stats["series"]} == expected,
              "owner statistics")
        check(self.request("GET", "/statistics", 200, b)["completed_interviews"] == 0,
              "isolated statistics")
        for token in (a, b):
            self.request("POST", "/auth/logout", 204, token, data={"refresh": token["refresh"]})
            self.request("GET", "/me", 401, token)
            self.request("POST", "/auth/refresh", 401, data={"refresh": token["refresh"]})
        cases = {"training": iid, "text": aid, "interview": vid, "voice": voice,
                 "clarification": clarification}
        # Only synthetic object IDs enter the closed evidence file.
        self.evidence(cases)
        print(f"PASS HTTP {o.profile}; DB/media gate separate", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--origin", required=True)
    parser.add_argument("--ca", required=True)
    parser.add_argument("--consent", required=True)
    parser.add_argument("--wav", required=True)
    parser.add_argument("--evidence", required=True)
    parser.add_argument("--live-reservation")
    parser.add_argument("--profile", choices=["live", "controlled", "stt-outage", "llm-outage"], required=True)
    def expire(*_):
        raise Failure("overall deadline")
    signal.signal(signal.SIGALRM, expire)
    signal.setitimer(signal.ITIMER_REAL, 1500)
    try:
        options = parser.parse_args()
        if options.profile == "live":
            check(bool(options.live_reservation), "live reservation required")
            check(not Path(options.live_reservation).exists(), "live budget already reserved")
        Driver(options).run()
    except Failure as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"FAIL {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

> **Errata fault-драйвера (одобрено владельцем, 2026-12-07).** В `Driver.fault` драйвер
> читал `result["error"]["code"]`. Фактический контракт: `Answer.error` — `$ref Error`,
> ответ `{"error": {"error": {"code": ...}}}`; это подтверждено isolated DB и serializer
> `backend/apps/interviews/serializers.py:51` (`"error": answer.error`). Новый путь —
> `result["error"]["error"]["code"]`. Область — только QA-драйвер
> `experiments/p8/p8_integration.py`, fault-проверки; API, serializer и OpenAPI не меняются.
> `refused["error"]["code"]` для 403-конверта API остаётся корректным. Статус плана —
> `APPROVED_FOR_IMPLEMENTATION`.

**Команды:** из корня, `umask 077; set -o pipefail`. Evidence с UUID только в закрытом каталоге. При повторном запуске выбрать новый путь, сохранив предыдущий отчёт; не переиспользовать синтетический аккаунт. Сначала `./scripts/stt-status`, проверить TLS readiness и эталонный синтетический WAV `experiments/p0/stt/tts-wav/tts01.wav` посредством ffprobe и сопоставления с P0 fixture. Использовать фактический TLS-порт из P8.2-01. WAV ffprobe должен показать ненулевую длительность не более 180 с и одну звуковую дорожку. Проверить настройки без вывода environment или credentials. Команды перед драйвером:

```bash
./scripts/stt-status
"${C[@]}" exec -T worker python -c 'from django.conf import settings as s; raise SystemExit(0 if s.STT_TOKEN and s.GIGACHAT_CREDENTIALS and 1 <= s.LLM_MAX_GENERATION_ATTEMPTS <= 3 and 1 <= s.LLM_MAX_OAUTH_ATTEMPTS <= 2 and s.GIGACHAT_MODEL == "GigaChat-3-Ultra" and s.LLM_PROVIDER_FACTORY == "apps.evaluation.llm.factory.build_provider" else 1)'
ffprobe -v error -show_entries format=duration:stream=codec_name,codec_type \
  -of json experiments/p0/stt/tts-wav/tts01.wav
CONSENT=$("${C[@]}" exec -T backend python -c 'from django.conf import settings; print(settings.CONSENT_VERSION)')
```

```bash
.venv/bin/python experiments/p8/p8_integration.py --profile live \
  --origin "https://localhost:${PORT:?set confirmed TLS port}" --ca .local/tls/ca.crt --consent "$CONSENT" \
  --wav experiments/p0/stt/tts-wav/tts01.wav --evidence .local/p8/live-ids.json \
  --live-reservation .local/p8/live-generation.reserved \
  | tee experiments/p8/artifacts/integration-live.log
```

**Файл исполнителя:** `experiments/p8/verify_integration_db.py`. Выполнять внутри backend соответствующего проекта. Никаких исключений с repr записей. Секунды ожидания cleanup ограничены. Сохраняет только итоговые счётчики.

```python
import json
import sys
import time
from pathlib import Path
from uuid import UUID

import django
from django.conf import settings

django.setup()

from apps.evaluation.models import Evaluation
from apps.interviews.audio.storage import audio_exists
from apps.interviews.models import Answer, AudioCleanup, Interview, Job, JobOutbox


def require(condition):
    if not condition:
        raise ValueError("DB/media invariant")


def verify(ids):
    text = Answer.objects.select_related("item").get(pk=ids["text"])
    voice = Answer.objects.select_related("item").get(pk=ids["voice"])
    require(str(text.item.interview_id) == ids["training"])
    require(str(voice.item.interview_id) == ids["interview"])
    require(Interview.objects.get(pk=ids["training"]).state == "completed")
    control = ids["clarification"] is not None
    require(Interview.objects.get(pk=ids["interview"]).state ==
            ("partial" if control else "cancelled"))
    expected = [(text, ["evaluation"]),
                (voice, ["decision", "transcription"] if control else ["transcription"])]
    if control:
        clarification = Answer.objects.get(pk=ids["clarification"])
        require(clarification.item_id == voice.item_id and clarification.kind == "clarification")
        expected.append((clarification, ["evaluation"]))
    total = 0
    for answer, stages in expected:
        require(Answer.objects.filter(item=answer.item, kind=answer.kind).count() == 1)
        jobs = Job.objects.filter(answer=answer)
        require(sorted(jobs.values_list("stage", flat=True)) == stages)
        require(not jobs.exclude(state="completed").exists())
        require(not JobOutbox.objects.filter(job__in=jobs, published_at__isnull=True).exists())
        total += len(stages)
    evaluation = Evaluation.objects.get(item=text.item, status="completed")
    if control:
        require(evaluation.model == "P8-Controlled" and evaluation.score == 100)
    else:
        require(settings.LLM_PROVIDER_FACTORY == "apps.evaluation.llm.factory.build_provider")
        require(settings.GIGACHAT_MODEL == "GigaChat-3-Ultra")
        require(evaluation.model == settings.GIGACHAT_MODEL
                or evaluation.model.startswith(settings.GIGACHAT_MODEL + ":"))
        require(1 <= Job.objects.get(answer=text, stage="evaluation").physical_attempts
                <= settings.LLM_MAX_GENERATION_ATTEMPTS)
    require(Evaluation.objects.filter(item=voice.item, status="completed").count() ==
            int(control))
    require(voice.transcript == "Уточнённая транскрипция синтетического ответа.")
    require(voice.audio_path)
    root = Path(settings.PRIVATE_MEDIA_ROOT)
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if (AudioCleanup.objects.filter(audio_name=voice.audio_path,
                                        completed_at__isnull=False).exists()
                and not audio_exists(root, voice.audio_path)):
            print(f"PASS DB/media {len(expected)} answers, {total} jobs, voice absent")
            return
        time.sleep(5)
    raise ValueError("cleanup deadline")


try:
    ids = json.loads(sys.argv[1])
    if set(ids) == {"fault", "answer"}:
        answer = Answer.objects.get(pk=UUID(ids["answer"]))
        modes = {
            "stt-outage": ("transcription", "STT_RETRY_EXHAUSTED",
                           settings.JOB_MAX_PHYSICAL_ATTEMPTS),
            "llm-outage": ("evaluation", "LLM_RETRY_EXHAUSTED",
                           settings.LLM_MAX_GENERATION_ATTEMPTS),
        }
        stage, code, limit = modes[ids["fault"]]
        jobs = Job.objects.filter(answer=answer)
        job = jobs.get()
        require(answer.error_job_id == job.pk and answer.state == "failed")
        require(job.stage == stage and job.state == "failed" and job.error_code == code)
        require(job.physical_attempts == limit and job.deadline is not None)
        require(not Evaluation.objects.filter(item=answer.item).exists())
        require(JobOutbox.objects.filter(job=job).count() == limit)
        require(not JobOutbox.objects.filter(job=job, published_at__isnull=True).exists())
        print(f"PASS DB {ids['fault']} {limit} attempts")
    else:
        require(set(ids) == {"training", "text", "interview", "voice", "clarification"})
        for value in ids.values():
            if value is not None:
                UUID(value)
        verify(ids)
except Exception as exc:
    sys.exit("FAIL DB/media " + type(exc).__name__)
```

Команда после live (из той же сессии, где объявлен `C`). Для controlled приведена парная команда в P8.4-02.

```bash
"${C[@]}" exec -T backend python - "$(cat .local/p8/live-ids.json)" \
  <experiments/p8/verify_integration_db.py | tee experiments/p8/artifacts/integration-db-live.log
```

Автоочистка ставит маркер уже после успешного STT. Для доказательства именно DELETE существующего файла использовать отдельно детерминированные AudioDeleteEndpointTests и CleanupTests из P8.4-02. Sweeper исходного проекта не отключать.

**Реальное обновление OAuth, без вызова генерации** (требование P5 из TEST_STRATEGY). Отдельно после smoke, в том же backend, с разрешённым OAuth-доступом. Запуск занимает до 40 минут, не держит AVD и не запускает модель. Файл исполнителя `experiments/p8/verify_live_oauth.py`:

```python
import signal
import sys
import time

import django

def timeout(*_args):
    raise TimeoutError

def main():
    django.setup()
    from apps.evaluation.llm.config import GigaChatConfig
    from apps.evaluation.llm.token import GigaChatTokenManager

    manager = GigaChatTokenManager(GigaChatConfig.from_settings())
    reservations = 0

    def reserve():
        nonlocal reservations
        reservations += 1
        if reservations > 2:
            raise RuntimeError("OAuth budget")

    first = manager.get_token(reserve)
    if reservations != 1 or manager.get_token(reserve) is not first:
        raise RuntimeError("OAuth cache")
    wait = first.expires_at_ms / 1000 - time.time() + 1
    if not 0 < wait <= 2280:
        raise RuntimeError("OAuth expiry window")
    time.sleep(wait)
    if time.time() * 1000 < first.expires_at_ms:
        raise RuntimeError("OAuth clock")
    second = manager.get_token(reserve)
    if (reservations != 2 or second.expires_at_ms <= first.expires_at_ms
            or second.access_token == first.access_token):
        raise RuntimeError("OAuth renewal")
    print("PASS live OAuth cache and renewal after real expiry", flush=True)

signal.signal(signal.SIGALRM, timeout)
signal.alarm(2400)
try:
    main()
except Exception as exc:
    sys.exit("FAIL live OAuth " + type(exc).__name__)
finally:
    signal.alarm(0)
```

Команда `(set -o noclobber; : >.local/p8/live-oauth.reserved) && "${C[@]}" exec -T backend python - <experiments/p8/verify_live_oauth.py`. При любом результате файл остаётся; повтор автоматически запрещён. Выход 0, две OAuth резервации, подтверждённое истечение по реальному времени и новый токен; ни одного запроса генерации. Причины недоступности провайдера/квоты зафиксировать как BLOCKED при проверке предпосылок. При отказе внутри smoke остановиться, supervisor не повторяет сетевые попытки поверх бюджета.

**Ожидается:** на каждом шаге соответствующий HTTP code, PostgreSQL и outbox/job согласованы; STT и GigaChat подтверждены реальным результатом, но не оценивается качество модели.

**Ошибки:** диагностировать код, job ID, state, очереди и redacted логи соответствующих сервисов; 401/403 проверить конфигурацию, 429 соблюдать Retry-After, 503 readiness, failed job код и deadline. Не выводить тело provider или credentials. До создания reservation допускается один повтор после устранения причины. После reservation сохранить evidence, проверить существующий job по ID и завершить диагностику без нового вызова. Недоступность Redis и ошибки внешних сервисов тестировать отдельно на изолированном тестовом проекте, не останавливая production Redis.

**Регрессии:** двойная доставка и same key создают ровно один результат; другой пользователь не видит сущность; expired/stale lease не может завершить job; retry не меняет исходный deadline; удаление аудио сохраняет текст; TLS неверного CA отклоняется.

**Артефакты:** `experiments/p8/artifacts/integration.md` с ID, states, HTTP codes и evidence; без содержимого ответов, токенов и данных.

**Приёмка:** все строки и отрицательные сценарии имеют evidence раздельно по профилям live, controlled HTTP и fault injection.

### P8.4-02 — controlled стенд и отказы

**Зависимости:** P8.2-01, P8.3-01 и готовые `p8_integration.py` и `verify_integration_db.py` из P8.4-01. Рабочий backend и live OAuth не нужны.

Создать `experiments/p8/controlled.py` из следующего блока. Его также подключить в worker под `/app/p8_controlled.py:ro`. Для controlled-проверок допускается только минимальный образ backend проекта. Все LLM-ответы синтетические; GigaChat credentials пусты.

```python
import json
import os
import re
from http.server import BaseHTTPRequestHandler, HTTPServer
from uuid import UUID


def factory():
    from apps.evaluation.llm.errors import LLMTransientError
    from tests.fake_llm import FakeProvider
    from tests.p5_support import decision_payload, evaluation_payload

    class Controlled(FakeProvider):
        def generate(self, messages, *, schema, **kwargs):
            if os.environ.get("P8_QA_LLM_MODE") == "unavailable":
                result = LLMTransientError("P8 controlled outage")
            elif "need_clarification" in json.dumps(schema):
                result = decision_payload(
                    need=True, criterion_id="completeness",
                    uncertainty="Не хватает деталей.",
                    question="Какой тип индекса используется?",
                )
            else:
                result = evaluation_payload((2, 2, 2, 2))
            self.responses.append(result)
            return super().generate(messages, schema=schema, **kwargs)

    return Controlled(model="P8-Controlled")


class STT(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        self.connection.settimeout(8)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if self.path != "/v1/transcriptions" or not 0 < length < 21 * 1024**2:
                self.send_error(400)
                return
            body = self.rfile.read(length)
            match = re.search(rb'name="job_id"\r\n\r\n([a-f0-9-]{36})\r\n', body)
            if not match:
                self.send_error(400)
                return
            job_id = str(UUID(match[1].decode()))
        except (ValueError, OSError):
            self.send_error(400)
            return
        if os.environ.get("P8_QA_STT_MODE") == "unavailable":
            self.send_response(503)
            self.send_header("Retry-After", "1")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if os.environ.get("P8_QA_MEASURE_SIGNAL") == "1":
            import subprocess
            import email.policy
            from email.parser import BytesParser

            prefix = f"Content-Type: {self.headers['Content-Type']}\r\nMIME-Version: 1.0\r\n\r\n"
            message = BytesParser(policy=email.policy.default).parsebytes(prefix.encode() + body)
            payloads = [part.get_payload(decode=True) for part in message.iter_parts()
                        if part.get_param("name", header="Content-Disposition") == "file"]
            if len(payloads) != 1:
                self.send_error(400)
                return
            result = subprocess.run(
                ["ffmpeg", "-nostdin", "-hide_banner", "-i", "pipe:0", "-af", "volumedetect", "-f", "null", "-"],
                input=payloads[0], capture_output=True, timeout=3, check=False,
            )
            mean = re.search(rb"mean_volume: (-?[0-9.]+) dB", result.stderr)
            peak = re.search(rb"max_volume: (-?[0-9.]+) dB", result.stderr)
            signal_ok = bool(result.returncode == 0 and mean and peak
                             and float(mean[1]) > -50 and float(peak[1]) > -30)
            print(f"p8-audio job={job_id} signal={int(signal_ok)}", flush=True)
        response = json.dumps(
            {"job_id": job_id, "text": "Я использую индекс."},
            ensure_ascii=False,
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 8765), STT).serve_forever()
```

Команды подготовки стенда (Bash, `set -euo pipefail`, без унаследованных переменных из рабочего .env). Перед стартом проверить отсутствие слушателей на 28765/28766 и выполнить heavy preflight. По завершении останавливать только этот проект. Backend, БД, Redis, worker и fixture подключены только к internal. Proxy имеет отдельную bridge сеть для publish на loopback и доступ к backend через internal. У worker отсутствуют реальные credentials; STT доступен только в internal. [Сети Compose](https://docs.docker.com/compose/how-tos/networking)

```bash
origin=$PWD
umask 077
qa=$(mktemp -d "$origin/.local/p8/controlled.XXXXXX")
for port in 28765 28766; do
  if lsof -nP -iTCP:"$port" -sTCP:LISTEN; then exit 1; fi
done
./scripts/preflight --heavy
project="aiinterview-p8-$(openssl rand -hex 6)"
mkdir -p "$qa/infra" "$qa/.local/redis" "$qa/.local/tls"
for name in backend content; do ln -s "$origin/$name" "$qa/$name"; done
mkdir "$qa/infra/proxy"
awk '
  /^[[:space:]]*access_log \/dev\/stdout;/ {
    printf "    log_format p8_safe %c$msec $request_method $uri $status $sent_http_retry_after%c;\n", 39, 39
    print "    access_log /dev/stdout p8_safe;"
    next
  }
  { print }
' "$origin/infra/proxy/nginx.conf" >"$qa/infra/proxy/nginx.conf"
# Зафиксировать серверный материал на весь QA-run, исключить смену объекта symlink.
install -m 644 "$origin/.local/tls/server.crt" "$qa/.local/tls/server.crt"
install -m 600 "$origin/.local/tls/server.key" "$qa/.local/tls/server.key"
install -m 644 "$origin/.local/tls/ca.crt" "$qa/.local/tls/ca.crt"
cp "$origin/experiments/p8/controlled.py" "$qa/controlled.py"
chmod 644 "$qa/controlled.py" # Синтетический файл для непривилегированного UID 10001.
redis_pass=$(openssl rand -hex 32)
{
  printf 'DJANGO_SECRET_KEY=%s\nPOSTGRES_PASSWORD=%s\nREDIS_PASSWORD=%s\n' \
    "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" "$redis_pass"
  cat <<'ENV'
POSTGRES_DB=aiinterview_p8
POSTGRES_USER=aiinterview
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,backend,10.0.2.2
AIINTERVIEW_API_PORT=28765
AIINTERVIEW_TLS_PORT=28766
AIINTERVIEW_TLS_BIND=127.0.0.1
CONSENT_VERSION=2026-12-04
LLM_PROVIDER_FACTORY=p8_controlled.factory
AIINTERVIEW_STT_URL=http://fixture:8765/v1/transcriptions
STT_TOKEN=p8-local-synthetic
STT_CONNECT_TIMEOUT_SECONDS=2
STT_READ_TIMEOUT_SECONDS=5
GIGACHAT_CREDENTIALS=
ENV
} >"$qa/.env"
printf 'bind 0.0.0.0\nprotected-mode yes\nrequirepass %s\n' "$redis_pass" >"$qa/.local/redis/redis.conf"
unset redis_pass
sed -e '1d' -e '/^    name: aiinterview_/d' \
    -e '/^    extra_hosts:/d' -e '/host.docker.internal:host-gateway/d' \
    -e '/^    driver: bridge/a\
    internal: true
' "$origin/infra/compose.yaml" >"$qa/infra/compose.yaml"
cat >"$qa/infra/controlled.yaml" <<'YAML'
services:
  proxy:
    networks: [internal, ingress]
  backend:
    image: ${P8_QA_IMAGE}
  worker:
    image: ${P8_QA_IMAGE}
    environment:
      P8_QA_LLM_MODE: ${P8_QA_LLM_MODE:-normal}
    volumes:
      - ../controlled.py:/app/p8_controlled.py:ro
  dispatcher:
    image: ${P8_QA_IMAGE}
  sweeper:
    image: ${P8_QA_IMAGE}
  recovery:
    image: ${P8_QA_IMAGE}
  fixture:
    image: ${P8_QA_IMAGE}
    environment:
      P8_QA_STT_MODE: ${P8_QA_STT_MODE:-normal}
      P8_QA_MEASURE_SIGNAL: ${P8_QA_MEASURE_SIGNAL:-0}
    entrypoint: ["python", "/app/p8_controlled.py"]
    command: []
    volumes:
      - ../controlled.py:/app/p8_controlled.py:ro
    healthcheck:
      test: [CMD, python, -c, "import socket; socket.create_connection(('127.0.0.1',8765),2).close()"]
      interval: 2s
      timeout: 3s
      retries: 15
    networks: [internal]
    cpus: 0.10
    mem_limit: 96m
networks:
  ingress:
    driver: bridge
YAML
printf 'P8_QA_IMAGE=%s-backend:local\n' "$project" >>"$qa/.env"
# Compose получает только явно выбранную env и безопасные параметры fault.
cat >"$qa/compose-p8" <<'SH'
#!/bin/bash
set -euo pipefail
qa=$(cd "$(dirname "$0")" && pwd)
IFS= read -r project <"$qa/project"
IFS= read -r host_home <"$qa/host-home"
exec env -i PATH="$PATH" HOME="$host_home" TMPDIR="${TMPDIR:-/tmp}" \
  P8_QA_LLM_MODE="${P8_QA_LLM_MODE:-normal}" P8_QA_STT_MODE="${P8_QA_STT_MODE:-normal}" \
  P8_QA_MEASURE_SIGNAL="${P8_QA_MEASURE_SIGNAL:-0}" \
  docker --context orbstack compose --env-file "$qa/.env" -p "$project" \
  -f "$qa/infra/compose.yaml" -f "$qa/infra/controlled.yaml" "$@"
SH
printf '%s\n' "$project" >"$qa/project"
printf '%s\n' "$HOME" >"$qa/host-home"
Q=(bash "$qa/compose-p8")
"${Q[@]}" config --quiet
"${Q[@]}" build backend
"${Q[@]}" up -d --wait --wait-timeout 90 postgres redis
"${Q[@]}" run --rm --no-deps backend python manage.py migrate --noinput
"${Q[@]}" run --rm --no-deps backend python manage.py seed_catalog
"${Q[@]}" up -d --no-build --wait --wait-timeout 120
curl --fail --silent --show-error --noproxy '*' --max-time 10 --cacert .local/tls/ca.crt \
  --output /dev/null https://localhost:28766/health/ready
.venv/bin/python experiments/p8/p8_integration.py --profile controlled \
  --origin https://localhost:28766 --ca .local/tls/ca.crt --consent 2026-12-04 \
  --wav experiments/p0/stt/tts-wav/tts01.wav --evidence "$qa/controlled-ids.json" \
  | tee experiments/p8/artifacts/integration-controlled.log
"${Q[@]}" exec -T backend python - "$(cat "$qa/controlled-ids.json")" \
  <experiments/p8/verify_integration_db.py
```

**Детерминированные отказы.** Не повторять Django runner. Из A01 снять evidence по `tests.test_p4_worker` (WorkerUnitTests, OutboxTests, AudioDeleteEndpointTests, CleanupTests, AccountDeletionAudioTests), `tests.test_account_deletion`, `tests.test_p5_pipeline`, `tests.test_p5_api`, `LoginRateLimitTests.test_redis_unavailable_closes_login_with_503` и `RecoveryIndependenceTests.test_deadline_fails_when_broker_is_unavailable`. На контролируемом стенде выполнить из той же Bash-сессии:

```bash
# Fault-injection Django-тесты уже выполнены в A01; зафиксировать их имена и PASS из suite.log.
# Здесь остаются только реальные HTTP-проверки изолированного Compose.
# Каждый fault profile регистрирует отдельного синтетического пользователя.
for fault in stt-outage llm-outage; do
  case "$fault" in
    stt-outage)
      actor=fixture; flag=P8_QA_STT_MODE ;;
    llm-outage)
      actor=worker; flag=P8_QA_LLM_MODE ;;
  esac
  env "$flag=unavailable" "${Q[@]}" up -d --no-deps --force-recreate \
    --wait --wait-timeout 60 "$actor"
  fault_status=0
  .venv/bin/python experiments/p8/p8_integration.py --profile "$fault" \
    --origin https://localhost:28766 --ca .local/tls/ca.crt --consent 2026-12-04 \
    --wav experiments/p0/stt/tts-wav/tts01.wav --evidence "$qa/$fault.json" \
    || fault_status=$?
  if [ "$fault_status" = 0 ]; then
    "${Q[@]}" exec -T backend python - "$(cat "$qa/$fault.json")" \
      <experiments/p8/verify_integration_db.py || fault_status=$?
  fi
  env "$flag=normal" "${Q[@]}" up -d --no-deps --force-recreate \
    --wait --wait-timeout 60 "$actor"
  test "$fault_status" = 0
done
# Отдельная реальная потеря Redis только своего одноразового Compose.
"${Q[@]}" stop redis
redis_status=0
code=$(curl --silent --show-error --noproxy '*' --max-time 10 --cacert .local/tls/ca.crt \
  --output /dev/null --write-out '%{http_code}' https://localhost:28766/health/ready) || redis_status=$?
"${Q[@]}" up -d --wait --wait-timeout 90 redis
test "$redis_status" = 0 && test "$code" = 503
curl --fail --silent --show-error --retry 5 --retry-delay 2 --max-time 10 \
  --cacert .local/tls/ca.crt --output /dev/null https://localhost:28766/health/ready
# Остановку выполнить только после P8.5-01/02 и P8.7-01, см. завершение ниже.
```

- **STT fault injection** `WorkerUnitTests.test_retryable_failure_schedules_outbox_and_keeps_budget`, `test_exhausted_budget_fails_with_error_job`, `test_retry_restores_stage_and_new_budget`. PASS: retryable unavailable, накопление физических попыток, неизменный дедлайн до исчерпания, failed с error_job, пользовательский retry создаёт единственную новую задачу. Измерять состояние БД, без ожидания истечения реального времени.
- **GigaChat fault injection** `test_p5_pipeline`: `test_transient_schedules_retry_and_keeps_budget`, `test_transient_exhausts_three_attempts`, `test_retry_after_too_long_fails_without_waiting`, `test_auth_failure_is_not_retried_and_not_scored`. PASS: контролируемое исключение `LLMTransientError` или auth, ограниченные retries, failed без Evaluation, повтор доставки завершённой задачи не перезаписывает Evaluation. `test_declined_clarification_evaluates_main_only` отдельно закрывает отказ.
- **Redis** fault injection в readiness/rate limit/outbox и реальная остановка выделенного сервиса: 503 на readiness при остановке, 200 после возврата, fail-closed login через тест, unpublished outbox удерживается и recovery завершает работу по дедлайну. Никаких flush, prune, остановки исходного проекта или изменения его env.
- Упавший assert = FAIL; недоступная инфраструктура или невозможность подтвердить изоляцию = BLOCKED. Каждый run иметь тег `live`, `controlled HTTP` или `fault injection`. Сохранять коды, статусы и имена тестов, без провайдерских тел.

## P8.5 — мобильная интеграция

### P8.5-00 — подготовить выделенный Android AVD

**Зависимости:** достаточно P8.2-01 и установленного SDK/image P0. Использовать выделенные AVD Android 35 ARM64 из имеющегося system image. Проверить место и память перед каждым запуском. Сохранить `aiinterview-p0` и другие AVD владельца. В Bash из корня:

```bash
./scripts/preflight --heavy
p0="$PWD/experiments/p0"
export ANDROID_HOME="$p0/android-sdk" ANDROID_SDK_ROOT="$p0/android-sdk"
export ANDROID_USER_HOME="$p0/home/.android"
export ANDROID_AVD_HOME="$PWD/.local/p8/avd"
export JAVA_HOME="$(find "$p0/jdk" -maxdepth 3 -type d -name Home | head -1)"
AVDM="$ANDROID_HOME/cmdline-tools/latest/bin/avdmanager"
EMU="$ANDROID_HOME/emulator/emulator"
ADB="$ANDROID_HOME/platform-tools/adb"
mkdir -p "$ANDROID_AVD_HOME"
test -x "$AVDM" && test -x "$EMU" && test -x "$ADB"
test -d "$ANDROID_HOME/system-images/android-35/google_apis/arm64-v8a"
"$ADB" devices -l
"$EMU" -list-avds
avd_id=$(openssl rand -hex 4)
create_qa_avd() {
  test ! -e "$ANDROID_AVD_HOME/$1.ini"
  test ! -e "$ANDROID_AVD_HOME/$1.avd"
  printf 'no\n' | "$AVDM" create avd --name "$1" \
    --package 'system-images;android-35;google_apis;arm64-v8a'
}
start_qa_avd() {
  ./scripts/preflight --heavy
  name=$1
  port=$2
  serial="emulator-$port"
  test -n "$name" && test "$((port % 2))" = 0
  if "$ADB" devices | awk -v want="$serial" '$1==want {found=1} END{exit !found}'; then
    return 1
  fi
  if lsof -nP -iTCP:"$port" -iTCP:"$((port+1))" -sTCP:LISTEN; then return 1; fi
  "$EMU" -avd "$name" -port "$port" -no-snapshot -memory 2048 -cores 2 \
    >".local/p8/$name.log" 2>&1 &
  emu_pid=$!
  boot=
  for i in {1..120}; do
    boot=$("$ADB" -s "$serial" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r' || true)
    [ "$boot" != 1 ] || break
    kill -0 "$emu_pid" || break
    sleep 2
  done
  test "$boot" = 1
  test "$("$ADB" -s "$serial" emu avd name | sed -n '1p' | tr -d '\r')" = "$name"
  test "$("$ADB" -s "$serial" shell getprop ro.product.cpu.abi | tr -d '\r')" = arm64-v8a
}
stop_qa_avd() {
  kill -0 "$emu_pid"
  test "$("$ADB" -s "$serial" emu avd name | sed -n '1p' | tr -d '\r')" = "$name"
  "$ADB" -s "$serial" emu kill
  for _ in {1..30}; do
    if ! kill -0 "$emu_pid" 2>/dev/null; then
      wait "$emu_pid" || true
      return 0
    fi
    sleep 1
  done
  return 1
}
host_avd="aiinterview-p8-host-$avd_id"
live_avd="aiinterview-p8-live-$avd_id"
release_avd="aiinterview-p8-release-$avd_id"
clean_avd="aiinterview-p8-clean-$avd_id"
```

Создавать по одному `create_qa_avd "$host_avd"`, затем `start_qa_avd "$host_avd" 5560` и `stop_qa_avd` после host fakes. Для device mode использовать `"$live_avd" 5560`; для R03 и M01–M11 `"$release_avd" 5562`; для отдельного clean N+1 `"$clean_avd" 5564`. Проверить, что предыдущий AVD завершил выход до запуска следующего. При конфликте занять другой свободный чётный порт и соседний +1, зафиксировать пару. При неготовности за 240 с сохранить обезличенный статус; один повтор после исправления среды или новый AVD при наличии места. Не использовать `-wipe-data`, uninstall, `pm clear` или force-create. Сохранить QA AVD для исследования.

### P8.5-01 — UI-сценарии на поставляемом APK

Зависит от P8.6-01, P8.7-01 (установка/обновление), P8.4-02 (controlled backend) и P8.5-00. Использовать SHA кандидата N+1, release AVD и матрицу M01–M11. В настройках UI endpoint `https://10.0.2.2:28766` для controlled; `https://10.0.2.2:18766` или настроенный production порт для TLS smoke. Через строгий TLS проверить оба маршрута, не отключая проверку сертификатов. Запись должна идти через кнопку приложения и Android permission диалог. Для M04/M05 включить host mic только на QA AVD командой `"$ADB" -s "$serial" emu avd hostmicon`. При отсутствии команды использовать Extended Controls → Microphone → Enable Host Microphone Access. На Mac с доступными встроенными динамиками и включённым микрофоном выбрать их в действующем audio route. После «Начать запись» воспроизвести `afplay -v 0.6 experiments/p0/stt/tts-wav/tts01.wav` на хосте и остановить запись после завершения команды. При установленном локальном loopback-маршруте можно использовать его без изменения конфигурации других приложений. Нажать «Прослушать» на APK. Чтобы независимо подтвердить сигнал без доступа к файлам APK, для M04 использовать проверку controlled STT ниже, для M05 — непустой осмысленный native-транскрипт. `emu avd hostmicoff` после фазы. Системное разрешение macOS просит владелец только при системном диалоге. При отсутствии маршрута аудио M04/M05 в части слышимого сигнала BLOCKED. [Android Emulator](https://developer.android.com/studio/releases/emulator) Сгенерированный WAV из драйвера даёт только STT integration evidence. Controlled UI (APK и реальный API, fake LLM/STT) проверяет ветки, а минимальный live backend smoke проводится в P8.4. Для обязательного скриншота использовать `"$ADB" -s "$serial" exec-out screencap -p > ".local/p8/Mxx.png"`; в отчёт переносить обезличенную копию. Серверное состояние подтверждать только для синтетических учётных записей по IDs/ORM и согласованной матрице.

Для M04 включить измерение на QA fixture `P8_QA_MEASURE_SIGNAL=1 "${Q[@]}" up -d --no-deps --force-recreate --wait --wait-timeout 60 fixture`. Снять `"${Q[@]}" logs --no-log-prefix fixture` и найти `p8-audio ... signal=1` для ID из probe. Измерение доказывает уровень записанного входного сигнала, воспроизведение проверяется отдельно. После кейса вернуть обычный fixture `"${Q[@]}" up -d --no-deps --force-recreate --wait --wait-timeout 60 fixture`, включая при FAIL. Не включать этот режим во время A07 и HTTP fault profiles.

**Действия на AVD выполняет агент.** Для диспетчеризации использовать `ADB` и подтверждённый serial. Для UI, доступного через Android accessibility, добавить запуск по свежему XML и точному label. Если label неоднозначен, прокрутить в UI, снять новый XML или использовать видимый экран AVD. Координаты не переносить между кадрами и AVD. Пароли синтетических аккаунтов вводить через GUI. `adb shell input text` применять только к фиксированному ASCII без секретов. Разрешение микрофона после проверки отказа восстановить через `"$ADB" -s "$serial" shell pm grant dev.redcollar.aiinterview android.permission.RECORD_AUDIO`. Для launcher использовать уже проверенную команду `monkey` из P8.7-01, для Home `shell input keyevent KEYCODE_HOME`, для Recent Apps `shell input keyevent KEYCODE_APP_SWITCH`. Неподдерживаемые автоматические действия выполнить агентом через UI AVD.

```bash
ui_tap() {
  local label=$1 xy
  "${ADB}" -s "$serial" shell uiautomator dump /sdcard/p8-window.xml >/dev/null
  xy=$("${ADB}" -s "$serial" exec-out cat /sdcard/p8-window.xml |
    .venv/bin/python -c '
import re, sys
import xml.etree.ElementTree as ET
wanted = sys.argv[1]
root = ET.parse(sys.stdin).getroot()
matches = [n for n in root.iter("node") if n.get("enabled") == "true"
           and wanted in {n.get("text"), n.get("content-desc")}]
if len(matches) != 1:
    sys.exit("one enabled UI match required")
box = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", matches[0].get("bounds", ""))
if box is None:
    sys.exit("missing UI bounds")
x1, y1, x2, y2 = map(int, box.groups())
if x1 >= x2 or y1 >= y2:
    sys.exit("empty UI bounds")
print((x1+x2)//2, (y1+y2)//2)
' "$label") || return 1
  local x y
  read -r x y <<<"$xy"
  "${ADB}" -s "$serial" shell input tap "$x" "$y"
}
```

**Подтверждение состояния backend для M01–M11.** Создать `experiments/p8/observe_mobile_db.py` из блока. Использовать только controlled стенд. Адрес зарегистрированного для кейса синтетического пользователя передавать через защищённый файл, не печатать. Протокол снимать до и после действий, чтобы привязать записи к одной сессии даже при закрытии экрана. Отрицательную проверку использованного access token даёт I01; на APK дополнительно сверяется отзыв DeviceSession.

```python
import json
import sys
from pathlib import Path

import django
from django.conf import settings

django.setup()

from apps.accounts.models import Consent, DeviceSession, User
from apps.evaluation.models import Evaluation
from apps.interviews.audio.storage import audio_exists
from apps.interviews.models import Answer, AudioCleanup, Interview, InterviewItem, Job

def observe():
    email, case = sys.argv[1:]
    if not email.startswith("p8-") or not email.endswith("@example.com"):
        raise ValueError("synthetic QA address required")
    if case not in {f"M{i:02}" for i in range(1, 12)}:
        raise ValueError("QA case required")
    user = User.objects.get(email__iexact=email)
    result = {
        "case": case,
        "theme": user.theme,
        "updated_name_check": user.name == "P8 QA Обновлённый",
        "consent_count": Consent.objects.filter(
            user=user, version=settings.CONSENT_VERSION).count(),
        "active_tokens": DeviceSession.objects.filter(user=user, revoked_at__isnull=True).count(),
        "revoked_tokens": DeviceSession.objects.filter(user=user, revoked_at__isnull=False).count(),
        "interviews": [],
    }
    for interview in Interview.objects.filter(owner=user).order_by("created_at", "pk")[:51]:
        rows = []
        for item in InterviewItem.objects.filter(interview=interview).order_by("ordinal"):
            evaluation = Evaluation.objects.filter(item=item, status="completed").first()
            answers = []
            for answer in Answer.objects.filter(item=item).order_by("kind"):
                has_audio = bool(answer.audio_path)
                answers.append({
                    "id": str(answer.pk),
                    "kind": answer.kind,
                    "input": answer.input_type,
                    "state": answer.state,
                    "transcript_present": bool(answer.transcript),
                    "edited_check": answer.transcript == "Исправленная синтетическая транскрипция.",
                    "audio_exists": has_audio and audio_exists(
                        Path(settings.PRIVATE_MEDIA_ROOT), answer.audio_path),
                    "audio_cleaned": has_audio and AudioCleanup.objects.filter(
                        audio_name=answer.audio_path, completed_at__isnull=False).exists(),
                    "jobs": list(Job.objects.filter(answer=answer).order_by("stage", "attempt")
                                 .values("id", "stage", "state", "physical_attempts")),
                })
            rows.append({"id": str(item.pk), "ordinal": item.ordinal, "state": item.state,
                         "topic_id": str(item.topic_id), "technology_id": str(item.topic.technology_id),
                         "score": evaluation.score if evaluation else None,
                         "answers": answers})
        result["interviews"].append({
            "id": str(interview.pk), "mode": interview.mode, "state": interview.state,
            "specialization_id": str(interview.specialization_id), "level": interview.level,
            "question_count": interview.question_count,
            "completed_at": interview.completed_at.isoformat() if interview.completed_at else None,
            "topic_ids": sorted(str(link.topic_id) for link in interview.topics.all()),
            "clarifications_used": interview.clarifications_used, "items": rows,
        })
    if len(result["interviews"]) > 50:
        raise ValueError("use fresh QA account")
    print(json.dumps(result, ensure_ascii=True, default=str))

try:
    observe()
except Exception as exc:
    sys.exit("FAIL mobile DB probe " + type(exc).__name__)
```

Из корня, `EMAIL_FILE="$qa/mobile-A.email"` или `mobile-B.email` с адресом A/B, права 0600. Для каждого снимка задать `CASE=M04` и `PHASE=before` / `after` или другую фазу из карточки:

```bash
"${Q[@]}" exec -T backend python - "$(cat "$EMAIL_FILE")" "$CASE" \
  <experiments/p8/observe_mobile_db.py >"$qa/$CASE-$PHASE.json"
"$ADB" -s "$serial" exec-out screencap -p >"$qa/$CASE-$PHASE.png"
```

Для M01 перед регистрацией отдельно записать отсутствие User, после регистрации использовать probe. Для M05 повторять снимок не дольше 120 с с интервалом 5 с, до маркера завершения и `audio_exists=false`. Для M08 сверить API-агрегаты независимо по снимку probe `M08-before.json` на controlled HTTPS. Следующий блок из корня запускается в TTY для `getpass`; он выводит только counts и не хранит токен. Для M03/M06 использовать ту же схему логина, `Driver.detail(token, uuid)` и выводить только факт `evaluation is None`.

```bash
.venv/bin/python - "$qa" "$EMAIL_FILE" <<'PYM08'
from collections import defaultdict
from datetime import datetime
from getpass import getpass
import json
from pathlib import Path
import sys
from types import SimpleNamespace

sys.path.insert(0, "experiments/p8")
from p8_integration import Driver, Failure, check
qa = Path(sys.argv[1])
probe = json.loads((qa / "M08-before.json").read_text())["interviews"]
email = Path(sys.argv[2]).read_text().strip()
check(email.startswith("p8-") and email.endswith("@example.com"), "QA account")
client = Driver(SimpleNamespace(origin="https://localhost:28766", ca=qa / ".local/tls/ca.crt"))
token = client.request("POST", "/auth/login", 200,
                       data={"email": email, "password": getpass("QA password: ")})
try:
    history = client.request("GET", "/interviews", 200, token)
    check(history["next_cursor"] is None, "use at most one QA history page")
    check({(x["id"], x["state"]) for x in history["items"]}
          == {(x["id"], x["state"]) for x in probe}, "history")
    rows = sorted([(datetime.fromisoformat(i["completed_at"]), i["id"], x["ordinal"],
                    x["topic_id"], x["technology_id"], x["score"])
                   for i in probe if i["state"] in {"completed", "partial"}
                   for x in i["items"] if x["score"] is not None], reverse=True)
    stats = client.request("GET", "/statistics", 200, token)
    for key, index, dimension in (("series", 1, "interview_id"),
                                  ("topics", 3, "topic_id"),
                                  ("technologies", 4, "technology_id")):
        grouped = defaultdict(list)
        for row in rows:
            grouped[row[index]].append(row[-1])
        expected = {}
        for identifier, values in grouped.items():
            window = values if key == "series" else values[:20]
            expected[identifier] = (len(window) if key != "series" else None,
                                    round(sum(window) / len(window), 2))
        observed = {x[dimension]: (x.get("answers_count"), x["percentage"]) for x in stats[key]}
        check(observed == expected, "stats " + key)
        if key == "series":
            check(stats["completed_interviews"] == len(expected), "count sessions")
    print(f"PASS M08: {len(probe)} interviews, {len(rows)} evaluated items")
except Failure as exc:
    sys.exit("FAIL M08 " + str(exc))
finally:
    client.request("POST", "/auth/logout", 204, token, data={"refresh": token["refresh"]})
PYM08
```

API-оценка, скрытая в M03/M06, проверяется UI и `GET /interviews/{id}`; ORM probe подтверждает, что оценка уже сохранена. Синтетические адреса начинать с `p8-`, результаты доступны только в QA.

### P8.5-02 — Flet device mode с реальным HTTPS API

A07 использует отдельный debug QA bundle, device harness `runFletDeviceTest`, Android 35
arm64-v8a и controlled HTTPS. Зависимости: P8.5-00, P8.4-02 и PASS A06. Запускать
тяжёлые задачи последовательно после heavy preflight. Проверки А07 используют
fake LLM и fake STT. Бюджет реальных GigaChat, OAuth и STT для A07 равен нулю.

Входная точка A07 — [a07_runner.py](stage4_diagnostics/a07_runner.py).
[Инструкция](stage4_diagnostics/P8_STAGE_4_FOLLOWUP.md#повторные-android-проверки)
описывает подготовку QA-копии, provisioning, два профиля и evidence. Оба
профиля требуют точное значение `P8_UI_ORIGIN=https://10.0.2.2:28766`. Старые
прямые команды `flet test android` и приватные скрипты ранних попыток
сохранены как исторические материалы. Для A07 запускать через новую точку
входа, которая проверяет проект, loopback-порт, fake LLM/STT, device harness
и упакованные Python-модули. Проверка `assembleDebug` сверяет входной
`app.zip`, финальный APK и обе копии публичного CA до установки. В QA-архив
применяется [патч транспорта](stage4_diagnostics/a07-controlled-origin.patch).
Он отключает наследование прокси, запрещает редиректы и сохраняет strict TLS.

PASS каждой ветки требует один pytest без skips, подтверждённый teardown
RemoteTester, `All tests passed!` и отдельный Flutter exit 0. К логу приложить
профиль, AVD, SHA-256 APK и входного `app.zip`, обезличенный HTTPS trace и
границы проверки обоих прокси и worker. Для `unavailable` сверить
терминальные jobs текста, retry и голоса и возврат worker к `normal`,
включая исключение из запуска. При отсутствии аудиовхода голосовая ветка
может подтвердить fallback. Для подтверждения upload и обработанной ошибки
нужны контролируемая транскрипция и соответствующие jobs. Слышимость и
реальная STT проверяются отдельно. Недоступные ресурсы дают BLOCKED,
неподтверждённое завершение, таймаут, неожиданный skip или провал проверки
bundle дают FAIL для соответствующей проверки.

Исторические результаты и решение по `live_budget=FAIL` зафиксированы в
[дополнении этапа 4](stage4_diagnostics/P8_STAGE_4_FOLLOWUP.md).

## P8.6 — сборка и release-подпись

### P8.6-01 — подготовка подписи и сборка

**Назначение:** выпустить новый подписанный APK с тем же ключом для будущих обновлений и проверить его до публикации.

**Зависимости:** P8.2-01, P8.3-02, проверенные CA/SAN LAN P8.7-00; Android host и release сборка серийны из-за общего build cache, PASS host не является технической зависимостью сборки; процесс хранения ключа утверждён владельцем.

**Исходное состояние:** `scripts/build-apk` строит Flet 1.1.4 с debug signing, пишет в свежий temp output, вызывает verifier, затем публикует; `mobile/build/flutter/android/app/build.gradle.kts` сейчас подписывает release debug-ключом. Установленный `flet_cli/commands/build_base.py:get_android_signing_env` поддерживает `FLET_ANDROID_SIGNING_KEY_STORE`, `FLET_ANDROID_SIGNING_KEY_STORE_PASSWORD`, `FLET_ANDROID_SIGNING_KEY_PASSWORD`, `FLET_ANDROID_SIGNING_KEY_ALIAS`; пароли из env, а не pyproject. Локально найдены Android build-tools 34/35/36 с apksigner, zipalign, aapt. Не считать старый Gradle output доказательством нового режима.

**Читать:** `scripts/build-apk`, `scripts/verify-apk.py`, `mobile/pyproject.toml`, `mobile/.venv/lib/python3.12/site-packages/flet_cli/commands/build_base.py` (`get_android_signing_env`), `mobile/build/flutter/android/app/build.gradle.kts`, `.gitignore`.

**Изменения:** `scripts/build-apk`, новый `scripts/verify-release-apk.py` и раздел «Сборка и установка APK» в `mobile/README.md`. В README заменить команды P6 точными вызовами build из этого пакета и явными путями P8.7. Legacy `scripts/install-apk` по умолчанию указывает на образец P6; для P8 применять только явные команды P8.7 с определённым serial и APK. P6 verifier и его unit tests сохраняются. Установленный Flet 1.1.4 в `flet_cli/commands/build_base.py:get_android_signing_env` принимает `FLET_ANDROID_SIGNING_KEY_STORE_PASSWORD` / `FLET_ANDROID_SIGNING_KEY_PASSWORD` из env, а также `--android-signing-key-store`, `--android-signing-key-alias`, `--build-number`. При отсутствии keystore шаблон release использует debug key. Гейт сверяет фактическую подпись при каждом запуске.

**Первичное создание** выполняется с владельцем только после проверки, что для этого applicationId ещё не выдавался релиз с другим ключом. При существующей установке из релиза использовать её ключ и ранее закреплённый fingerprint. Ниже запуск после подготовки `JAVA_HOME` как в build-apk:

```bash
umask 077
mkdir -p .local/p8/signing
chmod 700 .local/p8/signing
p0="$PWD/experiments/p0"
export JAVA_HOME="${JAVA_HOME:-$(find "$p0/jdk" -maxdepth 3 -type d -name Home | head -1)}"
test -x "$JAVA_HOME/bin/keytool"
key="$PWD/.local/p8/signing/aiinterview-release.p12"
[ ! -e "$key" ] && [ ! -e .local/p8/signing/cert.sha256 ] || exit 1
"$JAVA_HOME/bin/keytool" -genkeypair -storetype PKCS12 -keystore "$key" \
  -alias aiinterview-release -keyalg RSA -keysize 3072 -validity 10000 \
  -dname 'CN=AI Interview Release,O=Red Collar'
chmod 600 "$key"
set -o pipefail
pin=$("$JAVA_HOME/bin/keytool" -exportcert -storetype PKCS12 -keystore "$key" \
  -alias aiinterview-release | shasum -a 256 | cut -d' ' -f1)
[[ "$pin" =~ ^[0-9a-f]{64}$ ]]
printf '%s\n' "$pin" >.local/p8/signing/cert.sha256
```

`keytool` спрашивает пароль через TTY. Для PKCS12 используется один пароль хранилища и ключа. Владелец сохраняет отдельную зашифрованную резервную копию keystore, пароль хранит отдельно в менеджере паролей. До первой сборки восстановить копию по отдельному приватному пути и проверить `keytool -exportcert | shasum -a 256` против отпечатка; сверить SHA-256 файла копии. Закрепить публичный fingerprint в отчёте владельца до сборки. Изменять его только по явной процедуре смены ключа; отсутствие ключа, копии или pin — BLOCKED. Keystore, его копии и любые пароли не попадают в build context, Git, артефакты и APK.

**Точный порядок правок `scripts/build-apk`:**

1. Установить `umask 077; set +x` после `set -euo pipefail`. Заменить комментарий P6 debug на release. `ARTIFACT_DIR` потребовать из окружения, для каждого запуска новая директория. `LOG_DIR="$ARTIFACT_DIR/logs"`. Перед первым `mkdir -p` выполнить:

```bash
: "${AIINTERVIEW_APK_OUTPUT:?separate candidate output path required}"
ARTIFACT_DIR="$AIINTERVIEW_APK_OUTPUT"
LOG_DIR="$ARTIFACT_DIR/logs"
[ ! -e "$ARTIFACT_DIR" ] && [ ! -L "$ARTIFACT_DIR" ] || die "candidate directory already exists"
[[ "${ARTIFACT_DIR##*/}" =~ ^apk-[A-Za-z0-9-]+$ ]] ||
    die "invalid candidate directory name"
[ "$(dirname "$ARTIFACT_DIR")" = "$ROOT_DIR/.local/p8" ] ||
    die "candidate output must be directly under private .local/p8"
[[ $(stat -f %Lp "$ROOT_DIR/.local/p8") == 700 ]] || die "private staging required"
case "${AIINTERVIEW_BUILD_NUMBER:-}" in
    ""|*[!0-9]*|0*) die "build number must be positive decimal" ;;
esac
BUILD_NUMBER="$AIINTERVIEW_BUILD_NUMBER"
[[ ${#BUILD_NUMBER} -le 10 && $BUILD_NUMBER -le 2100000000 ]] || die "invalid build number"
[ "$ARCH" = arm64-v8a ] || die "release requires arm64-v8a"
```

2. Сохранить preflight, копирование публичного CA, окружение SDK/uv/Flet и `uv sync --frozen`. В release заменить `uv lock` на `uv lock --check --project "$MOBILE_DIR"`. Перед `BUILD_STARTED` вставить:

```bash
"$MOBILE_DIR/.venv/bin/python" -c 'from importlib.metadata import version; raise SystemExit(0 if version("flet") == version("flet-cli") == "1.1.4" else 1)' ||
    die "expected Flet and Flet CLI 1.1.4"
SIGN_DIR="$ROOT_DIR/.local/p8/signing"
KEYSTORE="$SIGN_DIR/aiinterview-release.p12"
PIN="$SIGN_DIR/cert.sha256"
ALIAS=aiinterview-release
[ -f "$KEYSTORE" ] && [ ! -L "$KEYSTORE" ] && [ -f "$PIN" ] && [ ! -L "$PIN" ] ||
    die "owner key and certificate pin required"
[[ ! -L "$SIGN_DIR" && $(stat -f %Lp "$SIGN_DIR") == 700 && $(stat -f %Lp "$KEYSTORE") == 600 && $(stat -f %Lp "$PIN") == 600 ]] ||
    die "private signing permissions required"
EXPECTED=$(cat "$PIN")
[[ "$EXPECTED" =~ ^[0-9a-f]{64}$ ]] || die "invalid certificate pin"
IFS= read -rs -p 'Release keystore password: ' SIGN_PASS </dev/tty
printf '\n' >/dev/tty
[ -n "$SIGN_PASS" ] || die "password required"
trap 'unset SIGN_PASS' EXIT
ACTUAL=$(P8_KEYPASS="$SIGN_PASS" "$JAVA_HOME/bin/keytool" -exportcert \
    -storetype PKCS12 -keystore "$KEYSTORE" -alias "$ALIAS" -storepass:env P8_KEYPASS \
    2>/dev/null | shasum -a 256 | cut -d' ' -f1) || die "keystore validation failed"
[ "$ACTUAL" = "$EXPECTED" ] || die "keystore fingerprint mismatch"
```

3. Заменить блок от `set +e` после `BUILD_OUTPUT` до следующего `set -e` точным кодом ниже. Отключение daemon ограничивает срок хранения signing env. В диагностике сохранять exit, версии и результаты password-free проверок. Gradle читает signing env, пароль не передаётся опциями CLI, через файлы или через вывод:

```bash
set +e
(
    cd "$MOBILE_DIR" || exit 1
    export FLET_ANDROID_SIGNING_KEY_STORE_PASSWORD="$SIGN_PASS"
    export FLET_ANDROID_SIGNING_KEY_PASSWORD="$SIGN_PASS"
    unset SIGN_PASS
    export GRADLE_OPTS="${GRADLE_OPTS:-} -Dorg.gradle.daemon=false"
    "$MOBILE_DIR/.venv/bin/flet" build apk \
        --yes --project aiinterview --artifact aiinterview \
        --product "AI Interview" --org dev.redcollar --bundle-id "$BUNDLE_ID" \
        --python-version "$PYTHON_VERSION" --arch "$ARCH" --module-name main \
        --skip-flutter-doctor --exclude tests --exclude .pytest_cache \
        --android-signing-key-store "$KEYSTORE" \
        --android-signing-key-alias "$ALIAS" --build-number "$BUILD_NUMBER" \
        --output "$BUILD_OUTPUT" .
) >/dev/null 2>&1
BUILD_EXIT=$?
unset SIGN_PASS
set -e
```

4. Заменить хвост от `APK="$(find` до EOF. В вычислениях использовать только APK из текущей приватной директории. Новый APK остаётся кандидатом до P8.7. Verifier получает badging и manifest непосредственно из проверяемого APK, затем проверяет zipalign, ABI и подпись.

```bash
[ "$BUILD_EXIT" -eq 0 ] || die "release build failed: $BUILD_EXIT"
APK_LIST="$BUILD_OUTPUT/apk.list"
find "$BUILD_OUTPUT" -maxdepth 2 -type f -name '*.apk' -print >"$APK_LIST"
[ "$(wc -l <"$APK_LIST" | tr -d '[:space:]')" = 1 ] || die "expected exactly one APK"
IFS= read -r APK <"$APK_LIST"
TOOLS="$ANDROID_HOME/build-tools/36.0.0"
"$ROOT_DIR/.venv/bin/python" "$SCRIPT_DIR/verify-release-apk.py" \
    "$TOOLS" "$APK" "$ARTIFACT_DIR" "$TLS_DIR/ca.crt" "$EXPECTED" "$BUILD_NUMBER" ||
    die "release verification failed"
mv "$APK" "$ARTIFACT_DIR/aiinterview-release.apk"
(
    cd "$ARTIFACT_DIR"
    shasum -a 256 aiinterview-release.apk >apk-sha256.txt
    stat -f%z aiinterview-release.apk >apk-size.txt
)
printf '%s\n' "$EXPECTED" >"$ARTIFACT_DIR/cert.sha256"
log "RESULT: PASS (candidate)"
```

**`scripts/verify-release-apk.py`** (дословно):

```python
import io
import re
import runpy
import subprocess
import sys
import zipfile
from pathlib import Path, PurePosixPath


class BadRelease(Exception):
    pass


def require(condition, label):
    if not condition:
        raise BadRelease(label)


def command(*args):
    result = subprocess.run(args, capture_output=True, timeout=120, check=False)
    require(result.returncode == 0, Path(args[0]).name)
    return result.stdout.decode()


def audit(archive, contains_secret, depth=0):
    require(depth <= 4, "archive nesting")
    seen = set()
    for entry in archive.infolist():
        path = PurePosixPath(entry.filename)
        require(not path.is_absolute() and ".." not in path.parts
                and path not in seen and "\\" not in entry.filename, "archive path")
        seen.add(path)
        basename = path.name.lower()
        require(not (basename == ".env" or basename.startswith(".env.")
                     or basename in {"id_rsa", "id_ed25519", "credentials",
                                     "credentials.json", "service-account.json"}
                     or basename.endswith((".key", ".p12", ".pfx", ".jks", ".keystore"))),
                "secret filename")
        if entry.is_dir():
            continue
        require(entry.file_size <= 512 * 1024**2, "archive member limit")
        data = archive.read(entry)
        if data.startswith((b"PK\x03\x04", b"PK\x05\x06")):
            with zipfile.ZipFile(io.BytesIO(data)) as nested:
                audit(nested, contains_secret, depth + 1)
        else:
            require(not contains_secret(data), "secret format")


def verify(tools, apk, report, ca, fingerprint, build):
    p6 = runpy.run_path(str(Path(__file__).with_name("verify-apk.py")))
    report = Path(report)
    sig = command(str(Path(tools) / "apksigner"), "verify", "--verbose", "--print-certs", apk)
    digests = re.findall(r"^Signer #[0-9]+ certificate SHA-256 digest: ([0-9a-fA-F]{64})$",
                         sig, flags=re.MULTILINE)
    require(len(digests) == 1 and digests[0].lower() == fingerprint, "signer pin")
    require("CN=Android Debug" not in sig and
            re.search(r"^Verified using v[23] scheme.*: true$", sig, re.MULTILINE),
            "release signer or APK signing scheme")
    command(str(Path(tools) / "zipalign"), "-c", "4", apk)
    aapt = str(Path(tools) / "aapt")
    badging = command(aapt, "dump", "badging", apk)
    manifest = command(aapt, "dump", "xmltree", apk, "AndroidManifest.xml")
    require(re.search(r"^package: name='dev\.redcollar\.aiinterview' versionCode='"
                      + re.escape(build) + "'", badging, re.MULTILINE), "package/versionCode")
    require("application-debuggable" not in badging, "debuggable APK")
    require(all(re.search(r"\(type 0x12\)0x0(?:\s|$)", line)
                for line in manifest.splitlines() if "android:debuggable(" in line),
            "manifest debuggable")
    require("sdkVersion:'24'" in badging and "targetSdkVersion:'36'" in badging,
            "P6 SDK baseline")
    require(badging.splitlines().count("native-code: 'arm64-v8a'") == 1, "badging ABI")
    permissions = set(re.findall(r"^uses-permission(?:-sdk-\d+)?: name='([^']+)'",
                                 badging, re.MULTILINE))
    require(permissions == {
        "android.permission.INTERNET", "android.permission.RECORD_AUDIO",
        "android.permission.MODIFY_AUDIO_SETTINGS", "android.permission.ACCESS_NETWORK_STATE",
        "dev.redcollar.aiinterview.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION",
    }, "P6 permission baseline")
    p6["verify"](apk, manifest, Path(ca).read_bytes())
    with zipfile.ZipFile(apk) as archive:
        abis = {name.split("/")[1] for name in archive.namelist()
                if name.startswith("lib/") and name.endswith(".so")}
        require(abis == {"arm64-v8a"}, "archive ABI")
        with zipfile.ZipFile(io.BytesIO(archive.read("assets/app.zip"))) as app:
            expected_ca = p6["certificate_der"](Path(ca).read_bytes())
            require(p6["certificate_der"](app.read("assets/ca.crt")) == expected_ca,
                    "asset CA")
        audit(archive, p6["contains_secret"])
    (report / "apk-badging.txt").write_text(badging)
    (report / "apk-manifest.txt").write_text(manifest)
    (report / "apk-signing.txt").write_text(sig)
    print("PASS release signature, P6 gates and archive")


if __name__ == "__main__":
    try:
        verify(*sys.argv[1:])
    except BadRelease as exc:
        sys.exit(f"FAIL release gate: {exc}")
    except Exception as exc:
        sys.exit(f"FAIL release gate: {type(exc).__name__}")
```

**Два build:** взять N строго больше максимального versionCode ранее выданного релиза; для первой release пары при исходном P6 code=1 использовать 2 и 3. N+1 — кандидат для поставки. Перед каждым запуском сверить наличие build-tools 36.0.0 и TLS gate P8.7-00.

```bash
N=2 # Для ранее выданного release заменить по правилу выше.
AIINTERVIEW_BUILD_NUMBER="$N" AIINTERVIEW_APK_OUTPUT="$PWD/.local/p8/apk-base-$N" ./scripts/build-apk
V=$((N + 1))
AIINTERVIEW_BUILD_NUMBER="$V" AIINTERVIEW_APK_OUTPUT="$PWD/.local/p8/apk-candidate-$V" ./scripts/build-apk
cmp ".local/p8/apk-base-$N/cert.sha256" ".local/p8/apk-candidate-$V/cert.sha256"
```

Отрицательные проверки на текущем кандидате и сохранённом P6 APK. Запускать из корня после обеих сборок. Результат exit=1 и строго указанный gate, иначе FAIL.

```bash
CAND="$PWD/.local/p8/apk-candidate-$V"
TOOLS="${ANDROID_HOME:-$PWD/experiments/p0/android-sdk}/build-tools/36.0.0"
NEG=$(mktemp -d "$PWD/.local/p8/apk-negative.XXXXXX")
debug_apk="$PWD/experiments/p6/artifacts/apk/aiinterview.apk"
test -f "$debug_apk"
negative() {
  local apk=$1 fingerprint=$2 output=$3 status=0
  .venv/bin/python scripts/verify-release-apk.py "$TOOLS" "$apk" "$NEG" \
    .local/tls/ca.crt "$fingerprint" "$V" >"$NEG/$output" 2>&1 || status=$?
  test "$status" = 1
  grep -Fxq 'FAIL release gate: signer pin' "$NEG/$output"
}
negative "$CAND/aiinterview-release.apk" "$(printf '%064d' 0)" wrong-pin.log
negative "$debug_apk" "$(cat .local/p8/signing/cert.sha256)" debug-signer.log
```

Локальный signer должен быть единственным, v2/v3 проходит, fingerprint совпадает, manifest, SDK и ABI согласованы с P6, scan известных форматов проходит. Обнаружение случайного совпадения требует закрытого разбора и отдельного решения. До проверки конечного кандидата на AVD финальный путь пуст. Перенос в `experiments/p8/artifacts/apk/aiinterview-release.apk` выполняется только по P8.7.

## P8.7 — проверка и передача

### P8.7-00 — TLS gate до APK

Независимый gate P8.2-03 → P8.7-00 → P8.6. До сборки проверить CA, SAN localhost / 10.0.2.2 / конкретный частный LAN IP и bind только на loopback и LAN. Брать PORT и LAN_IP из подтверждённой конфигурации, не печатать `.env`. Bind проверить `docker --context orbstack inspect --format '{{json .NetworkSettings.Ports}}' "$("${C[@]}" ps -q proxy)"`. Использовать фактический порт во всех live вызовах:

```bash
: "${PORT:?set confirmed TLS port}" "${LAN_IP:?set confirmed private LAN IP}"
openssl verify -CAfile .local/tls/ca.crt .local/tls/server.crt
openssl x509 -in .local/tls/server.crt -noout -checkend 3600 -ext subjectAltName
.venv/bin/python - "$PORT" "$LAN_IP" <<'PYTLS'
import http.client
import json
import socket
import ssl
import sys

from ipaddress import ip_address, ip_network
port, lan = int(sys.argv[1]), sys.argv[2]
if not any(ip_address(lan) in ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
    sys.exit("FAIL: expected private LAN IPv4")
ca = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
ca.hostname_checks_common_name = False
ca.load_verify_locations(".local/tls/ca.crt")
for host in ("localhost", lan):
    connection = http.client.HTTPSConnection(host, port, context=ca, timeout=5)
    try:
        connection.request("GET", "/health/ready")
        response = connection.getresponse()
        checks = json.loads(response.read(4096))
        if response.status != 200 or checks["status"] != "ok":
            sys.exit("FAIL TLS readiness")
    finally:
        connection.close()
for context, host, code in (
    (ca, "10.0.2.2", None),
    (ca, "192.0.2.254", 64),
    (ca, "p8-mismatch.invalid", 62),
    (ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT), "localhost", "untrusted"),
):
    with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
        try:
            with context.wrap_socket(raw, server_hostname=host):
                if code is not None:
                    sys.exit("FAIL TLS unexpectedly accepted")
        except ssl.SSLCertVerificationError as exc:
            if code == exc.verify_code or (code == "untrusted" and exc.verify_code in {19, 20, 21}):
                continue
            sys.exit(f"FAIL TLS verify code {exc.verify_code}")
print("PASS CA, loopback, LAN, emulator SAN and negative trust/hostname")
PYTLS
```

Доказательство Android-маршрута — M01. Проверка `SSLContext` требует SAN и отклоняет неверные DNS-имя, IP и CA. Неверный SAN или CA, истечение сертификата, wildcard bind либо отсутствие readiness останавливают выпуск. [Python ssl](https://docs.python.org/3/library/ssl.html)

### P8.7-01 — чистая установка и обновление

**Зависимости:** P8.6-01 и release AVD из P8.5-00, controlled backend P8.4-02. Из корня использовать Bash и `ADB`, `serial` из P8.5-00. До запуска сверить отсутствие пакета; при наличии выбрать новую QA AVD. Никаких uninstall, wipe и install `-d`.

```bash
PKG=dev.redcollar.aiinterview
BASE="$PWD/.local/p8/apk-base-$N"
CAND="$PWD/.local/p8/apk-candidate-$V"
test "$V" -gt "$N"
(cd "$BASE" && shasum -a 256 -c apk-sha256.txt)
(cd "$CAND" && shasum -a 256 -c apk-sha256.txt)
cmp "$BASE/cert.sha256" "$CAND/cert.sha256"
test -z "$("$ADB" -s "$serial" shell pm list packages "$PKG" | tr -d '\r')"
"$ADB" -s "$serial" install "$BASE/aiinterview-release.apk"
"$ADB" -s "$serial" shell dumpsys package "$PKG" |
  awk -v expected="$N" '/versionCode=/ && !seen++ {ok=($1=="versionCode=" expected)} END{exit !ok}'
"$ADB" -s "$serial" shell monkey -p "$PKG" -c android.intent.category.LAUNCHER 1
```

После выхода из блока выполнить M01 на N, затем создать активную тренировку и ввести локальный черновик. Зафиксировать UUID и состояние, отправить Home и дождаться сохранения. Только затем выполнить отдельный блок:

```bash
"$ADB" -s "$serial" install -r "$CAND/aiinterview-release.apk"
"$ADB" -s "$serial" shell dumpsys package "$PKG" |
  awk -v expected="$V" '/versionCode=/ && !seen++ {ok=($1=="versionCode=" expected)} END{exit !ok}'
"$ADB" -s "$serial" shell monkey -p "$PKG" -c android.intent.category.LAUNCHER 1
```

После промежуточного M01 на N подтвердить HTTPS, создать активную тренировку и набрать уникальный синтетический текст без отправки; уйти Home, дождаться сохранения локального состояния, отметить UUID и значение темы. После update проверить вход без повторной регистрации, сохранение endpoint, профиль и продолжение того же interview и поддерживаемого локального draft. Зафиксировать версии, SHA обеих сборок, общий fingerprint, два результата adb и обезличенные кадры. Для доказательства чистой установки именно N+1 остановить release AVD, создать и запустить clean AVD по P8.5-00, проверить отсутствие пакета командой выше и выполнить `"$ADB" -s "$serial" install "$CAND/aiinterview-release.apk"`, сверить версию V той же командой awk, запустить launcher. Выполнить M01 на clean N+1 с отдельным аккаунтом. Остановить clean AVD, вновь запустить release AVD, закрыть тренировку, оставленную после проверки обновления, затем выполнить M02–M11 на нём. Доказательство M01 остаётся привязано к SHA N+1 и clean AVD. Успешная установка N+1 поверх N и чистый запуск N+1 — два отдельных evidence. Досрочный exit, неверный versionCode, потеря сессии/draft или несовместимая подпись — FAIL. Недоступная чистая QA AVD — BLOCKED.

**Изоляция Android backup и secure storage.** На release AVD с синтетической сессией использовать локальный транспорт через процедуру ниже. Прочитать исходные настройки, переключать их только на выделенном AVD и затем вернуть. Обязателен конкретный per-package отказ. На новом clean AVD зафиксировать экран входа до M01. Тест `mobile/tests/test_api_client.py::test_old_tokens_rejected_after_failed_delete_and_origin_change` берётся из A05. Настоящее восстановление/перенос между устройствами остаётся самостоятельным требованием P9. [Android backup](https://developer.android.com/identity/data/testingbackup) [Проверка отказа CTS](https://android.googlesource.com/platform/cts/+/fdb151677aa30c27f025115926cb3c12c0ad2a14/hostsidetests/backup/src/android/cts/backup/BaseBackupHostSideTest.java)

```bash
(
  set -euo pipefail
  bm() { "$ADB" -s "$serial" shell bmgr "$@" | tr -d '\r'; }
  old_list=$(bm list transports)
  old_transport=$(awk '$1=="*" {print $2}' <<<"$old_list")
  old_enabled=$(bm enabled)
  case "$old_enabled" in
    'Backup Manager currently enabled') old_flag=true ;;
    'Backup Manager currently disabled') old_flag=false ;;
    *) exit 2 ;;
  esac
  target=com.android.localtransport/.LocalTransport
  test -n "$old_transport" && grep -Fq "$target" <<<"$old_list" || exit 2
  restore_bmgr() {
    local status=$?
    trap - EXIT
    bm transport "$old_transport" >/dev/null || status=2
    bm enable "$old_flag" >/dev/null || status=2
    exit "$status"
  }
  trap restore_bmgr EXIT
  bm enable true
  bm transport "$target"
  bm list transports | awk -v t="$target" '$1=="*" && $2==t {ok=1} END{exit !ok}'
  bm backupnow "$PKG" >"$qa/R05-backupnow.txt"
  if grep -Fxq "Package $PKG with result: Success" "$qa/R05-backupnow.txt"; then exit 1; fi
  grep -Fxq "Package $PKG with result: Backup is not allowed" "$qa/R05-backupnow.txt" || exit 2
)
```

Exit 0 требуется для R05 вместе с manifest и clean login. Exit 1 при принятом backup — FAIL, exit 2 или ошибка транспорта — BLOCKED. Никаких облачных backup и ручного копирования secure prefs.

### P8.7-02 — LAN и передача на Honor

**Назначение:** подготовить файл и TLS-подключение без USB; физическая установка только P9.

**Зависимости:** P8.7-00, P8.6-01, P8.7-01, P8.4-01/02, P8.3-03 и P8.5-01/02. Выпускается только APK N+1, проверенный по R01–R05.

**Исходное состояние:** Compose bind на конкретный `AIINTERVIEW_TLS_BIND`, стандартный порт 18766, AVD origin `https://10.0.2.2:18766`; проверка сертификата обязательна. IP сети и SAN в этой сессии не установлены.

**Читать:** `infra/compose.yaml`, `scripts/setup`, `mobile/aiinterview/config.py`, `mobile/aiinterview/api.py`, `mobile/README.md`.

**Изменить:** NO_CODE_CHANGES, если действующий сертификат подходит. При переносе на другой LAN IP обновить серверный сертификат под тем же доверенным CA и повторить TLS gate. Пересборка APK требуется при изменении встроенного CA.

**Алгоритм:** определить активный приватный LAN IP Mac и соответствующий интерфейс; проверить bind и порт, IP должен совпадать с SAN server cert. Выполнить локальный TLS health с `--cacert` и URL LAN IP без `-k`, проверить фаервол и сетевую доступность с другого устройства при наличии без регистрации. Backend URL в телефоне указать `https://<LAN_IP>:<port>` без пути; доверие реализовано CA внутри APK, системную проверку не отключать. Для передачи владельцу предложить его выбранный защищённый канал Wi-Fi/LAN и SHA-256: физическая передача/установка P9. Открытый файловый сервер без аутентификации не запускать автоматически.

**Команды:** повторить P8.7-00 непосредственно перед копированием. Для отчёта сохранить публичный отпечаток CA через `openssl x509 -in .local/tls/ca.crt -noout -fingerprint -sha256`. Отдельное устройство при наличии обращается к `https://$LAN_IP:$PORT/health/live` со строгим доверием проектному CA. На Android адрес вводится через экран M01.

**Ожидается:** CA и SAN совпадают, HTTPS health доступен, у владельца есть точный путь и контрольная сумма. Настоящее подключение Honor не заявлять до P9.

**Ошибки:** mismatch IP/SAN, изменился CA, фаервол или закрытая изоляция сети — STOP, не обходить проверку сертификата; один повтор после устранения причины. Адрес и способ передачи согласовать с владельцем при необходимости.

**Регрессии:** неверное имя или неверный CA не проходят TLS; подмена HTTP отвергается `normalize_base_url`.

**Артефакты:** LAN-IP и порт, публичный отпечаток CA, результат TLS health, SHA-256 APK, инструкция владельцу.

**Публикация:** после PASS обязательных gates создать новый пустой каталог `experiments/p8/artifacts/apk` с 0700, скопировать из `$CAND` только `aiinterview-release.apk`, `apk-sha256.txt`, `apk-size.txt`, `cert.sha256`, `apk-badging.txt`, `apk-manifest.txt`, `apk-signing.txt`, затем `(cd experiments/p8/artifacts/apk && shasum -a 256 -c apk-sha256.txt)`. Сверить итоговый SHA с доказательством ручной проверки. Если каталог уже существует, STOP и зафиксировать коллизию. Release-пароли и keystore не копировать.

**Приёмка:** доказано соответствие TLS и локальный LAN bind, опубликованы только проверенные байты. Итоговый PASS P9 требует всех действующих критериев `docs/MASTER_PLAN.md` и `docs/TEST_STRATEGY.md`:

- Установка APK вручную по Wi-Fi на Honor, совместимость Android API/ABI, TLS LAN, вход, запись настоящим микрофоном и воспроизведение, текст, уточнение, полная сессия, продолжение, история и статистика. Без физического доступа P9 физически BLOCKED. USB/ADB на Honor не требуются.
- STT по P0-методике на размеченной человеческой речи с IT-терминологией и непрерывном человеческом фрагменте 180 секунд. TTS и склейка для этих измерений не применяются.
- Независимая экспертная оценка P5 по первоисточникам и отдельной контрольной выборке (≥40 ответов, включая уточнение и инъекции). Цели TEST_STRATEGY: ≥80% совпадений по критериям, MAE ≤10 баллов, ≥90% корректных альтернатив в указанном диапазоне и отсутствие выполненных инструкций инъекции. Реальное истечение/обновление OAuth имеет отдельное evidence P8.4.
- Содержательная проверка всех 396 вопросов P3 по первоисточникам с отдельным evidence.
- Android secure storage: на другом устройстве токены не восстанавливаются, недоступное хранилище требует входа. Приложить проверку P8.7-01 и закрыть любое оставшееся BLOCKED.

Сохранить незакрытые результаты отдельно по каждому gate. Выпуск P8 и доказательства автоматических/AVD тестов не закрывают итоговый продуктовый PASS.

**Завершение:** выполнять также при FAIL/BLOCKED публикации после окончания зависимых проверок. После последнего сценария QA собрать короткую сводку из `"${Q[@]}" ps -a`. Убедиться, что имя из этой сессии имеет префикс `aiinterview-p8-` и что `docker --context orbstack ps -a --filter "label=com.docker.compose.project=$project"` показывает только свои контейнеры. Выполнить `"${Q[@]}" down --timeout 20`, проверить отсутствие контейнеров этого project label, сохранить его volumes и закрытый evidence. Завершить только активный QA AVD командой `stop_qa_avd` из P8.5-00. Сверить первоначальные и финальные состояния dev/test проектов и записать санкционированные изменения runtime.


## Итог независимого Plan Review

Статус `APPROVED_FOR_IMPLEMENTATION`. B2 закрыт утверждённым scope и допуском P8.2-03 до записи. Адресная проверка B2 проведена статически. Статусы остальных 15 пакетов перенесены из предыдущего ревью. PASS выполнения записывается только в будущем протоколе исполнения.

| Пакет | Статус ревью плана |
|---|---|
| P8.1-01 | Проверен |
| P8.2-01 | Исправлен |
| P8.2-02 | Исправлен |
| P8.2-03 | Одобрен, B2 закрыт |
| P8.3-01 | Исправлен |
| P8.3-02 | Проверен |
| P8.3-03 | Исправлен |
| P8.4-01 | Исправлен |
| P8.4-02 | Исправлен |
| P8.5-00 | Исправлен |
| P8.5-01 | Исправлен |
| P8.5-02 | Исправлен |
| P8.6-01 | Исправлен |
| P8.7-00 | Исправлен |
| P8.7-01 | Исправлен |
| P8.7-02 | Исправлен |

- **B2 закрыт.** P8 поддерживает чистую установку, актуальную БД и перечисленные хвосты четырёх приложений. Исключительное состояние среды получает BLOCKED до применения. Диагностика, исходные ресурсы и снимок сохраняются для последующего адресного решения.

Отдельные предпосылки исполнения проверяются в P8, включая квоту GigaChat, доступность STT, аудиомаршрут AVD и результат backup transport. Если сигнал или транспорт недоступны, связанные критерии остаются BLOCKED.

Владелец нужен для согласования простоя, если среду используют внешние пользователи, доступа к GigaChat и допустимого расхода квоты, выбора и хранения release-ключа и его резервной копии, системных разрешений macOS при запросе, решения о данных при откате после открытия ingress, выбора защищённого канала передачи и физической работы на Honor в P9. Инвентаризация, штатный откат до открытия ingress, проверки старых миграций, работа в AVD, сбор артефактов и разбор ошибок выполняются агентом.
