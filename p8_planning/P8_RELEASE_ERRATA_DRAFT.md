# P8.6-01 · Черновик интеграции release errata

**Статус — DRAFT / PENDING_INDEPENDENT_STATIC_REVIEW.** Эта редакция меняет критерий F2 по прямому решению владельца: две полные unsigned сборки на доверенном Mac в свежих рабочих каталогах с контролируемыми входами и offline-настройками, без утверждения о полной изоляции. F2 и R02 ещё не реализованы и не прошли исполнение; подписание и выпуск BLOCKED до независимого ревью плана, реализации и прохождения гейтов. Подписание допускается только для двух утверждённых aligned APK без перекомпиляции. Источники: [последний follow-up](P8_RELEASE_BLOCKERS_FOLLOWUP.md), [план](P8_IMPLEMENTATION_PLAN.md), [матрица](P8_TEST_MATRIX.md), [чек-лист](P8_EXECUTION_CHECKLIST.md). Команды относятся к будущей попытке; при переносе использовать заголовки и текстовые якоря.

## Порядок применения и открытые допуски

**Разделение фаз (P8.6-R9).** После независимого ревью текущая production-реализация ограничена release scripts, observer, collector, verifier и runbook. Написание и изменение тестов и fixtures, синтетические и ручные прогоны, сборки и live-действия в эту фазу не входят. Сценарии, команды и критерии I12/R02, ошибочного pin/debug и stub acceptance ниже относятся к отдельной последующей фазе тестирования и сохраняются как условия её приёмки. Отдельная release-фаза после допуска выполняет реальные N/V, подпись и последующие R/M по действующим условиям. Завершение production-разработки не означает приёмку тестов или выпуск.

1. Сверить актуальный этап 4 по §10. A05 и оба адресных Android кейса A06 уже прошли. Guarded normal и unavailable имеют технический PASS. Этап 4 закрыт решением владельца; переход к этапу 5 разрешён при остальных условиях. Исторический `live_budget=FAIL` сохранён. Тяжёлые release-фазы ждут освобождения QA AVD и build cache. [Чек-лист](P8_EXECUTION_CHECKLIST.md) · [Follow-up этапа 4](stage4_diagnostics/P8_STAGE_4_FOLLOWUP.md)
2. Согласовать изменения во всех трёх документах единым набором. Порядок исполнения после допуска: P8.7-00 → P8.6-01 → P8.7-01 (R03/R05) → P8.5-01 (M01–M11) → P8.7-02 (предпубликационный gate, публикация, передача). M01 на clean N+1 выполняется один раз в P8.7-01 и учитывается в P8.5-01 ссылкой на то же evidence. Чистый запуск R05 фиксируется до действий M01. Технический допуск R04 предшествует копированию, итоговый R04 PASS следует за передачей.
3. До соответствующей фазы нужны подтверждение истории ключей/versionCode, закреплённый публичный pin, восстановимая копия ключа, подтверждённые PORT/LAN IP, строго проверенный controlled HTTPS, локальный backup transport, аудиомаршрут, допуск одного APK upload/Job с отдельно согласованным cap B для M05 live и защищённый канал владельца. Если предпосылка отсутствует, связанный шаг BLOCKED с причиной. Отклонение от ожидаемого результата при доступной предпосылке — FAIL. В матрице править только перечисленные строки и карточки. В чек-листе заменять тело указанных открытых пунктов, сохраняя `[ ]` и уже зафиксированное evidence. Критерии P9 сохраняются.

Все shell-блоки рассчитаны на Bash на Mac из корня проекта и `set -euo pipefail`, если не указано иное. `qa` — подтверждённый каталог уже созданного controlled проекта, взятый из `.local/p8/controlled-path` и сверенный с `$qa/project` и Compose labels. `Q=(bash "$qa/compose-p8")`, `C` — исходный массив основного проекта из P8.2-01. `PRIVATE_DIR` — свежий приватный каталог текущей release-попытки под `.local/p8` с правами 0700. Для следующих сессий восстанавливать только зафиксированные идентификаторы попытки, пути и SHA, затем проверять их заново. Полные конфиги, токены, пароли и тела ответов в публичное evidence не включать.

## 1. Точечное исключение образца oauthlib и вложенные ZIP

**План.** В P8.6-01 в блоке `scripts/verify-release-apk.py` добавить `import hashlib`. Вставить следующий фрагмент вместо `audit`. `require` и `BadRelease` из плана. В `verify` заменить существующий обход и чтение ZIP этим вызовом `verify_archive`.

```python
OAUTHLIB_EXAMPLE = "assets/sitepackages.zip!oauthlib/oauth2/rfc6749/parameters.pyc"
OAUTHLIB_SAMPLE_SHA = "ae509b8c90471b93db4e25b65e49e4277c1c1cd7ca7a6ac8ae34693b5c338a12"
OAUTHLIB_CHAIN = ("assets/sitepackages.zip", "oauthlib/oauth2/rfc6749/parameters.pyc")
ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06")
MAX_EXPANDED_BYTES = 256 * 1024**2
MAX_MEMBERS = 4096


def scan_member(data, member_path, contains_secret, assignment):
    if member_path == OAUTHLIB_EXAMPLE:
        matches = list(assignment.finditer(data))
        if (len(matches) == 1
                and hashlib.sha256(matches[0].group(0)).hexdigest() == OAUTHLIB_SAMPLE_SHA):
            start, end = matches[0].span()
            checked = data[:start] + bytes(end - start) + data[end:]
            require(not contains_secret(checked), "secret format")
            print(f"PASS archive sample rule oauthlib-4.0.1: {member_path}")
            return
    require(not contains_secret(data), "secret format")


def audit(archive, contains_secret, assignment, budget, depth=0, parents=()):
    require(depth <= 4, "archive nesting")
    require(not contains_secret(archive.comment), "secret format")
    seen = set()
    for entry in archive.infolist():
        budget["members"] -= 1
        budget["bytes"] -= entry.file_size
        require(budget["members"] >= 0 and budget["bytes"] >= 0, "archive budget")
        for field in (entry.orig_filename.encode("utf-8"), entry.comment, entry.extra):
            require(not contains_secret(field), "secret format")
        path = PurePosixPath(entry.filename)
        require(not path.is_absolute() and ".." not in path.parts
                and path not in seen and "\\" not in entry.orig_filename
                and entry.orig_filename == entry.filename, "archive path")
        seen.add(path)
        basename = path.name.lower()
        require(not (basename == ".env" or basename.startswith(".env.")
                     or basename in {"id_rsa", "id_ed25519", "credentials",
                                     "credentials.json", "service-account.json"}
                     or basename.endswith((".key", ".p12", ".pfx", ".jks", ".keystore"))),
                "secret filename")
        require(entry.file_size <= 512 * 1024**2, "archive member limit")
        data = archive.read(entry)
        if entry.is_dir():
            require(not data, "archive format")
            continue
        chain = (*parents, entry.filename)
        stream = io.BytesIO(data)
        if basename.endswith(".zip") or data.startswith(ZIP_MAGIC) or zipfile.is_zipfile(stream):
            stream.seek(0)
            with zipfile.ZipFile(stream) as nested:
                prefix_end = min(
                    (member.header_offset for member in nested.infolist()),
                    default=nested.start_dir,
                )
                require(not contains_secret(data[:prefix_end]), "secret format")
                audit(nested, contains_secret, assignment, budget, depth + 1, chain)
        elif chain == OAUTHLIB_CHAIN:
            scan_member(data, OAUTHLIB_EXAMPLE, contains_secret, assignment)
        else:
            require(not contains_secret(data), "secret format")


def verify_archive(apk, manifest, ca, p6):
    try:
        with zipfile.ZipFile(apk) as archive:
            audit(archive, p6["contains_secret"], p6["SECRET_PATTERNS"][-1],
                  {"bytes": MAX_EXPANDED_BYTES, "members": MAX_MEMBERS})
            abis = {name.split("/")[1] for name in archive.namelist()
                    if name.startswith("lib/") and name.endswith(".so")}
            require(abis == {"arm64-v8a"}, "archive ABI")
            with zipfile.ZipFile(io.BytesIO(archive.read("assets/app.zip"))) as app:
                try:
                    expected_ca = p6["certificate_der"](Path(ca).read_bytes())
                    actual_ca = p6["certificate_der"](app.read("assets/ca.crt"))
                except (KeyError, ValueError):
                    raise BadRelease("asset CA") from None
                require(actual_ca == expected_ca, "asset CA")
        try:
            p6["verify"](apk, manifest, Path(ca).read_bytes())
        except ValueError:
            raise BadRelease("P6 manifest or archive policy") from None
    except (zipfile.BadZipFile, EOFError, OSError, RuntimeError, NotImplementedError, KeyError) as exc:
        raise BadRelease("archive format") from exc
```

> Вызвать `verify_archive(apk, manifest, ca, p6)` вместо прежнего блока `p6["verify"]` и `with zipfile.ZipFile(apk)`. Для ошибок библиотеки распаковки, включая `zlib.error`, добавить эту ошибку в обработчик `archive format` с `import zlib`. Ошибка CRC или повреждённый архив дают фиксированную метку `archive format`. Аудит покрывает распакованные файлы, префиксы вложенных ZIP и перечисленные поля центрального каталога. Пределы 256 MiB/4096 общие для всех уровней, одинаковы для N/N+1 и закреплены до запуска. В P6 измерено 83 420 689 байт и 1874 записи. Исключение ограничено содержимым одной записи по точной цепочке и повторным scan. Сохранять метку исключения и SHA обоих проверенных APK в закрытом логе. Диагностика не содержит подозрительных имён и совпавших байтов. P6 APK и verifier сохраняются.

**Будущая проверка.** Добавить адресные кейсы в новый `mobile/tests/test_release_apk_audit.py`, загружая release verifier через `runpy.run_path`. Для положительного образца взять запись из локального P6 APK через `ZipFile` в памяти, не выводя bytes и не меняя APK. Если образца нет, положительный кейс с реальным хешем BLOCKED. Каждый негатив использует синтетическое присваивание или фальшивый маркер приватного ключа, реальные секреты не нужны. Проверить чистую запись, ровно один штатный пример, тот же пример по другому пути и как одиночное имя с `!`, изменённый хеш, два совпадения последнего паттерна, штатный пример плюс другой детектируемый формат в той же записи, вложенный ZIP с безопасным префиксом и плохим членом, секрет в ZIP-префиксе, прежние запреты имён и глубины. Негативы дают `BadRelease` с соответствующей меткой, вывод без совпавших байтов. Сохранить exit и перечень кейсов.

```bash
.venv/bin/python -m py_compile scripts/verify-release-apk.py
(cd mobile && .venv/bin/python -m pytest -o addopts= -q \
    tests/test_release_apk_audit.py tests/test_apk_validation.py)
```

Дополнительно прогнать будущие targeted кейсы с повреждённым `.zip`, повреждённым ZIP magic без расширения, неверным CRC, синтетическими маркерами в archive comment, имени, entry comment, extra и metadata directory entry, общим лимитом записей и распаковки на малых порогах. Проверить итог каждого кейса и отсутствие секретных байтов в выводе.

**Матрица.** В `Матрица A/I/M/R` заменить критерий I12 следующим текстом.

> Обезличенные логи этапа 3 сохраняют исторический PASS. В текущей попытке проверить новые передаваемые логи и оба APK по содержимому, ZIP-префиксам, именам, комментариям и extra fields центрального каталога с форматными детекторами P6, общими лимитами и точечным исключением oauthlib. Targeted негативы и P6 verifier PASS. Найденный формат, неверный результат или пропущенный доступный обязательный кейс — FAIL. Отсутствующая обязательная проверка или P6 fixture — BLOCKED.

Добавить к строке R02 ссылку `«аудит и regressions I12»`. **Чек-лист.** Добавить в открытый пункт P8.6-01 `«I12 APK: точечное исключение oauthlib и повторный scan, nested ZIP и тесты исключения; P6 verifier без изменений»`.

**Сверка.** Последний элемент `SECRET_PATTERNS` — шаблон assignment, `group(0)` соответствует хешу из ревью. P6 verifier отдельно проверяет `assets/app.zip`, а разрешённое совпадение лежит в другом ZIP. При изменении имени, числа или хеша выпустить FAIL для закрытого разбора. [P6 verifier](../../scripts/verify-apk.py) · [Исходное замечание](P8_RELEASE_READ_ONLY_REVIEW.md#1-apk-аудит-блокирует-штатную-зависимость)

### R02: точный состав внешнего APK и вложенных контейнеров

QA staging, `run.*`/`review-*`, device logs и QA APK держать вне Flet staging. Две полные unsigned-сборки из §3 дают N и V. Для каждого выровненного unsigned APK независимо рассмотреть все записи по producer receipts, затем утвердить отдельные `apk-content-N.json` и `apk-content-V.json`. Наличие в архиве само по себе не доказывает допустимость; неизвестный путь/producer, QA guard/origin override, QA evidence, log или вложенный APK — BLOCKED/FAIL до подписи. Манифест нельзя создавать или утверждать по signed APK. Он имеет вид `{"archives":{"":{path: sha_or_dir,...},"assets/app.zip":{...}, ...},"signature_entries":[]}`. Для каждого обычного файла, включая байты каждого вложенного контейнера, хранится SHA-256; для директории — `"dir"`. Ключ `""` обозначает внешний APK, `!` разделяет уровни. Явно объявить все разрешённые контейнеры, включая наблюдавшиеся `assets/app.zip`, `assets/sitepackages.zip`, `assets/stdlib.zip`, `assets/extract.zip` при их фактическом наличии. Подпись v2/v3 не должна добавлять ZIP members. Для app.zip сопоставить все пути/байты с `python-app` и исходниками, включая сравнение code objects с нормализованными именами путей без исполнения bytecode; для CA сверить обе DER-копии. Для stdlib/sitepackages/extract сверить outputs с wheel/runtime staging, а для DEX/resources/JNI/Flutter — inputs packageRelease и outputs соответствующих upstream задач. Сохранить конкретный producer и его входы, hash каждого результата и утверждение; генерируемым внутри packaging записям назначить точный путь и производителя. Заранее воспроизводить байты второй компиляцией не требуется: для подписи используется именно принятый aligned input.

**Порядок построения R02 для каждого N/V.** Основа — [сохранённый follow-up](P8_RELEASE_BLOCKERS_FOLLOWUP.md), без нового исследования. Для AGP 8.13.2 и одного arm64 APK без splits применить следующий алгоритм; исторические 585/585 относятся только к сохранённому APK и не являются ожидаемым числом записей нового run.

1. В проверенном generated build установить небольшой observer для `:app:packageRelease` release variant. После upstream задач, до упаковки, записать `run_id`, versionCode, SHA AGP/Builder/Zipflinger, ID задачи, выбранный ABI и конкретные именованные входы с canonical root/path, типом, SHA и producer; сохранить копии входов и хеши повторно после packaging. Выбрать единственный фактический resource archive по AGP metadata и APK по `SingleArtifact.APK`/`BuiltArtifactsLoader` либо проверенному `output-metadata.json`; сверить единственный Flutter output, отсутствие splits и incremental reuse. Непонятное свойство классифицировать, а не игнорировать; общий `task.inputs.files` не заменяет именованные входы. Если observer не определил реальный выбор, BLOCKED до отдельного решения; не угадывать по одинаковым SHA.
2. Отдельный collector/verifier, не читая APK, строит ожидаемую карту из сохранённых producer inputs того же run и закреплённых правил AGP: члены финального выбранного `.ap_` и Java resources JAR с точными именами/фильтрацией, assets с `assets/`, stripped JNI с `lib/arm64-v8a/`, единственный DEX как `classes.dex`; app metadata → `META-INF/com/android/build/gradle/app-metadata.properties`, version-control info → `META-INF/version-control-info.textproto`, ART → `assets/dexopt/baseline.prof` и `baseline.profm`, runtime SDK table → `assets/RuntimeEnabledSdkTable.xml` только при активном входе. Для нескольких DEX применить закреплённое правило чистого `DexIncrementalRenameManager` для NEW входов; неразрешимая коллизия или неизвестное переименование — BLOCKED. На каждый ключ сохранить `(archive chain, точное canonical имя, тип, SHA несжатого содержимого, producer ID, путь/member и SHA source receipt)`. Проверять и SHA каждого контейнера; дубликаты назначения, опасные пути, ссылки, неизвестные форматы или необъяснённые преобразования не утверждать.
3. До `packageApp` сохранить `SERIOUS_PYTHON_APP` этого run. Сверить все пути staging с approved продуктовым snapshot и правилами `serious_python`, в том числе `.py`/`.pyc` через нормализованные code objects без исполнения; сравнить обе CA DER, запретить QA guard, origin override и QA файлы. Сверить каждый член `app.zip` со staging; sitepackages/extract/stdlib — с wheel/runtime staging этого run с учётом зафиксированных для версии преобразований `.soref`, переноса `.so`, пустых `__init__.py`, `_sp_bootstrap.py`, allowlist extract и `sysconfigdata`. Flutter assets сверять с Flutter output и merge. Не утверждать произвольный файл только по наличию в промежуточном дереве.
4. Независимо сравнить ожидаемые и фактические множества имён, типы и SHA каждого члена raw APK и вложенных архивов, без лишних и отсутствующих записей; затем проверить aligned и signed по тому же утверждённому manifest. Сохранить `producers.json`, конкретное решение проверяющего, SHA всех producer receipts, `apk-content-N/V.json`, F2 receipt, aligned APK и CA/pin в unsigned attestation и pair-intent. Факт существования записи в APK или `approved=true` не доказывает происхождение. Несовпадение, лишняя запись, QA-логи/компоненты, секрет, вложенный APK или неверный CA — FAIL; неизвестный источник, неподтверждённое преобразование либо неполное наблюдение — BLOCKED.

Такое сопоставление устанавливает соответствие байтов конкретным утверждённым outputs, но при нескольких побайтово одинаковых кандидатах само по себе не доказывает, какой файл packaging прочитал первым. Javaagent или trace ZIP writer не добавлять заранее: если простой алгоритм не покрывает фактический output, остановиться и вынести отдельное решение до подписи. Проверка не расширяет ограниченную гарантию F2.

В `verify` после проверки подписанта и `verify_archive` вызвать `verify_composition(apk, content_manifest, content_manifest_sha)`; добавить эти обязательные параметры CLI и передать утверждённые путь/SHA из sealed intent для N и V во все positive/negative verifier и R03/R04, включая final без CAND. Подписывать intent только после утверждения обоих списков. Добавить в receipt SHA APK, `app.zip`, composition manifest и его versionCode, приложить R02 к R03 и повторному verifier R04.

```python
def verify_composition(apk, manifest_path, manifest_sha):
    import hashlib, io, json, re, stat, zipfile
    from pathlib import PurePosixPath
    raw = Path(manifest_path).read_bytes()
    require(hashlib.sha256(raw).hexdigest() == manifest_sha, "content manifest SHA")
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, "duplicate manifest key")
            result[key] = value
        return result
    spec = json.loads(raw, object_pairs_hook=unique_pairs)
    require(set(spec) == {"archives", "signature_entries"} and spec["signature_entries"] == [], "signature entries")
    archives = spec["archives"]
    require("" in archives and "assets/app.zip" in archives, "content manifest")
    visited = set()
    def walk(z, chain):
        require(chain in archives and chain not in visited, "undeclared archive")
        visited.add(chain)
        wanted = archives[chain]
        entries = z.infolist()
        require(len(entries) == len(wanted), "archive member count")
        seen = set()
        for entry in entries:
            name = entry.filename
            path = PurePosixPath(name)
            require(name == entry.orig_filename and name not in seen and name in wanted
                    and not name.startswith("/") and "\\" not in name
                    and all(x not in ("", ".", "..") for x in name.rstrip("/").split("/")), "archive path")
            seen.add(name)
            mode = (entry.external_attr >> 16) & 0xffff
            require(not stat.S_ISLNK(mode) and (not mode or stat.S_IFMT(mode) in (0, stat.S_IFREG, stat.S_IFDIR)), "archive type")
            expected = wanted[name]
            if entry.is_dir():
                require(stat.S_IFMT(mode) in (0, stat.S_IFDIR) and expected == "dir"
                        and entry.file_size == 0, "archive directory")
                continue
            require(stat.S_IFMT(mode) in (0, stat.S_IFREG), "archive file type")
            data = z.read(entry)
            child = name if not chain else chain + "!" + name
            looks_archive = name.lower().endswith((".zip", ".apk", ".jar")) or data.startswith((b"PK\x03\x04", b"PK\x05\x06"))
            require(isinstance(expected, str) and re.fullmatch(r"[a-f0-9]{64}", expected)
                    and hashlib.sha256(data).hexdigest() == expected, "content SHA")
            if child in archives:
                require(looks_archive, "container manifest")
                with zipfile.ZipFile(io.BytesIO(data)) as nested:
                    walk(nested, child)
            else:
                require(not looks_archive, "undeclared archive")
        require(seen == set(wanted), "archive member set")
    with zipfile.ZipFile(apk) as archive:
        require(sum(x.filename == "assets/app.zip" for x in archive.infolist()) == 1, "app zip count")
        walk(archive, "")
    require(visited == set(archives), "unvisited archive")

```

Функция вызывается после ограниченного `verify_archive`, поэтому действуют общие лимиты и аудит секретов; ошибки JSON/ZIP/CRC преобразовать в фиксированный `BadRelease`. До release предусмотрены негативы: обычный `run.fake/device.log`, вложенный `old.apk`, дополнительная внешняя запись, symlink и дубликат `assets/app.zip`; любой результат кроме отказа блокирует R02. **Матрица R02:** PASS только после проверки полного состава N и N+1, обоих CA, подписи, ABI и отсутствия QA; сохранить три SHA. **План P8.6-01 и checklist P8.6-01:** те же условия и негативы; **R03:** устанавливать только эти APK; **R04:** повторить тот же verifier для N+1 из CAND или `final`. QA APK остаются приватными evidence.


## 2. Доказательство восстановления private key и разные отрицательные исходы

**План.** В P8.6-01 вставить общий пролог §3; после исходного main TLS gate создать проверенный `PRIVATE_DIR`. Историю ключа и публичный pin выбрать до unsigned сборок; восстановление PKCS12, CSR и ввод пароля выполнять на host только после приёмки обеих unsigned сборок и до первой подписи. В абзаце `«keytool спрашивает пароль через TTY»` заменить прежнюю процедуру восстановления, ограниченную экспортом, всем блоком ниже. `BACKUP_KEYSTORE_SHA256` — записанный владельцем SHA исходного PKCS12. `PIN` уже абсолютный путь из пролога. Оператор восстанавливает копию под указанным отдельным приватным путём и устанавливает 0600 до продолжения. Публичный pin привязывается к утверждённой истории ключа до сборки. CSR, DER, PKCS12 и пароли остаются в приватной области.

```bash
check_toolchain || exit 2
private_dir "$PRIVATE_DIR" || exit 2
[[ "${PRIVATE_DIR%/*}" == "$P8" && "${PRIVATE_DIR##*/}" == release.* ]] || exit 2
( : </dev/tty >/dev/tty ) 2>/dev/null || exit 2
RESTORE_DIR=$(mktemp -d "$PRIVATE_DIR/restore-key.XXXXXX") || exit 2
private_dir "$RESTORE_DIR" || exit 2
RESTORED_KEYSTORE="$RESTORE_DIR/restored.p12"
printf 'Restore approved backup to %s, chmod 600, then press Enter.\n' "$RESTORED_KEYSTORE" >/dev/tty
IFS= read -r _ </dev/tty || exit 2
[[ -f "$RESTORED_KEYSTORE" && ! -L "$RESTORED_KEYSTORE" ]] || exit 2
file_owner=$(stat -f %u -- "$RESTORED_KEYSTORE") || exit 2
file_mode=$(stat -f %Lp -- "$RESTORED_KEYSTORE") || exit 2
[[ "$file_owner" == "$EUID" && "$file_mode" == 600 ]] || exit 2
[[ "${BACKUP_KEYSTORE_SHA256:-}" =~ ^[0-9a-f]{64}$ ]] || exit 2
owner_pin=$(read_sha "$PIN") || exit 2
restored_sha=$(sha_file "$RESTORED_KEYSTORE") || exit 2
[[ "$restored_sha" == "$BACKUP_KEYSTORE_SHA256" ]] || exit 1
"$JAVA_HOME/bin/keytool" -exportcert -storetype PKCS12 \
  -keystore "$RESTORED_KEYSTORE" -alias aiinterview-release \
  -file "$RESTORE_DIR/restored-signer.der" </dev/tty || exit 1
restored_pin=$(sha_file "$RESTORE_DIR/restored-signer.der") || exit 1
[[ "$restored_pin" == "$owner_pin" ]] || exit 1
"$JAVA_HOME/bin/keytool" -certreq -storetype PKCS12 \
  -keystore "$RESTORED_KEYSTORE" -alias aiinterview-release \
  -file "$RESTORE_DIR/restore.csr" </dev/tty || exit 1
openssl req -in "$RESTORE_DIR/restore.csr" -noout -verify \
  >"$RESTORE_DIR/restore-csr-verify.log" 2>&1 || exit 1
grep -Eq '(^|[[:space:]])verify OK$' "$RESTORE_DIR/restore-csr-verify.log" || exit 1
openssl req -in "$RESTORE_DIR/restore.csr" -noout -pubkey |
  openssl pkey -pubin -outform DER >"$RESTORE_DIR/csr-spki.der" || exit 1
openssl x509 -in "$RESTORE_DIR/restored-signer.der" -inform DER -noout -pubkey |
  openssl pkey -pubin -outform DER >"$RESTORE_DIR/cert-spki.der" || exit 1
cmp "$RESTORE_DIR/csr-spki.der" "$RESTORE_DIR/cert-spki.der" || exit 1
printf '%s\n' 'PASS restored PKCS12 SHA, owner pin, CSR signature and SPKI'
```

Заменить две проверки подписанта внутри `verify` после `sig = command(...)`, оставив вычисление `digests`.

```python
    require(not re.search(
        r"^Signer #[0-9]+ certificate DN:.*\bCN=Android Debug(?:,|$)",
        sig, flags=re.MULTILINE,
    ), "debug signer")
    digests = re.findall(r"^Signer #[0-9]+ certificate SHA-256 digest: ([0-9a-fA-F]{64})$",
                         sig, flags=re.MULTILINE)
    require(len(digests) == 1 and digests[0].lower() == fingerprint, "signer pin")
    require(re.search(r"^Verified using v[23] scheme.*: true$", sig, re.MULTILINE),
            "APK signing scheme")
```

Заменить `negative()` и два вызова. Перед ними явно выбрать тот же `JAVA_HOME`/`PATH`/`TOOLS` по §3. `NEG` — новый приватный каталог, `debug_apk` — сохранённый P6 APK, `CAND/V/TESTED_SHA` из evidence пары. В R02 сохранить версию JDK и ссылку на запись владельца, результат восстановления, совпадение SHA/pin/CSR/SPKI и оба отрицательных результата. Ошибка инструмента остаётся отдельной диагностикой.

```bash
negative() {
  local apk=$1 fingerprint=$2 output=$3 gate=$4 status=0
  .venv/bin/python scripts/verify-release-apk.py "$TOOLS" "$apk" "$NEG" \
    "$PRIVATE_DIR/ca.crt" "$fingerprint" "$V" --android-manifest "$ANDROID_MANIFEST" --android-manifest-sha256 "$ANDROID_MANIFEST_SHA" \
    --content-manifest "$CONTENT_V" --content-manifest-sha256 "$CONTENT_V_SHA" >"$NEG/$output" 2>&1 || status=$?
  test "$status" = 1 || return 1
  grep -Fxq "FAIL release gate: $gate" "$NEG/$output"
}
cand_sha=$(sha_file "$CAND/aiinterview-release.apk") || exit 1
[[ "$cand_sha" == "$TESTED_SHA" ]] || exit 1
debug_sha=$(sha_file "$debug_apk") || exit 2
printf '%s\n' "$debug_sha" >"$NEG/p6.sha256" || exit 1
actual_pin=$(read_sha "$PIN") || exit 2
case "$actual_pin" in
  0*) wrong="1${actual_pin:1}" ;;
  *) wrong="0${actual_pin:1}" ;;
esac
negative "$CAND/aiinterview-release.apk" "$wrong" wrong-pin.log 'signer pin' || exit 1
negative "$debug_apk" "$actual_pin" debug-signer.log 'debug signer' || exit 1
```

**Матрица.** В R02 заменить фразу `«приватный ключ доступен для будущих обновлений»` на `«SHA восстановленного PKCS12 и pin сверены, CSR подписан восстановленным ключом и проверен, SPKI совпадает; неверный pin кандидата даёт exit 1 / signer pin, P6 debug APK даёт exit 1 / debug signer»`. Для отсутствующей подтверждённой копии, pin или JDK — BLOCKED. Несовпадение или ошибочная диагностика — FAIL.

**Чек-лист.** В P8.6-01 заменить `«store и backup ключа»` на `«восстановление копии PKCS12 в приватном пути, SHA/pin, проверенная подпись CSR и совпадение SPKI, версия JDK и ссылка на запись владельца»`, а предложение об отрицательных проверках — на `«Неверный pin N+1 → signer pin, P6 debug → debug signer, оба exit 1 под JDK 17»`.

**Сверка.** Проверенный DER связан с pin и служит публичным эталоном для проверки SPKI. `apksigner` находит Java по PATH при запуске. Наличие восстановимого PKCS12 и истории ключа владелец подтверждает при исполнении. [apksigner](../../experiments/p0/android-sdk/build-tools/36.0.0/apksigner#L90)


## 3. Сборка пары из одного snapshot и возобновление

**План.** Перенести общий Bash-блок ниже в начало P8.6-01 перед выбором или созданием ключа. Применить в `scripts/build-apk` тот же набор путей после определения `ROOT_DIR`, используя абсолютные пути из `ROOT`. Использовать утверждённые SDK/cache, `PYTHON_VERSION=3.12`, `ARCH=arm64-v8a` и Flet 1.1.4. Для release дочернего процесса брать чистое окружение через `env -i` и передавать только перечисленные переменные. Не наследовать Gradle/Java options, Python path, proxy и template overrides. Настройки `C/Q` остаются в оболочке оператора с обычным `HOME`. Существующая последовательность P8 heavy preflight действует.

```bash
set -euo pipefail
umask 077
set +x
ROOT=$(pwd -P)
PREFLIGHT_HOST_HOME=$(cd -P -- "$HOME" && pwd -P) || exit 2
[[ "$PREFLIGHT_HOST_HOME" == "$HOME" && -O "$PREFLIGHT_HOST_HOME" ]] || exit 2
P8="$ROOT/.local/p8"
P0="$ROOT/experiments/p0"
P0_HOME="$P0/home"
JAVA_HOME="$P0/jdk/jdk-17.0.21.1+2/Contents/Home"
ANDROID_HOME="$P0/android-sdk"
ANDROID_SDK_ROOT="$ANDROID_HOME"
FLUTTER="$P0_HOME/flutter/3.47.9"
TOOLS="$ANDROID_HOME/build-tools/36.0.0"
MPY="$ROOT/mobile/.venv/bin/python"
RPY="$ROOT/.venv/bin/python"
FLET="$ROOT/mobile/.venv/bin/flet"
PIN="$P8/signing/cert.sha256"
GRADLE_USER_HOME="$P0/gradle"
PUB_CACHE="$P0/pub-cache"
FLET_CACHE_DIR="$P0/flet-build-cache"
UV_CACHE_DIR="$P0/uv-cache"
SERIOUS_PYTHON_DART_BRIDGE_DIST="$FLET_CACHE_DIR/dart-bridge/v1.11.0"
TEMPLATE_CACHE="$FLET_CACHE_DIR/build-template/v1.1.4/flet-build-template.zip"
PATH="$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$FLUTTER/bin:$PATH"
export JAVA_HOME ANDROID_HOME ANDROID_SDK_ROOT PATH
export GRADLE_USER_HOME PUB_CACHE FLET_CACHE_DIR UV_CACHE_DIR SERIOUS_PYTHON_DART_BRIDGE_DIST

private_dir() {
  local canonical owner mode
  [[ -d "$1" && ! -L "$1" ]] || return 2
  canonical=$(cd -P -- "$1" && pwd -P) || return 2
  owner=$(stat -f %u -- "$1") || return 2
  mode=$(stat -f %Lp -- "$1") || return 2
  [[ "$canonical" == "$1" && "$owner" == "$EUID" && "$mode" == 700 ]] || return 2
}
sha_file() {
  local out
  [[ -f "$1" && ! -L "$1" ]] || return 2
  out=$(shasum -a 256 -- "$1") || return 2
  [[ "${out%% *}" =~ ^[0-9a-f]{64}$ ]] || return 2
  printf '%s\n' "${out%% *}"
}
read_sha() {
  local value
  [[ -f "$1" && ! -L "$1" ]] || return 2
  value=$(cat -- "$1") || return 2
  [[ "$value" =~ ^[0-9a-f]{64}$ ]] || return 2
  printf '%s\n' "$value"
}
candidate_path() {
  private_dir "$P8" || return 2
  [[ "${1%/*}" == "$P8" && "${1##*/}" =~ ^apk-[A-Za-z0-9-]+$ && ! -L "$1" ]] || return 2
}
free_candidate_path() {
  candidate_path "$1" || return 2
  [[ ! -e "$1" && ! -L "$1" ]] || return 2
}
check_toolchain() {
  local tool selected_java
  for tool in "$JAVA_HOME/bin/java" "$JAVA_HOME/bin/keytool" "$FLUTTER/bin/flutter" \
      "$FLUTTER/bin/dart" "$TOOLS/apksigner" "$TOOLS/aapt" "$TOOLS/zipalign" "$MPY" "$RPY" "$FLET"; do
    [[ -x "$tool" ]] || return 2
  done
  selected_java=$(command -v java) || return 2
  [[ "$selected_java" == "$JAVA_HOME/bin/java" ]] || return 2
  [[ -f "$ANDROID_HOME/platforms/android-36/android.jar" &&
     -f "$ANDROID_HOME/ndk/28.2.13676358/source.properties" &&
     -d "$SERIOUS_PYTHON_DART_BRIDGE_DIST" && -s "$TEMPLATE_CACHE" ]] || return 2
  "$JAVA_HOME/bin/java" -version 2>&1 |
    awk 'NR==1 {ok=($0 ~ /version "17[."]/) } END {exit !ok}' || return 2
  HOME="$P0_HOME" "$MPY" -E - "$FLUTTER" "$ANDROID_HOME" <<'PYTOOLS' || return 2
import json
import sys
from importlib.metadata import version
from pathlib import Path
import flet.version
from flet_cli.utils.android_sdk import AndroidSDK
from flet_cli.utils.flutter import get_flutter_dir

def guard(condition, label):
    if not condition:
        raise SystemExit(f"BLOCKED toolchain: {label}")

guard(sys.version_info[:2] == (3, 12), "Python")
guard(version("flet") == version("flet-cli") == "1.1.4", "Flet")
guard(flet.version.flutter_version == "3.47.9", "Flutter requirement")
flutter, sdk = map(Path, sys.argv[1:])
guard(Path(get_flutter_dir(flet.version.flutter_version)).resolve() == flutter.resolve(), "Flutter path")
sdk_home = AndroidSDK.android_home_dir()
guard(sdk_home is not None and sdk_home.resolve() == sdk.resolve(), "SDK path")
guard(AndroidSDK.has_minimal_packages_installed(), "SDK packages")
cache = json.loads((flutter / "bin/cache/flutter.version.json").read_text())
guard(cache["frameworkVersion"] == "3.47.9" and cache["dartSdkVersion"] == "3.13.7", "Flutter/Dart")
PYTOOLS
  HOME="$P0_HOME" "$FLUTTER/bin/flutter" --version --no-version-check --suppress-analytics |
    awk 'NR==1 {ok=($1=="Flutter" && $2=="3.47.9")} END{exit !ok}' || return 2
}
private_dir "$ROOT/.local" || exit 2
private_dir "$P8" || exit 2
check_toolchain || exit 2
```

> Для свежей пары после основного TLS gate создать `PRIVATE_DIR=$(mktemp -d "$P8/release.XXXXXX") || exit 2`, проверить `private_dir "$PRIVATE_DIR" || exit 2` и скопировать принятый снимок CA из gate в `$PRIVATE_DIR/ca.crt`. При resume взять тот же канонический каталог из протокола, проверить owner/0700 и согласованность записи. Внешний Bash сохраняет `ROOT/P8/P0/PRIVATE_DIR`, пути инструментов и обе функции `der_sha/tls_gate` из §4. Подтвердить историю выдачи и max versionCode у владельца до обоих builds. Закрепить input baseline после release-допуска этапа 4. Включить принятые продуктовые изменения, исключить QA-only transport guard и harness. Если исторические продуктовые входы пока не перенесены в дерево, snapshot BLOCKED до их согласованного применения и сверки.

**Замена `«Два build»` в P8.6-01.** Fresh начинает новую пару в приватном `PRIVATE_DIR` с двумя свободными каноническими выходами. Resume читает N/V, max issued, BASE, первый допустимый CAND и SHA исходного intent из журнала R01. Дополнительный V допускается только после доказанного отказа предыдущего, принятого N и отсутствия принятого V. При согласованной CA-ротации синхронизировать публичные копии до snapshot и использовать строгий `der_sha`.

```bash
: "${MAX_ISSUED:?owner history required}" "${N:?base version required}" "${MODE:?fresh or resume-v}"
[[ "$MAX_ISSUED" =~ ^(0|[1-9][0-9]{0,9})$ && "$N" =~ ^[1-9][0-9]{0,9}$ ]] || exit 2
(( MAX_ISSUED < N && N < 2100000000 )) || exit 2
V=$((N + 1))
private_dir "$PRIVATE_DIR" || exit 2
[[ "${PRIVATE_DIR%/*}" == "$P8" && "${PRIVATE_DIR##*/}" == release.* ]] || exit 2
BASE="$P8/apk-base-$N"
FIRST_CAND="$P8/apk-candidate-$V"
case "$MODE" in
  fresh)
    free_candidate_path "$BASE" && free_candidate_path "$FIRST_CAND" || exit 2
    ;;
  resume-v)
    candidate_path "$BASE" && private_dir "$BASE" || exit 2
    ;;
  *) exit 2 ;;
esac
pin=$(read_sha "$PIN") || exit 2
PAIR_PIN="$pin"
ca_sha=$(der_sha "$PRIVATE_DIR/ca.crt") || exit 1
current_ca=$(der_sha "$ROOT/.local/tls/ca.crt") || exit 1
[[ "$ca_sha" == "$current_ca" ]] || exit 1
```

> При утверждённом изменении CA проверить оба родительских каталога `"$ROOT/mobile/aiinterview" "$ROOT/mobile/assets"` и существующие цели `ca.crt` на отсутствие symlink. Для каждого родителя `canonical=$(cd -P -- "$dir" && pwd -P) || exit 2` должен совпасть с исходным путём. После проверки обеих целей выполнить `install -m 644 "$PRIVATE_DIR/ca.crt" "$dir/ca.crt" || exit 1` и подтвердить DER обеих копий. Сборка больше не пишет CA в дерево.

Следующий блок добавить в P8.6-01 для подготовки snapshot. Сохранить как предлагаемый `scripts/p8-release-inputs.py` в будущем implementation, а не создавать на стадии плана. Дополнительные фактические Flet inputs добавлять в общий список до утверждения манифеста после сверки pyproject и встроенных правил упаковки. `verify` проверяет полный свежий рабочий контекст, `verify-built` сравнивает копию после сборки и допускает только top-level `build` как генерируемый каталог. Не допускать symlink и нестандартные типы в зафиксированных входах.

```python
import hashlib
import json
import shutil
import stat
import sys
from pathlib import Path

FILES = {"main.py", "pyproject.toml", "uv.lock"}
DIRS = {"aiinterview", "assets"}


def inventory(root, selected=False, built=False):
    if not root.is_dir() or root.is_symlink() or root.resolve() != root:
        raise ValueError("invalid input directory")
    entries = {p.name: p for p in root.iterdir()}
    included = FILES | DIRS
    if not included <= entries.keys():
        raise ValueError("missing release input")
    if not selected and set(entries) - included - ({"build"} if built else set()):
        raise ValueError("unexpected context entry")

    def record(path):
        kind = path.lstat().st_mode
        rel = path.relative_to(root).as_posix()
        if stat.S_ISDIR(kind):
            yield (rel, "dir")
            for child in sorted(path.iterdir()):
                child_kind = child.lstat().st_mode
                if stat.S_ISLNK(child_kind):
                    raise ValueError("symlink input")
                if selected and (child.name == "__pycache__" or child.suffix == ".pyc"):
                    continue
                yield from record(child)
        elif stat.S_ISREG(kind) and path.suffix != ".pyc":
            yield (rel, hashlib.sha256(path.read_bytes()).hexdigest())
        else:
            raise ValueError("unsupported context input")

    for name in sorted(included):
        p = entries[name]
        if (name in DIRS) != p.is_dir():
            raise ValueError("wrong input type")
        yield from record(p)


def manifest(root, **kwargs):
    return json.dumps(list(inventory(root, **kwargs)), indent=2) + "\n"


mode, source_name, manifest_name, *extra = sys.argv[1:]
source = Path(source_name)
evidence = Path(manifest_name)
if mode == "freeze":
    target = Path(extra[0])
    rows = json.loads(manifest(source, selected=True))
    target.mkdir(mode=0o700)
    for name, kind in rows:
        dest = target / name
        if kind == "dir":
            dest.mkdir(mode=0o700)
        else:
            shutil.copyfile(source / name, dest)
    checked = manifest(target)
    if json.loads(checked) != rows or json.loads(manifest(source, selected=True)) != rows:
        raise SystemExit("FAIL snapshot changed during capture")
    with evidence.open("x", encoding="utf-8") as handle:
        handle.write(checked)
elif mode in {"verify", "verify-built"}:
    if manifest(source, built=mode == "verify-built") != evidence.read_text():
        raise SystemExit("FAIL context manifest drift")
else:
    raise SystemExit("BLOCKED snapshot command")
```

### Фактические входы Android packaging

Host `uv sync --frozen --offline` покрывает venv, а Flet передаёт `project.dependencies` отдельному Android pip в `serious_python`. Диапазон `requests>=2.32` разрешается там. До signing нужен проверенный локальный набор и предпроверка Android packaging без release-пароля. [Flet packaging](../../mobile/.venv/lib/python3.12/site-packages/flet_cli/commands/build_base.py#L2540) · [Android pip](../../experiments/p0/pub-cache/hosted/pub.dev/serious_python-6.1.3/bin/package_command.dart#L369) · [Зависимости приложения](../../mobile/pyproject.toml#L6)

1. Android Python 3.12 arm64-v8a. В приватном `$DEPS/wheelhouse` ровно один одобренный совместимый wheel на distribution. Подготовить `android-constraints.txt` с точными `name==version` всего транзитивного набора, `wheelhouse.json` с точными именами wheel и их SHA-256 и `android-packages.txt` в формате того же нормализованного списка. Проверить имена, версии из `.dist-info/METADATA`, wheel tags для целевого `serious_python` и SHA. Два wheel одного package, sdist, URL/path requirements, недостающий или лишний wheel — BLOCKED до первого signing. Совместимость подтверждает штатный Android pip. Android wheels в host venv не устанавливать.
2. Flutter/Gradle. Выделить для пары закрытый seed `$DEPS`. Включить Pub (git checkout Flet, package-cache и extensions), Gradle wrapper/caches и локальный Maven/AGP, Flet/serious_python Python runtimes и dart-bridge, Flutter/SDK/toolchain, которыми действительно пользуется Flet. Зафиксировать SHA содержимого seed cache и выбранных версий/инструментов. Держать seed нетронутым, для unsigned probe, N и V давать свежие рабочие копии seed-cache. Не копировать старый `build/flutter`. Подготовить и одобрить `pubspec.lock`, нормализованный список фактически разрешённых Pub packages с SHA их source roots и Gradle release graph (component ID/version, artifact name и SHA). Сохранить метаданные Gradle plugin/buildscript classpath, wrapper, AGP и SDK. При наличии symlink в кэше учесть ссылку и содержимое канонической цели. Цель вне зафиксированных корней — BLOCKED. Runtime cache, daemon, locks жить отдельно от манифеста артефактов и не расширять утверждённый набор.
3. Offline интерфейс. Через release launcher в `flet_cli.commands.build.Command.run_flutter` после рендера и регистрации extensions выполнить `flutter pub get --offline --enforce-lockfile`; штатный `flet build apk` запускает Flutter с `--flutter-build-args=--no-pub`. Private `GRADLE_USER_HOME/init.d/p8-offline.gradle` устанавливает `gradle.startParameter.offline = true` до settings. Wrapper берётся из утверждённого локального ZIP; Python использует только wheelhouse с `PIP_NO_INDEX=1`. Процесс стартует с `env -i` и явным allowlist §F2. Отключить сетевые интерфейсы Mac на время сборок вручную, зафиксировать состояние до и после; не считать это запретом локального IPC или доказательством отсутствия произвольных соединений. Если offline-режим цепочки или утверждённые inputs недоступны, BLOCKED до signing. Heavy preflight и TLS выполняются до offline-окна.

На Mac установить `DEPS="$PRIVATE_DIR/deps"`, `SEED_ROOTS="$DEPS/seed-roots.json"`; пять логических корней `pub`, `gradle`, `flet`, `uv`, `wheelhouse` указывают на утверждённые канонические seed-каталоги под `$DEPS`. Проверить владельца, private parent, пути и inventory; для каждого запуска `prepare_packaging_env` делает собственную копию. `P8_RO_GRADLE_INPUT` указывает на отдельную неизменяемую копию approved Gradle `modules-2`, проверяемую до и после по полному inventory; запрет записи правами владельца является защитой от случайных изменений, а не барьером против сборочного процесса. Единственный источник wheel set — `wheelhouse.json`, `PIP_FIND_LINKS` указывает на копию capsule текущего запуска. Несовпадение утверждённого inventory — FAIL, отсутствие исходных данных — BLOCKED.


В release launcher зафиксировать версию Flet и SHA установленных `build.py/build_base.py`. Использовать `"$MPY" -E "$ROOT/scripts/p8-flet-release.py" build apk … --flutter-build-args=--no-pub .`. Единственный режим launcher — `P8_PACKAGING_MODE=unsigned`: он выполняет полную release-упаковку без signing в отдельном свежем work для N или V. Два запуска с разными versionCode являются полноценными probe; после их приёмки Flet и Gradle больше не вызываются.

```python
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
from importlib.metadata import version

from flet.cli import main
from flet_cli.commands.build import Command

normal_build = Command.run_flutter
normal_package = Command.package_python_app
normal_update = Command.update_flutter_dependencies


def offline_pub(command, lock):
    work = Path(command.flutter_dir)
    shutil.copyfile(lock, work / "pubspec.lock")
    result = command.run([command.flutter_exe, "pub", "get", "--offline", "--enforce-lockfile"],
                         cwd=str(work))
    if result.returncode:
        raise SystemExit(2)
    if (work / "pubspec.lock").read_bytes() != lock.read_bytes():
        raise SystemExit("FAIL Flutter lock drift")


def bootstrap_package(command):
    deps = Path(os.environ["P8_RELEASE_DEPS"])
    offline_pub(command, deps / "approved" / "bootstrap-pubspec.lock")
    return normal_package(command)


def portable_extensions(command):
    root = Path(command.flutter_packages_dir).resolve(strict=True)
    for name, value in command.flutter_dependencies.items():
        if isinstance(value, dict) and "path" in value:
            path = Path(value["path"]).resolve(strict=True)
            if name in {"", ".", ".."} or Path(name).name != name or path != root / name or not path.is_dir():
                raise SystemExit("FAIL Flutter extension path")
            value["path"] = "../flutter-packages/" + name
    return normal_update(command)


def release_flutter(command):
    if version("flet") != "1.1.4" or command.target_platform != "apk":
        raise SystemExit(2)
    mode = os.environ.get("P8_PACKAGING_MODE")
    if mode != "unsigned":
        raise SystemExit(2)
    if any(k.startswith("FLET_ANDROID_SIGNING_") for k in os.environ):
        raise SystemExit("BLOCKED signing environment in unsigned build")
    work = Path(command.flutter_dir)
    deps = Path(os.environ["P8_RELEASE_DEPS"])
    capture = Path(os.environ["P8_DEPS_CAPTURE"])
    offline_pub(command, deps / "approved" / "pubspec.lock")
    shutil.copyfile(work / "pubspec.lock", capture / "pubspec.lock")
    resolved = subprocess.run([os.environ["P8_RPY"], "-E", os.environ["P8_DEPS_CHECK"], "capture",
                               str(command.build_dir), str(capture), str(deps)], check=False)
    if resolved.returncode:
        raise SystemExit(resolved.returncode)
    native_env = command._serious_python_build_env()
    if (native_env.get("SERIOUS_PYTHON_VERSION") != "3.12"
            or not Path(native_env.get("SERIOUS_PYTHON_APP", "")).is_dir()
            or not Path(native_env.get("SERIOUS_PYTHON_SITE_PACKAGES", "")).is_dir()):
        raise SystemExit("BLOCKED native packaging env")
    gradle_app = work / "android" / "app" / "build.gradle.kts"
    before = gradle_app.read_bytes()
    if hashlib.sha256(before).hexdigest() != (deps / "approved" / "generated-app.sha256").read_text().strip():
        raise SystemExit("FAIL generated Gradle template drift")
    old = b'signingConfig = signingConfigs.getByName("debug")'
    if before.count(old) != 1 or b'signingConfig = signingConfigs.getByName("release")' in before:
        raise SystemExit("BLOCKED unexpected signing configuration")
    patched = before.replace(old, b'signingConfig = null', 1)
    gradle_app.write_bytes(patched)
    (capture / "signing-patch.sha256").write_text(hashlib.sha256(patched).hexdigest() + "\n")
    config = command.run([command.flutter_exe, "build", "apk", "--config-only", "--no-pub"],
                         cwd=str(work), env=native_env)
    if config.returncode or gradle_app.read_bytes() != patched:
        raise SystemExit("BLOCKED config-only or unsigned patch drift")
    verification = deps / "approved" / "verification-metadata.xml"
    expected_verification = (deps / "approved" / "verification-metadata.sha256").read_text().strip()
    checked = subprocess.run([os.environ["P8_RPY"], "-E", os.environ["P8_VERIFY_XML"],
                              str(verification), expected_verification], check=False)
    if checked.returncode:
        raise SystemExit("BLOCKED verification metadata")
    verification_copy = work / "android" / "gradle" / "verification-metadata.xml"
    shutil.copyfile(verification, verification_copy)
    if verification_copy.read_bytes() != verification.read_bytes():
        raise SystemExit("FAIL verification metadata copy")
    wrapper = work / "android" / "gradlew"
    wrapper_sha = hashlib.sha256(wrapper.read_bytes()).hexdigest()
    if wrapper_sha != (deps / "approved" / "gradlew.sha256").read_text().strip():
        raise SystemExit("FAIL Gradle wrapper drift")
    # Та же штатная Flutter assembleRelease, полный APK; p8ResolveRelease
    # подключён к assembleRelease init-скриптом. Никакого signing env.
    return normal_build(command)


Command.package_python_app = bootstrap_package
Command.update_flutter_dependencies = portable_extensions
Command.run_flutter = release_flutter
main()
```

Bootstrap lock подготавливается для первичного `pubspec.yaml`. Финальный lock содержит переносимые пути только к текущим расширениям, с сохранением Git commit. До подписи выполнить два полных unsigned выпуска N и V из разных свежих work-каталогов, сопоставить входные manifests и wrapper SHA, проверить producer evidence и принять каждый результат отдельно. Ссылка на sibling build или QA dependency даёт FAIL.

Для unsigned N и V вызвать `prepare_packaging_env(work, receipt)` в отдельных свежих приватных каталогах до Flet launcher; seed inventory сверяется с approved, Gradle store проверяется до/после, `GRADLE_USER_HOME` пуст. Установить `PUB_CACHE`, `FLET_CACHE_DIR`, `UV_CACHE_DIR` и `SERIOUS_PYTHON_DART_BRIDGE_DIST` на копии текущего запуска, `GRADLE_RO_DEP_CACHE` на отдельную копию store. Код launcher и env allowlist включить в intent; сетевой isolation launcher и policy не требуются. В wheelhouse сравнить точное множество имён с approved manifest и запретить два wheel одной distribution даже одинаковой версии. Все вызовы verifier получают `--android-manifest PATH --android-manifest-sha256 SHA` из sealed intent, включая final без CAND.

Ниже приведена реализация `scripts/p8-prepare-capsule.py`. Файлы `seed-roots.json`, `seed.sha256`, `seed-inventory.json`, `wheelhouse.json` и их SHA включаются в `TOOL_INPUT_LIST` и sealed intent. `wheelhouse.json` содержит точное отображение имени wheel на SHA-256. `seed-inventory.json` хранит полный список по логическим корням `pub`, `gradle`, `flet`, `uv`, `wheelhouse`, полученный в закрытом подготовительном окне и утверждённый вместе с capsule. Все root являются непересекающимися каноническими директориями. Отказ чтения каталога, нестандартный файл, внешний symlink, различие содержимого или лишний wheel завершают подготовку до подписи. Абсолютные ссылки на исходный seed не переносятся в рабочие копии: такая ссылка обнаруживается при повторном inventory и блокирует выпуск. Установленный `packaging` зафиксировать в host toolchain и в intent.

```python
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import zipfile
from email.parser import BytesParser

from packaging.utils import canonicalize_name, parse_wheel_filename

NAMES = ('pub', 'gradle', 'flet', 'uv', 'wheelhouse')

def fail(message):
    raise ValueError(message)

def read_manifest(path):
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict): fail('manifest')
    return value

def inventory(root):
    entries = []
    def walk(directory):
        with os.scandir(directory) as scan:
            children = sorted(scan, key=lambda e: e.name)
        for entry in children:
            path = Path(entry.path)
            rel = path.relative_to(root).as_posix()
            info = entry.stat(follow_symlinks=False)
            if stat.S_ISLNK(info.st_mode):
                target = path.resolve(strict=True)
                if not target.is_relative_to(root): fail('external symlink')
                entries.append([rel, 'link', target.relative_to(root).as_posix()])
            elif stat.S_ISDIR(info.st_mode):
                entries.append([rel, 'dir', stat.S_IMODE(info.st_mode)])
                walk(path)
            elif stat.S_ISREG(info.st_mode):
                with path.open('rb') as stream:
                    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                entries.append([rel, 'file', stat.S_IMODE(info.st_mode), digest])
            else: fail('special file')
    walk(root)
    return entries

def wheelhouse(root, approved):
    actual = {}
    distributions = {}
    for path in sorted(root.iterdir()):
        if path.is_symlink() or not path.is_file() or path.suffix != '.whl': fail('wheelhouse entry')
        name, version, _, tags = parse_wheel_filename(path.name)
        name = canonicalize_name(name)
        if name in distributions: fail('duplicate distribution')
        with zipfile.ZipFile(path) as archive:
            metadata = [n for n in archive.namelist() if n.count('/') == 1 and n.endswith('.dist-info/METADATA')]
            if len(metadata) != 1: fail('wheel metadata')
            msg = BytesParser().parsebytes(archive.read(metadata[0]), headersonly=True)
            if canonicalize_name(msg.get('Name', '')) != name or msg.get('Version') != str(version): fail('wheel identity')
        actual[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        distributions[name] = str(version)
    if not actual or actual != approved: fail('wheel set or SHA')
    return distributions

def main():
    roots_file, manifests_file, wheels_file, target_arg = sys.argv[1:]
    roots = read_manifest(Path(roots_file))
    expected = read_manifest(Path(manifests_file))
    wheels = read_manifest(Path(wheels_file))
    if set(roots) != set(NAMES) or set(expected) != set(NAMES): fail('capsule roots')
    target = Path(target_arg)
    if not target.is_absolute() or target.exists() or target.is_symlink(): fail('destination')
    root_paths = {}
    for name in NAMES:
        src = Path(roots[name])
        if not src.is_absolute() or src.is_symlink() or src.resolve(strict=True) != src or not src.is_dir(): fail('source root')
        root_paths[name] = src
    for a in NAMES:
        for b in NAMES:
            if a != b and root_paths[a].is_relative_to(root_paths[b]): fail('overlapping roots')
    target.mkdir(mode=0o700)
    for name in NAMES:
        src = root_paths[name]
        if inventory(src) != expected[name]: fail('seed drift')
        dst = target / name
        shutil.copytree(src, dst, symlinks=True, copy_function=shutil.copy2)
        if inventory(dst) != expected[name] or inventory(src) != expected[name]: fail('copy drift')
    wheelhouse(target / 'wheelhouse', wheels)
    print('PASS capsule roots and wheelhouse')

if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        print('BLOCKED capsule validation: ' + type(exc).__name__, file=sys.stderr)
        sys.exit(2)
```


Для `scripts/p8-capsule-diff.py` использовать блок ниже. `cache-mutable.json` — утверждённые **точные** пары `[root, relative_path]` для runtime lock/metadata; это не шаблоны и не директории артефактов. Изменяемые файлы ограничены точными именами `*.lock`; появление или удаление каталогов допускается только по отдельному точному пути, их содержимое проверяется отдельно. До probe независимо проверить список и включить его SHA, helper, Gradle init, оба lock, `pub-roots.json`, Android constraints/manifest, verifier, collectors, wrapper, runtime/bridge manifests, launcher и env allowlist в `TOOL_INPUT_LIST`. Корни `wheelhouse`, runtime и bridge не содержат mutable paths. Добавление неизвестного файла или изменение утверждённого артефакта блокирует запуск/приёмку. До signing пройти оба probe и утвердить отчёты; после каждого полного unsigned запуска post-diff хранится в его receipt; signed receipt связывает SHA этой записи с `accepted-*`.

```python
import hashlib, json, os, runpy, sys
from pathlib import Path

mode, capsule_arg, approved_arg, mutable_arg, output_arg = sys.argv[1:]
capsule = Path(capsule_arg)
if mode not in {'pre', 'post'} or not capsule.is_absolute() or capsule.resolve(strict=True) != capsule:
    raise SystemExit(2)
helper = runpy.run_path(str(Path(__file__).with_name('p8-prepare-capsule.py')))
names, inventory = helper['NAMES'], helper['inventory']
expected = json.loads(Path(approved_arg).read_text())
mutable_rows = json.loads(Path(mutable_arg).read_text())
if not isinstance(mutable_rows, list) or any(not isinstance(x, list) or len(x) != 2 for x in mutable_rows):
    raise SystemExit(2)
mutable = {tuple(x) for x in mutable_rows}
if len(mutable) != len(mutable_rows) or any(root not in names or root == 'wheelhouse' or
        not rel or rel.startswith('/') or '..' in Path(rel).parts for root, rel in mutable):
    raise SystemExit(2)
changes = []
for root in names:
    path = capsule / root
    if path.is_symlink() or path.resolve(strict=True) != path:
        raise SystemExit(2)
    old = {row[0]: row for row in expected[root]}
    new = {row[0]: row for row in inventory(path)}
    for rel in sorted(set(old) | set(new)):
        if old.get(rel) != new.get(rel):
            if mode == 'pre' or (root, rel) not in mutable:
                raise SystemExit('FAIL capsule drift')
            # Runtime allowlist не должна разрешать замену артефакта или metadata.
            before, after = old.get(rel), new.get(rel)
            if any(row and row[1] not in ('dir', 'file') for row in (before, after)):
                raise SystemExit('FAIL mutable type')
            if any(row and row[1] == 'file' for row in (before, after)):
                if not Path(rel).name.endswith('.lock') or any(row and row[1] != 'file' for row in (before, after)):
                    raise SystemExit('FAIL mutable artifact or metadata')
            changes.append([root, rel, before, after])
result = {'mode': mode, 'capsule': str(capsule), 'changes': changes,
          'approved_sha': hashlib.sha256(Path(approved_arg).read_bytes()).hexdigest(),
          'mutable_sha': hashlib.sha256(Path(mutable_arg).read_bytes()).hexdigest()}
fd = os.open(output_arg, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
with os.fdopen(fd, 'w') as stream:
    json.dump(result, stream, sort_keys=True)
```

Gradle artifact evidence содержит нормализованный путь внутри `GRADLE_RO_DEP_CACHE/modules-2` и SHA; зафиксированный collector-ом внешний путь, в том числе с теми же байтами, даёт FAIL. Для transform в scratch сохранить производителя, исходный утверждённый артефакт, команду и SHA, иначе BLOCKED. Graph и XML не являются полным списком открытий settings; проверки F2 подтверждают заявленные входы и их целостность, но не исключают неучтённые чтения и IPC хоста.


### F2: контролируемые входы на доверенном Mac — изменённый критерий MVP

Владелец запросом P8.6-01 выбрал для плана меньшую гарантию; остаточный риск файлов и IPC хоста должен быть явно указан в release evidence. Прежний критерий полной изоляции всего дерева процессов **не выполнен и не объявляется выполненным**. Ни `env -i`, offline флаги, отключение сети, контроль SHA, ни права каталогов не препятствуют произвольному коду читать доступные файлы или общаться с локальными процессами через Unix sockets, Mach/XPC и loopback. Нельзя утверждать полноту фактических открытий или гарантированное отсутствие доступа к signing key, AVD и данным хоста. Mac, ОС, пользователь, инструментальная цепочка и процессы хоста входят в доверенную базу. Любое требование полной изоляции или запрета локального IPC потребует отдельного решения и другого механизма; VM/Swift launcher в этой редакции не разрабатываются.

1. До bootstrap утвердить snapshot продукта и manifest происхождения `source/repository, координаты/вариант, файл, SHA, основание доверия` для marker/implementation POM, transitive `.module`/POM/JAR/AAR, BOM, Flutter engine и SDK/compiler. Changing/SNAPSHOT только как явно выбранный замороженный набор metadata и payload с происхождением; старый общий cache сам по себе не является доверенным источником. Закрепить версии и SHA JDK 17, Gradle 9.3.1, Flutter/Dart, SDK/NDK, template, исходники included Flutter build, оба Pub lock, Python runtime/bridge, wheels, wrapper, init, XML, scripts и правила R02. Неизвестный либо неподтверждённый вход — BLOCKED.
2. Создать под `PRIVATE_DIR` два отдельных новых work и receipt для N и V, последовательно под существующим pair lock; каждый получает свежий snapshot и копии утверждённых seed. Проверить канонические пути, владельца, symlink и inventory до запуска. Исключить старые project `.gradle`, build outputs, transforms, build/configuration cache, daemon, `init.d`, `gradle.properties`, Maven local, inherited JVM agents, credentials и QA staging. Выделить для каждой сборки отдельные `HOME`, `TMPDIR`, `GRADLE_USER_HOME`, Pub/Flet/uv cache и writable scratch; установить `umask 077`. Не помещать ключи и пароли в эти каталоги или окружение; существование доступных хостовых файлов не отрицается.
3. До Flet bootstrap запустить из оболочки `env -i` только с утверждёнными абсолютными `PATH`, `HOME`, `TMPDIR`, `JAVA_HOME`, `ANDROID_HOME`, `ANDROID_SDK_ROOT`, локальным Flutter и переменными capsule из §3, минимальными `LANG`/`LC_ALL`, только перечисленными в §3 переменными `P8_PACKAGING_MODE`, `P8_DEPS_CAPTURE`, `P8_RELEASE_DEPS`, `P8_FLUTTER_HOME`, `P8_RPY`, `P8_DEPS_CHECK`, `P8_VERIFY_XML`, `P8_RO_GRADLE_INPUT`, `P8_RUNTIME_MANIFEST`, `PIP_NO_INDEX`, `PIP_FIND_LINKS`, `PIP_CONSTRAINT`, `PIP_CONFIG_FILE` и зафиксированными аргументами Flet. Запретить унаследованные proxy, `PYTHONPATH`, `JAVA_TOOL_OPTIONS`, `GRADLE_OPTS`, credentials и overrides. Закрыть ненужные унаследованные дескрипторы; не считать это запретом нового IPC. Зафиксировать исходное состояние сетевых интерфейсов, отключить внешние интерфейсы на время обоих запусков и восстановить их в cleanup при успехе и ошибке; при прерывании сверить сохранённое состояние и восстановить до продолжения, сохранить подтверждение; Pub `--offline --enforce-lockfile`, Gradle offline/strict, pip `--no-index`/локальный wheelhouse, wrapper из локального ZIP. Если фактическая цепочка пытается получить недостающий ресурс или нарушает офлайн-контракт — BLOCKED; доказанная подмена, неожиданный источник или drift после принятия — FAIL.
4. Выставить `GRADLE_RO_DEP_CACHE` на отдельную проверенную копию store `modules-2`, `GRADLE_USER_HOME` на пустой scratch; сохранить инвентарь до/после и доказательство того, что оба Gradle scope используют этот store. Для wrapper создать пустой work, указать в `distributionUrl` `file:` URL утверждённого ZIP текущей капсулы, проверить `distributionSha256Sum`, ZIP, wrapper JAR/properties и отсутствие старого `.ok`. Свежий `serious_python_android` пишет только в свою копию; generated outputs не считать входными seed. Отключить daemon reuse, build/configuration cache и `--refresh-dependencies`. Нет подтверждения использования нужного store — BLOCKED; невозможность полной атрибуции всех чтений остаётся принятым ограничением, а не PASS полной изоляции.
5. После каждой полной штатной `assembleRelease` сохранить закрытый `f2-receipt.json`: run ID/versionCode, версия macOS и toolchain, SHA snapshot/approved inventory/scripts/env allowlist, канонические roots, время и состояние сетевых интерфейсов, подтверждение offline параметров, SHA seed и копий/store до/после, разрешённый capsule diff, exit, SHA raw APK и ссылки на graph/resolved и producer evidence этого run. Нет обязательного evidence — BLOCKED; изменение утверждённых неизменяемых файлов или неразрешённый diff — FAIL. Не записывать флаг `isolated=true` или неподтверждённое `no_external_reads`.

Heavy preflight и main TLS выполняются до offline-окна и повторяются перед подписью. Обе сборки полные, `signingConfig = null`; Flet/Gradle не запускаются после приёмки aligned APK для подписания. Контролируемая среда без VM ещё не подготовлена и не проверена: F2 исполнения остаётся BLOCKED до независимого статического ревью, реализации и фактического evidence N/V.

### F2: промежуточный независимый gate Gradle 9.3.1

Статически проверенная база: текущий `mobile/build/flutter/android/gradle/wrapper/gradle-wrapper.properties` задаёт `gradle-9.3.1-all.zip`, а `settings.gradle.kts` подключает Flutter build через `includeBuild`, plugin loader `1.0.0`, Android `8.13.2`, Kotlin `2.3.21`. Это QA/generated контекст: release template и его полученный wrapper отдельно сверяются с утверждёнными SHA, иначе BLOCKED. В локальном `gradle-9.3.1/docs/userguide/dependency_verification.html`, разделы **What is dependency verification?** и **Scope of dependency verification**, явно сказано: external settings/project plugins и артефакты included builds входят в общую verification policy корневой сборки; changing dependencies и locally produced artifacts исключены. `ResolutionStrategy.disableDependencyVerification()` может отключать проверку для configuration, а дополнительные HTTP-клиенты плагинов лежат вне Gradle verification. Сам по себе строго проверенный XML не доказывает ни фактический путь, ни отсутствие этих исключений. [Локальный исходник StartParameter](../../experiments/p0/gradle/wrapper/dists/gradle-9.3.1-all/9ot9r568e8zfvvd4mn8rbu1j0/gradle-9.3.1/src/core-api/org/gradle/StartParameter.java#L886) · [Локальная документация](../../experiments/p0/gradle/wrapper/dists/gradle-9.3.1-all/9ot9r568e8zfvvd4mn8rbu1j0/gradle-9.3.1/docs/userguide/dependency_verification.html#sub:verification-metadata) · [Settings](../../mobile/build/flutter/android/settings.gradle.kts)

В качестве **дополнительной защиты, ещё не снимающей F2**, в будущем подготовить независимо проверенный `DEPS/approved/verification-metadata.xml` и включить файл, SHA и проверяющий script в `TOOL_INPUT_LIST` и sealed intent. Для отсутствующего XML или SHA — BLOCKED. `--write-verification-metadata` и `--dependency-verification lenient/off` в probe/N/V запрещены. XML и проверяющий код до запуска рассматриваются вместе с POM/module metadata и содержимым capsule; автоматически созданный Gradle XML сам по себе не утверждается. Этот gate допускает только минимальный формат с отдельным SHA-256 каждого файла без trust-all, wildcard и alternative checksums:

```python
# scripts/p8-check-gradle-verification.py (предлагаемый файл; запуск только в будущей попытке)
import hashlib
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

try:
    filename, expected_sha = sys.argv[1:]
    path = Path(filename)
    if not path.is_absolute() or path.is_symlink() or path.resolve(strict=True) != path:
        raise ValueError('path')
    raw = path.read_bytes()
    if len(raw) > 16 * 1024 * 1024 or b'<!' in raw or not re.fullmatch(r'[0-9a-f]{64}', expected_sha):
        raise ValueError('input')
    if hashlib.sha256(raw).hexdigest() != expected_sha:
        raise ValueError('sha')
    ns = '{https://schema.gradle.org/dependency-verification}'
    root = ET.fromstring(raw)
    if root.tag != ns + 'verification-metadata': raise ValueError('root')
    children = list(root)
    if [x.tag for x in children] != [ns + 'configuration', ns + 'components']:
        raise ValueError('sections')
    config, components = children
    if [(x.tag, (x.text or '').strip(), dict(x.attrib), len(x)) for x in config] != [
        (ns + 'verify-metadata', 'true', {}, 0), (ns + 'verify-signatures', 'false', {}, 0)]:
        raise ValueError('policy')
    seen_components, count = set(), 0
    for component in components:
        if component.tag != ns + 'component' or set(component.attrib) != {'group', 'name', 'version'}:
            raise ValueError('component')
        coord = tuple(component.attrib[k] for k in ('group', 'name', 'version'))
        if any(not x or re.search(r'[\s*?+\[\]()]', x) for x in coord) or 'SNAPSHOT' in coord[2].upper() or coord in seen_components:
            raise ValueError('coordinate')
        seen_components.add(coord)
        seen_files = set()
        for artifact in component:
            if artifact.tag != ns + 'artifact' or set(artifact.attrib) != {'name'}:
                raise ValueError('artifact')
            name = artifact.attrib['name']
            if not name or '/' in name or '\\' in name or name in seen_files:
                raise ValueError('filename')
            seen_files.add(name)
            if len(artifact) != 1 or artifact[0].tag != ns + 'sha256' or len(artifact[0]):
                raise ValueError('hash rule')
            if set(artifact[0].attrib) - {'value', 'origin', 'reason'} or not re.fullmatch(r'[0-9a-f]{64}', artifact[0].get('value', '')):
                raise ValueError('hash')
            count += 1
    if not count: raise ValueError('empty')
    print('PASS verification XML sha256 policy')
except (OSError, ValueError, ET.ParseError):
    sys.exit('BLOCKED verification metadata')
```

Сразу после config-only и до первого Gradle вызова launcher копирует принятый XML в `work/android/gradle/verification-metadata.xml`, проверяет `"$RPY" -E "$ROOT/scripts/p8-check-gradle-verification.py" "$DEPS/approved/verification-metadata.xml" "$VERIFICATION_SHA"` и побайтовый `cmp`. В `p8-offline.gradle` до settings требовать `gradle.startParameter.dependencyVerificationMode.name() == 'STRICT'`, пустой `writeDependencyVerifications` и `gradle.startParameter.offline`; после launcher повторно сравнить XML. Фиксировать SHA XML и wrapper в receipt. Ошибка или предупреждение об отключённой проверке — BLOCKED. Проверять объявленные source/local roots, включая `buildSrc`/`includeBuild`; это не доказывает отсутствия внешних файловых или IPC входов.

**F2 после изменения критерия.** Capsule pre/post, строгий XML и offline подтверждают только изложенные выше проверки; они не устанавливают каждый фактический источник settings и не обеспечивают deny файлов/IPC хоста. Исполнение ожидает реализации и evidence, а не создания VM или доказательства полной изоляции.


Следующая функция применяется для каждого отдельного unsigned work на Mac с заранее утверждённым входным manifest; при подписи она не вызывается. До её вызова создаются и проверяются приватные work и receipt, затем `P8_RO_GRADLE_INPUT` задаётся по §F2.

```bash
prepare_packaging_env() {
  local work=$1 receipt=$2 capsule bridge
  private_dir "$work" || return 2
  private_dir "$receipt" || return 2
  check_deps_seed || return $?
  capsule="$work/capsule"
  "$RPY" -E "$ROOT/scripts/p8-prepare-capsule.py" \
    "$SEED_ROOTS" "$DEPS/seed-inventory.json" \
    "$DEPS/wheelhouse.json" "$capsule" >"$receipt/capsule-check.log" 2>&1 || return 2
  PUB_CACHE="$capsule/pub"
  GRADLE_RO_DEP_CACHE=${P8_RO_GRADLE_INPUT:?verified read-only dependency store required}
  GRADLE_USER_HOME="$work/gradle-home"
  mkdir -m 700 "$GRADLE_USER_HOME" || return 2
  [[ -d "$GRADLE_RO_DEP_CACHE/modules-2" && ! -L "$GRADLE_RO_DEP_CACHE/modules-2" ]] || return 2
  FLET_CACHE_DIR="$capsule/flet"
  UV_CACHE_DIR="$capsule/uv"
  PIP_FIND_LINKS="$capsule/wheelhouse"
  PIP_NO_INDEX=1
  PIP_CONSTRAINT="$DEPS/android-constraints.txt"
  PIP_CONFIG_FILE=/dev/null
  bridge="$FLET_CACHE_DIR/dart-bridge/v1.11.0"
  [[ -d "$bridge" && ! -L "$bridge" ]] || return 2
  SERIOUS_PYTHON_DART_BRIDGE_DIST="$bridge"
  P8_RUNTIME_MANIFEST="$DEPS/approved/python-runtime.json"
  [[ -f "$P8_RUNTIME_MANIFEST" && ! -L "$P8_RUNTIME_MANIFEST" ]] || return 2
  "$RPY" -E "$ROOT/scripts/p8-capsule-diff.py" pre "$capsule" "$DEPS/seed-inventory.json" \
    "$DEPS/approved/cache-mutable.json" "$receipt/capsule-pre.json" || return 2
  printf '%s\n' "$capsule" "$PUB_CACHE" "$GRADLE_USER_HOME" "$FLET_CACHE_DIR" \
    "$UV_CACHE_DIR" "$PIP_FIND_LINKS" "$SERIOUS_PYTHON_DART_BRIDGE_DIST" "$GRADLE_RO_DEP_CACHE" \
    >"$receipt/capsule-paths.txt" || return 2
}
```

В release-прологе `build-apk` заменить присваивания cache из общего пролога §3 на обязательные входы `PUB_CACHE`, `GRADLE_USER_HOME`, `FLET_CACHE_DIR`, `UV_CACHE_DIR` и `SERIOUS_PYTHON_DART_BRIDGE_DIST`. Сверить каждый путь с `capsule-paths.txt` receipt, переданного как `AIINTERVIEW_RELEASE_RECEIPT`, и с каноническим приватным parent. Унаследованные значения P0 не использовать; вместо прежней signed-ветки `build-apk` применять две unsigned сборки на Mac и отдельный `sign_one`. В `TOOL_INPUT_LIST` до seal включить `seed-roots.json`, `seed.sha256`, `seed-inventory.json`, `wheelhouse.json`, `android-constraints.txt`, оба lock, launcher и env allowlist.

На Mac создаётся отдельный свежий work вне product context. Подключить отдельную проверенную копию `GRADLE_RO_DEP_CACHE` и пустой `GRADLE_USER_HOME` по §F2; путь store и pre/post inventory входят в receipt. Передать в Flet проверенные `PIP_NO_INDEX`, `PIP_FIND_LINKS`, `PIP_CONSTRAINT`, `PIP_CONFIG_FILE` и `P8_RUNTIME_MANIFEST` с SHA tar.gz для всех трёх ABI из `python_versions.properties` 3.12.16. SHA локальных bridge сверяется с approved manifest. `SERIOUS_PYTHON_BUILD_DIST` не задавать. Init отключает Download, перед untar сверяет tarball и сохраняет штатные `packageApp`, `splitStdlib_*`, `splitSitePackages_*`, `copyDartBridge_*` и preBuild. Для каждого N/V закрепить `--build-number`, build version, `--arch arm64-v8a`, отсутствие `--split-per-abi`, Flutter args `--release --no-pub --no-android-gradle-daemon`. До исполнения сверить аргументы с `build.py`, проверить argv, wrapper и один output APK. Неизвестная задача, попытка сети или mismatch — BLOCKED/FAIL до подписи.

`P8_DEPS_CHECK capture` — будущий шаг сборки манифеста фактических входов, обязательный для probe/N/V. При реализации перед первым запуском утвердить и захешировать его код как release input. Алгоритм: читать `build/site-packages/arm64-v8a` и `build/flutter/.dart_tool/package_config.json`. В первом извлечь `Name/Version` всех корневых `*.dist-info/METADATA`, нормализовать распределения по PEP 503 и сверить уникальный отсортированный список с `android-packages.txt`. Если текущая cleanup-конфигурация удаляет metadata, сохранять их до cleanup или выбрать опцию сохранения для обоих профилей с подтверждением на установленном Flet до подписи. Во втором разрешить `rootUri` относительного к package_config URI, проверить канонический каталог каждого package и записать SHA дерева по относительному пути, типу и содержимому. Нормализовать корни work/SDK/Pub cache и сравнить со списком approved после freeze. Из lock отдельно сохранить versions и git commits. Незнакомый root, package или SHA — FAIL. После сборки verifier читает метаданные из фактического `assets/sitepackages.zip` и сверяет с тем же точным списком; отсутствие zip/метаданных после принятого probe — FAIL. Python ZIP audit из §1 сохраняется. Будущие проверки: удалённый wheel, подмена пакета и разные resolved manifests N/V останавливают выпуск.

Формат approved `pub-roots.json` — словарь имён пакетов и канонических URI относительно одного из корней `work/SDK/Pub`. Подготовить его из проверенного package_config в контрольном окне и закрепить до pair intent. Следующий collector демонстрирует одно проходящее правило для обоих профилей; подпись не запускается без принятого локального набора.

```python
import hashlib
import json
import os
from email.parser import BytesParser
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urljoin, urlsplit


def distributions(raw_metadata):
    seen = {}
    for data in raw_metadata:
        metadata = BytesParser().parsebytes(data, headersonly=True)
        name, version = metadata["Name"], metadata["Version"]
        if not name or not version:
            raise SystemExit("FAIL APK distribution metadata")
        key = re.sub(r"[-_.]+", "-", name).lower()
        if key in seen:
            raise SystemExit("FAIL duplicate Android distribution")
        seen[key] = version
    return "".join(f"{key}=={seen[key]}\n" for key in sorted(seen))


def tree_digest(root):
    fingerprints = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if ".git" in rel.parts or ".dart_tool" in rel.parts:
            continue
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise SystemExit("BLOCKED unexpected Pub source type")
        if path.is_file():
            with path.open("rb") as stream:
                fingerprints.append((rel.as_posix(), hashlib.file_digest(stream, "sha256").hexdigest()))
    return hashlib.sha256(json.dumps(fingerprints, ensure_ascii=True).encode()).hexdigest()


def capture(build, target, deps):
    android = build / "site-packages" / "arm64-v8a"
    python_set = distributions(p.read_bytes() for p in android.glob("*.dist-info/METADATA"))
    if not python_set or python_set != (deps / "android-packages.txt").read_text():
        raise SystemExit("FAIL Android dependency set")
    config = build / "flutter" / ".dart_tool" / "package_config.json"
    packages = json.loads(config.read_text())["packages"]
    expected = json.loads((deps / "pub-roots.json").read_text())
    allowed = [("work", build.resolve()), ("sdk", Path(os.environ["P8_FLUTTER_HOME"]).resolve()),
               ("pub", Path(os.environ["PUB_CACHE"]).resolve())]
    observed, evidence = {}, []
    for package in packages:
        name = package["name"]
        uri = urlsplit(urljoin(config.resolve().as_uri(), package["rootUri"]))
        if name in observed or uri.scheme != "file" or uri.netloc:
            raise SystemExit("FAIL Pub package root")
        path = Path(unquote(uri.path)).resolve(strict=True)
        owners = [(kind, path.relative_to(root).as_posix()) for kind, root in allowed if path.is_relative_to(root)]
        if len(owners) != 1:
            raise SystemExit("FAIL unapproved Pub source")
        owner, relative = owners[0]
        observed[name] = f"{owner}/{relative}"
        # generated root package comes from the independently checked work+template.
        if path != build / "flutter":
            evidence.append((name, observed[name], tree_digest(path)))
        else:
            evidence.append((name, observed[name], "checked-work-and-template"))
    if observed != expected:
        raise SystemExit("FAIL Pub package roots differ")
    for name, value in (("android-resolved.txt", python_set),
                        ("pub-resolved.tsv", "".join("\t".join(row) + "\n" for row in sorted(evidence)))):
        with (target / name).open("x", encoding="utf-8") as handle:
            handle.write(value)


if __name__ == "__main__":
    mode, build, target, deps = sys.argv[1:]
    if mode != "capture":
        raise SystemExit(2)
    capture(Path(build), Path(target), Path(deps))
```

В verifier после ограниченного ZIP-аудита применять `distributions` к обычным файлам `*.dist-info/METADATA` непосредственно внутри `assets/sitepackages.zip`, с тем же форматом и утверждённым Python manifest (абсолютный read-only путь из локальной записи пары). Если verifier публикации запускается уже без CAND, expected Python manifest всё равно берётся из исходной sealed записи и `DEPS/approved`. Не подменять ожидание отчётом из проверяемого APK. 

Предлагаемые `check_deps_seed` и финальная сравнивающая команда. `seed-roots.json` — тот же объект с пятью именованными абсолютными корнями, который использует capsule copier; порядок inventory фиксирован как `pub`, `gradle`, `flet`, `uv`, `wheelhouse`. `seed.sha256` содержит SHA полного канонического вывода команды inventory. Утверждённый manifest создаётся только при подготовке capsule. В подписанной сборке подменять его новым выводом нельзя. Проверка повторяется с копиями того же seed в рабочих каталогах, где абсолютные пути нормализуются по номеру корня и относительному имени. Команда comparison использует `DEPS/approved` и отдельный `ARTIFACT_DIR/resolved` текущей сборки.

```python
# Предлагаемый scripts/p8-deps-inventory.py
import hashlib
import json
import os
from pathlib import Path
import stat
import sys

names = ("pub", "gradle", "flet", "uv", "wheelhouse")
raw = json.loads(Path(sys.argv[1]).read_text())
if not isinstance(raw, dict) or set(raw) != set(names):
    raise SystemExit(2)
roots = [Path(raw[name]) for name in names]
if not roots or any(not p.is_absolute() or p != p.resolve() or not p.is_dir() for p in roots):
    raise SystemExit(2)
def walk_error(error):
    raise error

for index, root in enumerate(roots):
    for dirname, dirs, files in os.walk(root, followlinks=False, onerror=walk_error):
        for name in sorted(dirs + files):
            path = Path(dirname) / name
            mode = path.lstat().st_mode
            rel = path.relative_to(root).as_posix()
            if stat.S_ISLNK(mode):
                target = path.resolve(strict=True)
                matches = [(j, target.relative_to(r).as_posix())
                           for j, r in enumerate(roots) if target.is_relative_to(r)]
                if len(matches) != 1:
                    raise SystemExit(2)
                value = ["link", matches[0]]
            elif stat.S_ISREG(mode):
                with path.open("rb") as stream:
                    value = ["file", stat.S_IMODE(mode), hashlib.file_digest(stream, "sha256").hexdigest()]
            elif stat.S_ISDIR(mode):
                value = ["dir", stat.S_IMODE(mode)]
            else:
                raise SystemExit(2)
            print(json.dumps([index, rel, value], ensure_ascii=True))
        dirs.sort()
```

```bash
check_deps_seed() {
  local digest expected file
  for file in "$SEED_ROOTS" "$DEPS/seed.sha256" "$DEPS/seed-inventory.json" \
      "$DEPS/wheelhouse.json" "$DEPS/android-constraints.txt" \
      "$DEPS/approved/pubspec.lock" "$DEPS/approved/android-resolved.txt" \
      "$DEPS/approved/pub-resolved.tsv" "$DEPS/approved/gradle-resolved.tsv"; do
    [[ -s "$file" && -f "$file" && ! -L "$file" ]] || return 2
  done
  expected=$(read_sha "$DEPS/seed.sha256") || return 2
  digest=$("$RPY" -E "$ROOT/scripts/p8-deps-inventory.py" "$SEED_ROOTS" |
    shasum -a 256 | awk 'NR==1 {print $1}') || return 2
  [[ "$digest" == "$expected" ]] || return 1
}
compare_resolved() {
  local resolved=$1 file
  for file in pubspec.lock android-resolved.txt pub-resolved.tsv gradle-resolved.tsv; do
    [[ -f "$resolved/$file" && ! -L "$resolved/$file" ]] || return 1
    cmp -s "$DEPS/approved/$file" "$resolved/$file" || return 1
  done
}
```

До запуска в каждом отдельном work создать свежий `resolved`, установить `P8_PACKAGING_MODE=unsigned`, `P8_DEPS_CAPTURE=<resolved>`, `P8_RELEASE_DEPS=$DEPS`, `P8_FLUTTER_HOME=<approved Flutter>`, `P8_RPY=$RPY`, `P8_DEPS_CHECK=$ROOT/scripts/p8-release-deps.py`, `P8_VERIFY_XML=$ROOT/scripts/p8-check-gradle-verification.py`, `P8_RO_GRADLE_INPUT=<approved private store copy>`, `SEED_ROOTS=$DEPS/seed-roots.json`. Пути абсолютные и проверяются по §F2. После полного unsigned build вызвать `compare_resolved` против approved и сверить метаданные APK с approved Python списком до acceptance, после ограниченного ZIP-аудита. SHA wheel по wheelhouse и состав distributions по metadata APK — разные проверки.

В private Gradle init использовать этот механизм записи actual release graph. В обоих полных unsigned запусках `p8ResolveRelease` срабатывает на `assembleRelease`; отдельный прямой preBuild не заменяет полную упаковку. Проверить отчёт того же запуска, отсутствие отчёта после успешного build означает FAIL. Для repository artifacts фиксируются SHA, для project artifacts — IDs и зафиксированные Flutter source roots. Учитывать также readonly SHA seed metadata plugin resolution, выбранных Gradle wrapper и AGP.

```groovy
import java.security.MessageDigest
import org.gradle.api.artifacts.component.ProjectComponentIdentifier

gradle.startParameter.offline = true
if (gradle.gradleVersion != '9.3.1' || gradle.startParameter.dependencyVerificationMode.name() != 'STRICT'
    || !gradle.startParameter.writeDependencyVerifications.empty)
    throw new GradleException('P8 verification policy')
gradle.projectsEvaluated {
    def app = gradle.rootProject.project(':app')
    def py = gradle.rootProject.project(':serious_python_android')
    def runtimeRoot = new File(System.getenv('FLET_CACHE_DIR'), 'python-build/v3.12.16').canonicalFile
    def runtimeMap = new groovy.json.JsonSlurper().parse(new File(System.getenv('P8_RUNTIME_MANIFEST')))
    def abis = ['arm64-v8a', 'x86_64', 'armeabi-v7a']
    if (System.getenv('SERIOUS_PYTHON_BUILD_DIST') != null || runtimeMap.keySet() != abis.toSet())
        throw new GradleException('P8 runtime policy')
    abis.each { abi ->
        def dist = new File(runtimeRoot, "python-android-dart-3.12.16-${abi}.tar.gz").canonicalFile
        if (dist.parentFile != runtimeRoot || !dist.isFile()) throw new GradleException('P8 runtime missing')
        def hash = MessageDigest.getInstance('SHA-256')
        dist.withInputStream { input -> byte[] buf = new byte[65536]; for (int n; (n = input.read(buf)) != -1;) hash.update(buf, 0, n) }
        if (hash.digest().encodeHex().toString() != runtimeMap[abi]) throw new GradleException('P8 runtime drift')
        py.tasks.named("downloadDistArchive_${abi}").configure { onlyIf { false } }
        py.tasks.named("untarFile_${abi}").configure { doFirst {
            def current = MessageDigest.getInstance('SHA-256')
            dist.withInputStream { input -> byte[] buf = new byte[65536]; for (int n; (n = input.read(buf)) != -1;) current.update(buf, 0, n) }
            if (current.digest().encodeHex().toString() != runtimeMap[abi]) throw new GradleException('P8 runtime drift before unpack')
        } }
        py.tasks.named("downloadDartBridge_${abi}").configure { onlyIf { false } }
    }
    def task = app.tasks.register('p8ResolveRelease') {
        doLast {
            def capture = new File(System.getenv('P8_DEPS_CAPTURE'), 'gradle-resolved.tsv')
            def rows = []
            def record = { String scope, cfg ->
                cfg.incoming.resolutionResult.allComponents.each { component ->
                    rows.add([scope, 'component', component.id.displayName].join('\t'))
                }
                cfg.incoming.artifacts.artifacts.each { artifact ->
                    def id = artifact.id.componentIdentifier
                    if (!(id instanceof ProjectComponentIdentifier)) {
                        def hash = MessageDigest.getInstance('SHA-256')
                        artifact.file.withInputStream { input ->
                            byte[] buffer = new byte[65536]
                            for (int n = input.read(buffer); n != -1; n = input.read(buffer)) {
                                hash.update(buffer, 0, n)
                            }
                        }
                        def artifactFile = artifact.file.canonicalFile
                        def approvedRoot = new File(System.getenv('GRADLE_RO_DEP_CACHE'), 'modules-2').canonicalFile
                        def rel = approvedRoot.toPath().relativize(artifactFile.toPath()).toString().replace('\\', '/')
                        if (!artifactFile.toPath().startsWith(approvedRoot.toPath()) || rel.startsWith('../'))
                            throw new GradleException('P8 artifact outside capsule')
                        rows.add([scope, 'artifact', id.displayName, 'gradle-ro/modules-2/' + rel,
                                  hash.digest().encodeHex().toString()].join('\t'))
                    }
                }
            }
            ['releaseRuntimeClasspath', 'releaseCompileClasspath'].each { name ->
                record(':app:' + name, app.configurations.getByName(name))
            }
            gradle.rootProject.allprojects.each { project ->
                def cp = project.buildscript.configurations.findByName('classpath')
                if (cp != null && cp.canBeResolved) record(project.path + ':buildscript', cp)
            }
            if (!capture.createNewFile()) throw new GradleException('P8 evidence already exists')
            capture.setText(rows.unique().sort().join('\n') + '\n', 'UTF-8')
        }
    }
    app.tasks.matching { it.name == 'assembleRelease' }.configureEach { finalizedBy(task) }
}
```

> До двух полномасштабных unsigned сборок подготовить утверждённые `pubspec.lock`, `android-resolved.txt`, `pub-resolved.tsv`, `gradle-resolved.tsv` и SHA после независимой сверки с источниками. В N и V сравнить каждый фактический файл с approved и между собой посредством `cmp`; если доступный baseline не подтверждён, BLOCKED до первого signing. Игнорирование генерируемого `build` манифестом приложения не заменяет эти сверки. R01 хранит SHA wheelhouse/constraints, Flutter/Gradle manifests и runtime caches, effective manifests обеих сборок. A05 и Android UI ради проверки способа сборки не повторять.

### Связь Android manifest с release verifier

В блоке `scripts/verify-release-apk.py` плана добавить `import argparse`, `hashlib` и `email.parser.BytesParser`. Сигнатуру `verify` расширить аргументами `android_manifest, android_manifest_sha256, content_manifest, content_manifest_sha256`; после `verify_archive` вызвать обе проверки distributions и `verify_composition`. Вызов `verify_archive(apk, manifest, ca, p6)` оставить после проверки подписанта и P6 manifest/CA, затем выполнить функцию ниже. Это сохраняет приоритет меток `debug signer` и `signer pin`. SHA Android manifest сверяется с sealed intent оператором до всех вызовов, включая отрицательные. Manifest содержит отсортированные ASCII-строки `нормализованное-имя==версия\n`, как `android-packages.txt`.

```python
def verify_android_distributions(apk, manifest_path, manifest_sha256):
    from email.parser import BytesParser
    import hashlib
    import io
    import re
    import zipfile

    require(re.fullmatch(r"[a-f0-9]{64}", manifest_sha256) is not None, "android manifest")
    expected = Path(manifest_path).read_bytes()
    require(hashlib.sha256(expected).hexdigest() == manifest_sha256, "android manifest")
    try:
        text = expected.decode("ascii")
        rows = text.splitlines()
        require(bool(rows) and text.endswith("\n") and rows == sorted(set(rows)), "android manifest")
        expected_map = {}
        for row in rows:
            match = re.fullmatch(r"([a-z0-9]+(?:-[a-z0-9]+)*)==([^\s=]+)", row)
            require(match is not None, "android manifest")
            require(match.group(1) not in expected_map, "android manifest")
            expected_map[match.group(1)] = match.group(2)
        with zipfile.ZipFile(apk) as outer:
            data = outer.read("assets/sitepackages.zip")
            with zipfile.ZipFile(io.BytesIO(data)) as site:
                observed = {}
                for entry in site.infolist():
                    if entry.is_dir() or entry.filename.count("/") != 1 or not entry.filename.endswith(".dist-info/METADATA"):
                        continue
                    metadata = BytesParser().parsebytes(site.read(entry), headersonly=True)
                    name, version = metadata.get("Name"), metadata.get("Version")
                    require(bool(name and version), "android distributions")
                    key = re.sub(r"[-_.]+", "-", name).lower()
                    require(key not in observed, "android distributions")
                    observed[key] = version
                require(observed == expected_map, "android distributions")
    except (UnicodeError, KeyError, zipfile.BadZipFile, OSError):
        raise BadRelease("android distributions") from None
```

Заменить `__main__` verifier следующим разбором. `verify()` вызывает `verify_android_distributions(apk, android_manifest, android_manifest_sha256)` непосредственно после `verify_archive`. При ошибке открытого APK или manifest выводится фиксированная метка без содержимого. Негативные pin/debug выполняются с теми же обязательными аргументами.

```python
if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("tools")
    parser.add_argument("apk")
    parser.add_argument("report")
    parser.add_argument("ca")
    parser.add_argument("fingerprint")
    parser.add_argument("build")
    parser.add_argument("--android-manifest", required=True)
    parser.add_argument("--android-manifest-sha256", required=True)
    parser.add_argument("--content-manifest", required=True)
    parser.add_argument("--content-manifest-sha256", required=True)
    args = parser.parse_args()
    try:
        verify(args.tools, args.apk, args.report, args.ca, args.fingerprint, args.build,
               args.android_manifest, args.android_manifest_sha256,
               args.content_manifest, args.content_manifest_sha256)
    except BadRelease as exc:
        sys.exit(f"FAIL release gate: {exc}")
    except Exception as exc:
        sys.exit(f"FAIL release gate: {type(exc).__name__}")
```

После утверждения capsule до `pair-intent` установить `CONTENT_N="$DEPS/approved/apk-content-N.json"`, `CONTENT_V="$DEPS/approved/apk-content-V.json"`, затем `CONTENT_N_SHA=$(sha_file "$CONTENT_N") || exit 2` и `CONTENT_V_SHA=$(sha_file "$CONTENT_V") || exit 2`; при resume восстановить эти значения из исходного sealed intent, а не пересоздавать. Выполнить `ANDROID_MANIFEST="$DEPS/approved/android-resolved.txt"` и `ANDROID_MANIFEST_SHA=$(sha_file "$ANDROID_MANIFEST") || exit 2`. В `pair_intent_body` добавить `"android_manifest=$ANDROID_MANIFEST" "android_manifest_sha=$ANDROID_MANIFEST_SHA"`, а сам файл и SHA `p8-prepare-capsule.py` включить в `TOOL_INPUT_LIST`. При восстановлении и перед каждым verifier пересчитать manifest и сравнить с записанным SHA. В подписывающей фазе и повторном verifier передавать оба параметра из sealed intent. В `verify_release_directory` дополнительно требовать `pin_expected == PAIR_PIN`, а при вызовах R03/R04 брать `PAIR_PIN` и SHA manifest из исходного sealed intent, в том числе когда источником служит опубликованный `final`.


### Приёмка unsigned и подпись

Для N и V создать отдельные приватные `$PRIVATE_DIR/unsigned-$N` и `$PRIVATE_DIR/unsigned-$V`. Из каждого полного запуска на Mac получить ровно один `app-release.apk`, receipt Gradle, producer records того же run, exit, diff и `resolved`. До pair-intent сохранить SHA raw, проверить `p8-verify-unsigned.py`, выполнить `zipalign`, проверить raw/aligned по одному независимо утверждённому composition manifest и повторно пройти unsigned verifier. Отсутствие результата, версии, producer или неподтверждённое свойство инструмента — BLOCKED; signing block в unsigned APK или изменившийся после выравнивания payload — FAIL.

```bash
# Для каждой версии: файл манифеста утверждается после разбора producer records.
[[ ! -e "$aligned" && ! -L "$aligned" && ! -e "$signed" && ! -L "$signed" ]] || exit 2
"$TOOLS/zipalign" -v 4 "$unsigned" "$aligned" || exit 1
"$TOOLS/zipalign" -c -v 4 "$aligned" || exit 1
"$RPY" -E "$ROOT/scripts/p8-verify-unsigned.py" "$unsigned" "$content" "$content_sha" "$version" \
  "$TOOLS" "$PRIVATE_DIR/ca.crt" "$ANDROID_MANIFEST" "$ANDROID_MANIFEST_SHA" || exit $?
"$RPY" -E "$ROOT/scripts/p8-verify-unsigned.py" "$aligned" "$content" "$content_sha" "$version" \
  "$TOOLS" "$PRIVATE_DIR/ca.crt" "$ANDROID_MANIFEST" "$ANDROID_MANIFEST_SHA" || exit $?
```

Предлагаемый `scripts/p8-verify-unsigned.py`; он использует те же `verify_archive`, `verify_composition`, `verify_android_distributions`, `BadRelease`, `require` и `command` из release verifier. Его SHA и сам verifier входят в `TOOL_INPUT_LIST` до intent. `apksigner` с ненулевым кодом сам по себе не доказывает unsigned, поэтому структура ZIP, CRC и отсутствие обеих форм подписей обязательны до этого вызова.

```python
import re, runpy, subprocess, sys, zipfile
from pathlib import Path

try:
    apk, content, content_sha, version, tools, ca, android, android_sha = sys.argv[1:]
    module = runpy.run_path(str(Path(__file__).with_name('verify-release-apk.py')))
    require, command = module['require'], module['command']
    p6 = runpy.run_path(str(Path(__file__).with_name('verify-apk.py')))
    with zipfile.ZipFile(apk) as archive:
        require(len(archive.infolist()) <= module['MAX_MEMBERS']
                and sum(x.file_size for x in archive.infolist()) <= module['MAX_EXPANDED_BYTES'], 'ZIP budget')
        require(archive.testzip() is None, 'ZIP CRC')
        names = archive.namelist()
        require(len(names) == len(set(names)), 'duplicate ZIP entry')
        require(not any(re.fullmatch(r'META-INF/[^/]+\.(?:SF|RSA|DSA|EC)', n, re.I)
                        or n.upper() == 'META-INF/MANIFEST.MF' for n in names), 'v1 signature')
        offset = archive.start_dir
        require(offset >= 24 and offset < 0xffffffff, 'unsupported ZIP layout')
        with open(apk, 'rb') as stream:
            stream.seek(offset - 16)
            require(stream.read(16) != b'APK Sig Block 42', 'APK signing block')
    aapt = str(Path(tools) / 'aapt')
    badging = command(aapt, 'dump', 'badging', apk)
    xml = command(aapt, 'dump', 'xmltree', apk, 'AndroidManifest.xml')
    require(re.search(r"^package: name='dev\.redcollar\.aiinterview' versionCode='" + re.escape(version) + "'", badging, re.M), 'version')
    require('application-debuggable' not in badging and "sdkVersion:'24'" in badging
            and "targetSdkVersion:'36'" in badging
            and badging.splitlines().count("native-code: 'arm64-v8a'") == 1, 'unsigned manifest')
    require(all(re.search(r"\(type 0x12\)0x0(?:\s|$)", line) for line in xml.splitlines()
                if 'android:debuggable(' in line), 'manifest debuggable')
    permissions = set(re.findall(r"^uses-permission(?:-sdk-\d+)?: name='([^']+)'", badging, re.M))
    require(permissions == {'android.permission.INTERNET', 'android.permission.RECORD_AUDIO',
            'android.permission.MODIFY_AUDIO_SETTINGS', 'android.permission.ACCESS_NETWORK_STATE',
            'dev.redcollar.aiinterview.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION'}, 'permissions')
    module['verify_archive'](apk, xml, ca, p6)
    module['verify_composition'](apk, content, content_sha)
    module['verify_android_distributions'](apk, android, android_sha)
    result = subprocess.run([str(Path(tools) / 'apksigner'), 'verify', apk], capture_output=True, timeout=120)
    require(result.returncode != 0, 'unexpected verified signature')
    print('PASS unsigned structure and approved payload')
except Exception as exc:
    sys.exit('FAIL unsigned gate: ' + type(exc).__name__)
```

Для каждого результата `unsigned-attestation.json` должен содержать код, путь/SHA/размер aligned, SHA `app.zip`, SHA композиции и Android manifest, SHA F2 receipt и toolchain, сохранённый CA и pin, SHA producer records и их решение. Обе записи и оба aligned SHA включить в intent. Перед `pair_intent_body` присвоить `UNSIGNED_N_DIR="$PRIVATE_DIR/unsigned-$N"`, `UNSIGNED_V_DIR="$PRIVATE_DIR/unsigned-$V"`, затем `UNSIGNED_N_SHA=$(sha_file "$UNSIGNED_N_DIR/aligned.apk") || exit 2` и аналогично для V; независимо сверить эти данные с подтверждёнными attestations. Все paths абсолютные и приватные, inventory/snapshot и manifest повторно проверяются. При resume восстановить те же значения из исходного sealed intent, не перезаписывать или не переутверждать записи. Два content manifests и attestations уже должны существовать до intent. После intent ключ доступен только host `sign_one`, который использует точный aligned input и пересчитывает его SHA до и после. При смене unsigned SHA нужна новая пара/intent.

Подпись использует только v2/v3 (`--v1-signing-enabled false --v2-signing-enabled true --v3-signing-enabled true --v4-signing-enabled false`). Обновить общий verifier так, чтобы проверять `apksigner --verbose --print-certs`: единственный pin, v1 false и v2/v3 true, требуемые для minSdk 24, отсутствие v1 ZIP-записей.

В `verify()` заменить прежнее условие «v2 **или** v3» следующим кодом после получения `sig` и проверки pin:

```python
for scheme, value in ((1, "false"), (2, "true"), (3, "true")):
    require(re.search(rf"^Verified using v{scheme} scheme.*: {value}$", sig, re.MULTILINE),
            "required APK signature schemes")
```

Отдельно запретить v1 `META-INF/MANIFEST.MF`, `*.SF`, `*.RSA`, `*.DSA`, `*.EC` при ZIP audit, сохранить SHA signer certificate и исключение debug до проверки содержимого. Поведение конкретного Build Tools 36.0.0 и неизменность всех ZIP-member SHA после подписи являются будущим обязательным gate, пока не выполненным.
 `verify_composition` сверяет signed payload с тем же манифестом и SHA всех вложенных контейнеров. `verify_archive`, package/versionCode, ABI, DER CA и scan сохраняются. Negative pin/debug проверяют подпись до состава. R03 устанавливает только signed SHA N/V из pair evidence; R04 повторяет тот же verifier для N+1, включая `final` без CAND.



Для проверки связи unsigned attestation до seal и при каждом resume использовать предлагаемый `scripts/p8-check-unsigned-attestation.py`; файл и его SHA включить в `TOOL_INPUT_LIST`. Аттестация создаётся и утверждается после независимого разбора producer records, а не автоматически по факту наличия APK. Допустимая схема: `schema=1`, `approved=true`, `version`, `aligned_sha`, `aligned_size`, `content_sha`, `android_sha`, `f2_sha`, `producers_sha`, `inputs_sha`, `app_zip_sha`, `ca_sha`, `pin`. Файлы `f2-receipt.json` и `producers.json` лежат в соответствующем `unsigned-$version`. В F2 receipt подтверждаются только проверки среды и входов, version, exit и pre/post inventory по §F2; в producers — каждый элемент и решение. Само значение `approved` не заменяет проверку содержимого этих двух записей; неподтверждённое решение BLOCKED.

```python
import hashlib, json, os, re, sys, zipfile
from pathlib import Path

def reject(msg):
    raise SystemExit('BLOCKED unsigned attestation: ' + msg)
def read_regular(p):
    if not p.is_absolute() or p.is_symlink() or p.resolve(strict=True) != p or not p.is_file():
        reject('path')
    return p.read_bytes()
def digest(p):
    return hashlib.sha256(read_regular(p)).hexdigest()
def unique(pairs):
    out = {}
    for key, value in pairs:
        if key in out: reject('duplicate JSON key')
        out[key] = value
    return out
try:
    directory, version, content, android, inputs, ca_sha, pin = sys.argv[1:]
    directory, content, android, inputs = map(Path, (directory, content, android, inputs))
    if directory.is_symlink() or directory.resolve(strict=True) != directory or not directory.is_dir(): reject('directory')
    data = json.loads(read_regular(directory / 'unsigned-attestation.json'), object_pairs_hook=unique)
    keys = {'schema','approved','version','aligned_sha','aligned_size','content_sha','android_sha',
            'f2_sha','producers_sha','inputs_sha','app_zip_sha','ca_sha','pin'}
    if set(data) != keys or type(data['schema']) is not int or data['schema'] != 1 or data['approved'] is not True: reject('approval')
    if data['version'] != version or data['ca_sha'] != ca_sha or data['pin'] != pin: reject('identity')
    if any(not re.fullmatch(r'[0-9a-f]{64}', data[k]) for k in ('aligned_sha','content_sha','android_sha','f2_sha','producers_sha','inputs_sha','app_zip_sha','ca_sha','pin')): reject('sha syntax')
    apk = directory / 'aligned.apk'
    expected = {'aligned_sha': digest(apk), 'content_sha': digest(content), 'android_sha': digest(android),
                'f2_sha': digest(directory / 'f2-receipt.json'), 'producers_sha': digest(directory / 'producers.json'),
                'inputs_sha': digest(inputs)}
    if any(data[k] != v for k, v in expected.items()): reject('binding')
    if type(data['aligned_size']) is not int or data['aligned_size'] != apk.stat().st_size: reject('size')
    with zipfile.ZipFile(apk) as archive:
        if sum(x.filename == 'assets/app.zip' for x in archive.infolist()) != 1: reject('app zip')
        if hashlib.sha256(archive.read('assets/app.zip')).hexdigest() != data['app_zip_sha']: reject('app sha')
    print('PASS unsigned attestation binding')
except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile):
    reject('unreadable')
```

Сразу перед `pair_intent_body`, а также из `check_pair_inputs` до каждой подписи и при resume вызывать:

```bash
"$RPY" -E "$ROOT/scripts/p8-check-unsigned-attestation.py" "$UNSIGNED_N_DIR" "$N" "$CONTENT_N" "$ANDROID_MANIFEST" "$INPUTS" "$ca_sha" "$pin" || exit $?
"$RPY" -E "$ROOT/scripts/p8-check-unsigned-attestation.py" "$UNSIGNED_V_DIR" "$V" "$CONTENT_V" "$ANDROID_MANIFEST" "$INPUTS" "$ca_sha" "$pin" || exit $?
```

Внутри `check_pair_inputs` использовать `|| return $?`, а не `exit`. Для принятого результата отдельно проверить семантические критерии F2/producer receipts и сохранить ссылку на решение проверяющего. SHA attestations, F2 receipts и producer records закрепляются в input records; их подмена после intent — FAIL.

### Неизменяемый intent и состояния resume

Перед N ввести одноразовые записи с атомарным commit без перезаписи. Сделать `seal_once` общей функцией будущего release-runbook, её файл входит в SHA списка исходников. Записать `pair-intent.txt` до N, сохранить его SHA в отдельной записи R01. Проверить intent и этот внешний SHA перед N, V и на resume. Данные не считать подтверждёнными по сравнению двух sidecar без реального чтения файлов.

```bash
seal_once() {
  "$RPY" -E -c '
import os, sys, tempfile
from pathlib import Path
p = Path(sys.argv[1])
with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as out:
    temp = Path(out.name)
    out.write(sys.stdin.buffer.read())
    out.flush()
    os.fsync(out.fileno())
try:
    os.link(temp, p)
finally:
    temp.unlink()
' "$1" || return 2
}
```

В `TOOL_INPUT_LIST` зафиксировать утверждённый отсортированный список абсолютных файлов (release scripts и общий launcher/env; inventories toolchain/cache, approved manifests и утверждённые env/offline правила из предыдущей фазы). `check_deps_seed` заново строит манифесты фактических seed-кэшей и сверяет с approved. Для больших деревьев фиксировать каждый root хешированием относительного имени, типа, SHA файла и канонической цели, отдельно исключая только заведомо генерируемые runtime locks. `check_deps_seed` возвращает 2, если локальный утверждённый набор недоступен, 1 при изменении уже принятого набора. Привязать к `TOOL_INPUT_LIST` также эту реализацию и версию macOS/инструментов.

```bash
pair_intent_body() {
  local rel digest
  printf '%s\n' "max=$MAX_ISSUED" "N=$N" "V=$V" "BASE=$BASE" "first_v=$FIRST_CAND" \
    "pin=$pin" "ca=$ca_sha" "owner_decision=$RELEASE_HISTORY_DECISION_ID" \
    "host_home=$PREFLIGHT_HOST_HOME" "java=$JAVA_HOME" "sdk=$ANDROID_HOME" \
    "flutter=$FLUTTER" "template=$TEMPLATE" "snapshot=$SNAPSHOT" "deps=$DEPS" \
    "android_manifest=$ANDROID_MANIFEST" "android_manifest_sha=$ANDROID_MANIFEST_SHA" \
    "content_n=$CONTENT_N" "content_n_sha=$CONTENT_N_SHA" "content_v=$CONTENT_V" "content_v_sha=$CONTENT_V_SHA" \
    "unsigned_n=$UNSIGNED_N_DIR/aligned.apk" "unsigned_n_sha=$UNSIGNED_N_SHA" \
    "unsigned_v=$UNSIGNED_V_DIR/aligned.apk" "unsigned_v_sha=$UNSIGNED_V_SHA" || return 1
  for rel in "$INPUTS" "$TEMPLATE" "$TOOL_INPUT_LIST" "$ROOT/scripts/build-apk" \
      "$ROOT/scripts/lib/common.sh" "$ROOT/scripts/preflight" \
      "$ROOT/scripts/p8-release-inputs.py" "$ROOT/scripts/verify-release-apk.py" \
      "$ROOT/scripts/verify-apk.py" "$ROOT/scripts/p8-flet-release.py" \
      "$ROOT/scripts/p8-prepare-capsule.py" "$ROOT/scripts/p8-verify-unsigned.py" "$ROOT/scripts/p8-check-unsigned-attestation.py" "$ANDROID_MANIFEST" "$CONTENT_N" "$CONTENT_V" \
      "$UNSIGNED_N_DIR/aligned.apk" "$UNSIGNED_V_DIR/aligned.apk" \
      "$UNSIGNED_N_DIR/unsigned-attestation.json" "$UNSIGNED_V_DIR/unsigned-attestation.json" \
      "$UNSIGNED_N_DIR/f2-receipt.json" "$UNSIGNED_V_DIR/f2-receipt.json" \
      "$UNSIGNED_N_DIR/producers.json" "$UNSIGNED_V_DIR/producers.json"; do
    digest=$(sha_file "$rel") || return 2
    printf '%s  %s\n' "$digest" "$rel" || return 1
  done
  while IFS= read -r rel; do
    [[ "$rel" == /* ]] || return 2
    digest=$(sha_file "$rel") || return 2
    printf '%s  %s\n' "$digest" "$rel" || return 1
  done <"$TOOL_INPUT_LIST" || return 2
}
check_pair_inputs() {
  local intent_actual current pin_actual
  intent_actual=$(sha_file "$PRIVATE_DIR/pair-intent.txt") || return 2
  [[ "$intent_actual" == "$EXPECTED_INTENT_SHA" ]] || return 1
  pair_intent_body | cmp - "$PRIVATE_DIR/pair-intent.txt" || return 1
  current=$(der_sha "$ROOT/.local/tls/ca.crt") || return 1
  pin_actual=$(read_sha "$PIN") || return 2
  [[ "$current" == "$ca_sha" && "$pin_actual" == "$pin" ]] || return 1
  "$RPY" -E "$INPUT_SCRIPT" verify "$SNAPSHOT" "$INPUTS" || return 1
  check_deps_seed || return $?
  "$RPY" -E "$ROOT/scripts/p8-check-unsigned-attestation.py" "$UNSIGNED_N_DIR" "$N" "$CONTENT_N" "$ANDROID_MANIFEST" "$INPUTS" "$ca_sha" "$pin" || return $?
  "$RPY" -E "$ROOT/scripts/p8-check-unsigned-attestation.py" "$UNSIGNED_V_DIR" "$V" "$CONTENT_V" "$ANDROID_MANIFEST" "$INPUTS" "$ca_sha" "$pin" || return $?
}

if [[ "$MODE" == fresh ]]; then
  check_deps_seed || exit $?
  prepared_intent=$(pair_intent_body) || exit $?
  printf '%s\n' "$prepared_intent" | seal_once "$PRIVATE_DIR/pair-intent.txt" || exit 2
  EXPECTED_INTENT_SHA=$(sha_file "$PRIVATE_DIR/pair-intent.txt") || exit 2
  printf '%s\n' "$EXPECTED_INTENT_SHA"
  # Сохранить этот SHA в закрытом журнале R01 до N.
else
  : "${EXPECTED_INTENT_SHA:?accepted R01 intent SHA required}"
fi
check_pair_inputs || exit $?
```

> Перед свежим intent задать `SNAPSHOT="$PRIVATE_DIR/snapshot" INPUTS="$PRIVATE_DIR/pair-inputs.json" INPUT_SCRIPT="$ROOT/scripts/p8-release-inputs.py" TEMPLATE="$PRIVATE_DIR/flet-build-template.zip"`. Скопировать принятые CA и template, подтвердить обе CA-копии, выполнить `"$RPY" -E "$INPUT_SCRIPT" freeze "$ROOT/mobile" "$INPUTS" "$SNAPSHOT"` и утвердить фактический dependency capsule. Для resume эти входы не пересобирать. `PREFLIGHT_HOST_HOME` в операторском прологе берётся из подтверждённого HOME; в дочернем build сверять значение из `AIINTERVIEW_PREFLIGHT_HOST_HOME` с intent. `MODE=fresh` не запускается повторно на каталоге с intent или acceptance.

```bash
# Оба unsigned inputs, их composition manifests и F2 receipts запечатаны в pair-intent.
completion_body() {
  local output=$1 receipt=$2 version=$3 file
  printf '%s\n' "$EXPECTED_INTENT_SHA" "$version" "$output" || return 2
  sha_file "$output/aiinterview-release.apk" || return 2
  for file in pubspec.lock android-resolved.txt pub-resolved.tsv gradle-resolved.tsv; do
    sha_file "$output/resolved/$file" || return 2
  done
  sha_file "$receipt/capsule-pre.json" && sha_file "$receipt/capsule-post.json" || return 2
  sha_file "$receipt/unsigned-binding.txt" || return 2
}
sign_one() {
  local version=$1 output=$2 receipt=$3 unsigned_dir aligned expected actual gate_ca rc=0 file
  case "$version" in
    "$N") unsigned_dir="$UNSIGNED_N_DIR"; expected="$UNSIGNED_N_SHA" ;;
    "$V") unsigned_dir="$UNSIGNED_V_DIR"; expected="$UNSIGNED_V_SHA" ;;
    *) return 2 ;;
  esac
  check_toolchain && check_pair_inputs && private_dir "$unsigned_dir" || return 2
  free_candidate_path "$output" || return 2
  aligned="$unsigned_dir/aligned.apk"
  actual=$(sha_file "$aligned") || return 2
  [[ "$actual" == "$expected" ]] || return 1
  select_content_manifest "$version" || return $?
  # Этот verifier проверяет unsigned structure/отсутствие signing block и полный approved payload.
  "$RPY" -E "$ROOT/scripts/p8-verify-unsigned.py" "$aligned" "$CONTENT_SELECTED" "$CONTENT_SELECTED_SHA" "$version" \
    "$TOOLS" "$PRIVATE_DIR/ca.crt" "$ANDROID_MANIFEST" "$ANDROID_MANIFEST_SHA" || return $?
  main_tls_gate || return $?
  gate_ca=$(read_sha "$MAIN_TLS_EVIDENCE/ca.sha256") || return 1
  [[ "$gate_ca" == "$ca_sha" ]] || return 1
  mkdir -m 700 "$output" || return 2
  cp -R "$unsigned_dir/resolved" "$output/resolved" || return 2
  cp "$unsigned_dir/capsule-pre.json" "$receipt/capsule-pre.json" || return 2
  cp "$unsigned_dir/capsule-post.json" "$receipt/capsule-post.json" || return 2
  printf '%s\n' "$unsigned_dir" "$expected" "$CONTENT_SELECTED_SHA" |
    seal_once "$receipt/unsigned-binding.txt" || return 2
  printf '%s\n' "$EXPECTED_INTENT_SHA" "$version" "$output" "$unsigned_dir" \
    "$MAIN_TLS_EVIDENCE" "$gate_ca" | seal_once "$receipt/started.txt" || return 2
  "$TOOLS/apksigner" sign --ks "$release_store" --ks-type PKCS12 \
    --ks-key-alias "$release_alias" --v1-signing-enabled false \
    --v2-signing-enabled true --v3-signing-enabled true --v4-signing-enabled false \
    --in "$aligned" --out "$output/aiinterview-release.apk" </dev/tty >"$receipt/sign.log" 2>&1 || rc=$?
  printf '%s\n' "$rc" | seal_once "$receipt/sign-tool-exit.txt" || return 2
  if [[ "$rc" == 0 ]]; then
    printf '0\n' | seal_once "$receipt/build-exit.txt" || return 2
  else
    printf '1\n' | seal_once "$receipt/build-exit.txt" || return 2
    return 1
  fi
  "$TOOLS/zipalign" -c -v 4 "$output/aiinterview-release.apk" >"$receipt/align.log" 2>&1 || rc=1
  actual=$(sha_file "$aligned") || rc=1
  [[ "$actual" == "$expected" ]] || rc=1
  check_pair_inputs || rc=1
  if [[ "$rc" != 0 ]]; then
    printf '%s\n' "$rc" | seal_once "$receipt/postchecks-exit.txt" || return 2
    return 1
  fi
  actual=$(sha_file "$output/aiinterview-release.apk") || return 1
  printf '%s  aiinterview-release.apk\n' "$actual" >"$output/apk-sha256.txt" || return 2
  stat -f%z -- "$output/aiinterview-release.apk" >"$output/apk-size.txt" || return 2
  printf '%s\n' "$pin" >"$output/cert.sha256" || return 2
  printf '%s\n' "$ca_sha" >"$output/ca.sha256" || return 2
  completion_body "$output" "$receipt" "$version" | seal_once "$receipt/completed.txt" || return 2
}
```

**Порядок commit.** Выполнять одним оператором под эксклюзивным `mkdir "$PRIVATE_DIR/pair-operation.lock" || exit 2`. Для штатного выхода освободить пустой lock через `rmdir` с проверкой результата. После незахваченного прерывания сначала подтвердить завершение исходных процессов и проверить receipts, только тогда освобождать принадлежащий попытке lock. Подтверждённый N записывать в неизменяемом `accepted-base.txt` после `verify_candidate` и сверки фактических manifests, с SHA APK, размером, путём и SHA отчётов. Для V выделять приватный receipt dir `mktemp -d "$PRIVATE_DIR/v-build.XXXXXX"`, записать started до запуска. Подтверждённый V сохраняется через `seal_once "$PRIVATE_DIR/accepted-v.txt"` с каноническим путём, SHA, размером, versionCode, pin, CA и путём receipt. Перед `accepted-v` сверить весь verifier, comparison N/V и receipt с intent. `pair-evidence.txt` прежнего формата записывать только из этих двух принятых записей через `seal_once`. `pair-evidence.sha256` тоже одноразовый. Ссылку R01 на SHA не заменять. `pair-intent`, записи приёмки и receipt всегда сохраняются.

| Обнаружено при resume | Действие до любого build |
|---|---|
| Есть `pair-evidence.txt` и seal | Сверить seal и журнал R01, исходный intent, оба APK, approved/factual manifests и receipts. Открыть следующий незакрытый шаг для того же V. Вызовов сборки и подписи ноль. |
| Есть `pair-evidence.txt`, seal отсутствует | Проверить формат записи и равенство принятому N/V из неизменяемых receipts и `accepted-*`. Повторить полный verifier и сравнение manifests на тех же байтах, затем записать только seal. Повреждённая или конфликтующая запись — BLOCKED reuse с диагностикой. |
| Есть `accepted-v.txt`, но пары ещё нет | Проверить тот же V по `accepted-v` и receipt, собрать одноразовые evidence/seal. Вызовов сборки и подписи ноль. |
| Есть V receipt подписи, но принятие не записано | Сначала прочитать build-exit (нормализованный исход apksigner; исходный код в sign-tool-exit). При 0 единственный `completed.txt` фиксирует успешные postchecks, SHA APK и manifests; затем повторно проверить тот же V. Ненулевой exit исключает приёмку даже при наличии файлов. Нет exit или completion — BLOCKED до разбора. При провале postchecks сохранить outcome и диагностику до разрешения повтора. Только доказанный отказ подписи V с сохранённой диагностикой и исправленной причиной допускает повторную подпись того же aligned V по новому свободному `$P8/apk-candidate-$V-<hex>`. Любая новая упаковка или другой unsigned SHA требует новой пары и нового intent, а не resume-v. |
| Есть только принятый N без начатой подписи V | Повторить полный verifier N в свежем `verify-n.XXXXXX`, сверить исходный SHA/размер/версию/pin/CA/manifests/intent и подписать только тот же принятый aligned V. |
| Нет доказанного принятия N либо drift/конфликт | Не запускать V. Сохранить диагностику. Доказанное изменение утверждённых входов — FAIL, потеря/неполнота исходного журнала — BLOCKED. |


Для `scripts/p8-v-chain.py` использовать блок ниже. При доказанном отказе оператор сначала сохраняет приватную диагностику, создаёт пустой `v-build.XXXXXX` и выбирает новый свободный candidate. Затем эксклюзивно записывает в исходном receipt `retry-admitted.json` с полями `intent`, `version` (строка), `source`, `next_receipt`, `next_candidate`, `outcome`, `diagnosis`, `diagnosis_sha`, непустой `decision_id`. Пути абсолютные канонические под текущей попыткой, SHA — уже сохранённой диагностики. JSON подписывается/принимается оператором как решение, а не генерируется автоматически при падении. Подмена решения, ветвление, цикл, сиротский receipt или потеря записи — BLOCKED. Пустой преаллоцированный successor допустим только при наличии связывающего решения; отсутствие started означает, что `sign_one` ещё не вызывал apksigner, поскольку started записывается до него. Если candidate уже существует, `free_candidate_path` блокирует повтор. Если запись started есть, новый запуск запрещён.

```python
import hashlib, json, os, re, sys
from pathlib import Path

private, p8, version, intent = sys.argv[1:]
private, p8 = Path(private), Path(p8)
def check(v):
    if not v: raise SystemExit(2)
def digest(path):
    check(path.is_file() and not path.is_symlink())
    return hashlib.sha256(path.read_bytes()).hexdigest()
def valid_receipt(path):
    return (path.parent == private and re.fullmatch(r'v-build\.[A-Za-z0-9]+', path.name)
            and path.is_dir() and not path.is_symlink() and path.resolve() == path)
receipts = {p for p in private.glob('v-build.*') if valid_receipt(p)}
check(all(valid_receipt(p) for p in private.glob('v-build.*')))
if not receipts:
    print('new'); raise SystemExit(0)
edges, incoming = {}, set()
for receipt in receipts:
    retry = receipt / 'retry-admitted.json'
    if not retry.exists() and not retry.is_symlink(): continue
    check(not retry.is_symlink() and retry.is_file())
    data = json.loads(retry.read_text())
    check(set(data) == {'intent','version','source','next_receipt','next_candidate','outcome','diagnosis','diagnosis_sha','decision_id'})
    check(data['intent'] == intent and data['version'] == version and data['source'] == str(receipt))
    check(isinstance(data['decision_id'], str) and re.fullmatch(r'[A-Za-z0-9._-]+', data['decision_id']))
    successor, candidate, diagnostic = map(Path, (data['next_receipt'], data['next_candidate'], data['diagnosis']))
    check(successor in receipts and successor not in incoming and successor != receipt)
    check(candidate.parent == p8 and re.fullmatch(r'apk-candidate-[A-Za-z0-9-]+', candidate.name))
    check(diagnostic.parent == receipt and diagnostic.resolve() == diagnostic and digest(diagnostic) == data['diagnosis_sha'])
    status = (receipt / 'build-exit.txt').read_text().strip()
    if status in ('1', '2'): actual = 'build:' + status
    elif status == '0' and (receipt / 'postchecks-exit.txt').is_file():
        actual = 'postchecks:' + (receipt / 'postchecks-exit.txt').read_text().strip()
        check(actual in ('postchecks:1', 'postchecks:2'))
    elif status == '0' and (receipt / 'acceptance-failure.txt').is_file():
        actual = (receipt / 'acceptance-failure.txt').read_text().strip().replace('acceptance_exit=', 'acceptance:')
        check(actual in ('acceptance:1', 'acceptance:2'))
    else: raise SystemExit(2)
    check(data['outcome'] == actual)
    check((receipt / 'started.txt').is_file() and (receipt / 'started.txt').read_text().splitlines()[:2] == [intent, version])
    edges[receipt] = (successor, candidate)
    incoming.add(successor)
roots = receipts - incoming
check(len(roots) == 1)
node = next(iter(roots)); seen = set(); candidate = None
while node in edges:
    check(node not in seen); seen.add(node)
    node, candidate = edges[node]
check(node not in seen and seen | {node} == receipts)
started = node / 'started.txt'
if not started.exists() and not started.is_symlink():
    check(candidate is not None and not any(node.iterdir()))
    print('start'); print(node); print(candidate)
else:
    check(started.is_file() and not started.is_symlink())
    rows = started.read_text().splitlines()
    check(len(rows) == 6 and rows[:2] == [intent, version])
    actual_candidate = Path(rows[2])
    check(actual_candidate.parent == p8 and re.fullmatch(r'apk-candidate-[A-Za-z0-9-]+', actual_candidate.name))
    check(candidate is None or candidate == actual_candidate)
    check((node / 'build-exit.txt').is_file() and (node / 'build-exit.txt').read_text().strip() == '0'
          and (node / 'completed.txt').is_file() and not (node / 'postchecks-exit.txt').exists()
          and not (node / 'acceptance-failure.txt').exists())
    print('accept'); print(node); print(actual_candidate)
```

До выполнения развилки определить `select_content_manifest`, `verify_candidate` и `verify_release_directory` из §4 и `main_tls_gate`; они используются в `sign_one` и acceptance. Фрагмент развилки завершения встраивается после проверки исходного intent. `reverify_pair_from_records` проверяет существующие записи, sidecars и manifests указанным выше verifier. `seal_verified_pair` только фиксирует уже проверенный N/V при отсутствии записи. При наличии незавершённых receipts сперва прочитать их в этой развилке. Новая осознанная пара — отдельная release-попытка с новой записью, без наследования evidence прежнего SHA.

```bash
acceptance_body() {
  local dir=$1 version=$2 receipt=$3 r_intent r_version r_output r_context r_tls r_ca
  local sha size deps_dir file saved_gate report binding_sha
  private_dir "$receipt" || return 2
  local build_status post_status completion actual_apk
  [[ -f "$receipt/build-exit.txt" && ! -L "$receipt/build-exit.txt" &&
     -f "$receipt/completed.txt" && ! -L "$receipt/completed.txt" &&
     ! -e "$receipt/postchecks-exit.txt" && ! -L "$receipt/postchecks-exit.txt" ]] || return 2
  build_status=$(cat "$receipt/build-exit.txt") || return 2
  [[ "$build_status" == 0 ]] || return 1
  completion_body "$dir" "$receipt" "$version" | cmp - "$receipt/completed.txt" || return 1
  [[ "${receipt%/*}" == "$PRIVATE_DIR" ]] || return 2
  [[ -f "$receipt/started.txt" && ! -L "$receipt/started.txt" ]] || return 2
  {
    IFS= read -r r_intent && IFS= read -r r_version && IFS= read -r r_output &&
    IFS= read -r r_context && IFS= read -r r_tls && IFS= read -r r_ca
  } <"$receipt/started.txt" || return 2
  [[ "$r_intent" == "$EXPECTED_INTENT_SHA" && "$r_version" == "$version" &&
     "$r_output" == "$dir" && "$r_ca" == "$ca_sha" ]] || return 1
  candidate_path "$dir" && private_dir "$r_context" && private_dir "$r_tls" || return 2
  [[ "${r_context%/*}" == "$PRIVATE_DIR" && "${r_tls%/*}" == "$P8" ]] || return 2
  saved_gate=$(read_sha "$r_tls/ca.sha256") || return 2
  [[ "$saved_gate" == "$ca_sha" && -s "$r_tls/gate.log" ]] || return 1
  case "$version" in "$N") [[ "$r_context" == "$UNSIGNED_N_DIR" ]] || return 1 ;; "$V") [[ "$r_context" == "$UNSIGNED_V_DIR" ]] || return 1 ;; *) return 2 ;; esac
  check_pair_inputs || return $?
  [[ -f "$receipt/unsigned-binding.txt" && ! -L "$receipt/unsigned-binding.txt" ]] || return 2
  select_content_manifest "$version" || return $?
  case "$version" in "$N") binding_sha="$UNSIGNED_N_SHA" ;; "$V") binding_sha="$UNSIGNED_V_SHA" ;; esac
  printf '%s\n' "$r_context" "$binding_sha" "$CONTENT_SELECTED_SHA" | cmp -s - "$receipt/unsigned-binding.txt" || return 1
  [[ -s "$receipt/capsule-pre.json" && -s "$receipt/capsule-post.json" &&
     ! -L "$receipt/capsule-pre.json" && ! -L "$receipt/capsule-post.json" ]] || return 2
  deps_dir="$dir/resolved"
  private_dir "$deps_dir" || return 2
  for file in pubspec.lock android-resolved.txt pub-resolved.tsv gradle-resolved.tsv; do
    [[ -f "$deps_dir/$file" && ! -L "$deps_dir/$file" ]] || return 2
    cmp -s "$DEPS/approved/$file" "$deps_dir/$file" || return 1
  done
  report=$(mktemp -d "$PRIVATE_DIR/verify-$version.XXXXXX") || return 2
  verify_candidate "$dir" "$version" "$report" "$PRIVATE_DIR/ca.crt" || return $?
  sha=$(sha_file "$dir/aiinterview-release.apk") || return 1
  size=$(stat -f%z -- "$dir/aiinterview-release.apk") || return 1
  printf '%s\n' "$dir" "$sha" "$size" "$version" "$pin" "$ca_sha" "$receipt" "$r_tls" || return 1
  for file in pubspec.lock android-resolved.txt pub-resolved.tsv gradle-resolved.tsv; do
    sha_file "$deps_dir/$file" || return 1
  done
  sha_file "$receipt/capsule-pre.json" || return 1
  sha_file "$receipt/capsule-post.json" || return 1
}
accept_candidate() {
  local note
  note=$(acceptance_body "$1" "$2" "$3") || return $?
  printf '%s\n' "$note" | seal_once "$4" || return 2
}
verify_accepted() {
  local record=$1 version=$2 record_body dir receipt
  [[ -f "$record" && ! -L "$record" ]] || return 2
  dir=$(sed -n '1p' "$record") || return 2
  receipt=$(sed -n '7p' "$record") || return 2
  record_body=$(acceptance_body "$dir" "$version" "$receipt") || return $?
  printf '%s\n' "$record_body" | cmp -s - "$record" || return 1
}
pair_evidence_body() {
  local base="$PRIVATE_DIR/accepted-base.txt" cand="$PRIVATE_DIR/accepted-v.txt"
  local accepted_base accepted_v base_sha cand_sha base_size cand_size input_sha template_sha
  accepted_base=$(sed -n '1p' "$base") || return 2
  accepted_v=$(sed -n '1p' "$cand") || return 2
  [[ "$accepted_base" == "$BASE" && "$accepted_v" != "$BASE" ]] || return 1
  base_sha=$(sed -n '2p' "$base") || return 2
  cand_sha=$(sed -n '2p' "$cand") || return 2
  base_size=$(sed -n '3p' "$base") || return 2
  cand_size=$(sed -n '3p' "$cand") || return 2
  input_sha=$(sha_file "$INPUTS") || return 2
  template_sha=$(sha_file "$TEMPLATE") || return 2
  printf '%s\n' "$BASE" "$accepted_v" "$N" "$V" "$base_sha" "$cand_sha" \
    "$base_size" "$cand_size" "$pin" "$ca_sha" "$input_sha" "$template_sha"
}
reverify_pair_from_records() {
  local body
  verify_accepted "$PRIVATE_DIR/accepted-base.txt" "$N" || return $?
  verify_accepted "$PRIVATE_DIR/accepted-v.txt" "$V" || return $?
  if [[ -e "$pair_file" || -L "$pair_file" ]]; then
    body=$(pair_evidence_body) || return $?
    printf '%s\n' "$body" | cmp -s - "$pair_file" || return 2
  fi
}
seal_verified_pair() {
  local body sha
  body=$(pair_evidence_body) || return $?
  printf '%s\n' "$body" | seal_once "$pair_file" || return 2
  sha=$(sha_file "$pair_file") || return 2
  printf '%s\n' "$sha" | seal_once "$pair_seal" || return 2
}

pair_file="$PRIVATE_DIR/pair-evidence.txt"
pair_seal="$PRIVATE_DIR/pair-evidence.sha256"
if [[ -e "$pair_file" || -L "$pair_file" || -e "$pair_seal" || -L "$pair_seal" ]]; then
  [[ "$MODE" == resume-v && -f "$pair_file" && ! -L "$pair_file" ]] || exit 2
  reverify_pair_from_records || exit $?
  existing_sha=$(sha_file "$pair_file") || exit 2
  if [[ -e "$pair_seal" || -L "$pair_seal" ]]; then
    sealed_sha=$(read_sha "$pair_seal") || exit 2
    [[ "$existing_sha" == "$sealed_sha" ]] || exit 2
  else
    printf '%s\n' "$existing_sha" | seal_once "$pair_seal" || exit 2
  fi
  exit 0
fi
if [[ -e "$PRIVATE_DIR/accepted-v.txt" || -L "$PRIVATE_DIR/accepted-v.txt" ]]; then
  [[ "$MODE" == resume-v ]] || exit 2
  reverify_pair_from_records || exit $?
  seal_verified_pair || exit $?
  exit 0
fi
if [[ "$MODE" == fresh ]]; then
  n_receipt=$(mktemp -d "$PRIVATE_DIR/n-build.XXXXXX") || exit 2
  sign_one "$N" "$BASE" "$n_receipt" || exit $?
  accept_candidate "$BASE" "$N" "$n_receipt" "$PRIVATE_DIR/accepted-base.txt" || exit $?
else
  verify_accepted "$PRIVATE_DIR/accepted-base.txt" "$N" || exit $?
fi

chain=$("$RPY" -E "$ROOT/scripts/p8-v-chain.py" "$PRIVATE_DIR" "$P8" "$V" "$EXPECTED_INTENT_SHA") || exit 2
chain_mode=$(printf '%s\n' "$chain" | sed -n '1p')
case "$chain_mode" in
  new)
    CAND="$FIRST_CAND"
    free_candidate_path "$CAND" || exit 2
    v_receipt=$(mktemp -d "$PRIVATE_DIR/v-build.XXXXXX") || exit 2
    sign_one "$V" "$CAND" "$v_receipt" || exit $?
    ;;
  start)
    v_receipt=$(printf '%s\n' "$chain" | sed -n '2p')
    CAND=$(printf '%s\n' "$chain" | sed -n '3p')
    private_dir "$v_receipt" && free_candidate_path "$CAND" || exit 2
    sign_one "$V" "$CAND" "$v_receipt" || exit $?
    ;;
  accept)
    v_receipt=$(printf '%s\n' "$chain" | sed -n '2p')
    CAND=$(printf '%s\n' "$chain" | sed -n '3p')
    ;;
  *) exit 2 ;;
esac
accept_rc=0
accept_candidate "$CAND" "$V" "$v_receipt" "$PRIVATE_DIR/accepted-v.txt" || accept_rc=$?
if [[ "$accept_rc" != 0 ]]; then
  printf 'acceptance_exit=%s\n' "$accept_rc" | seal_once "$v_receipt/acceptance-failure.txt" || exit 2
  exit "$accept_rc"
fi
reverify_pair_from_records || exit $?
seal_verified_pair || exit $?
```

Перед каждым host heavy preflight проверить канонический `PREFLIGHT_HOST_HOME` оператора и владельца каталога. OrbStack получает именно его только на этот вызов; unsigned процессы получают отдельный HOME. Выполнять до двух unsigned запусков и повторить до подписи; коды `0/2/прочие` означают PASS/BLOCKED/FAIL. Лог сохранять в приватном receipt, не в Flet staging. `scripts/build-apk` более не использовать как signed-сборщик: перенести применимые проверки toolchain, versions и preflight в порядок §3, подпись выполнять только `sign_one`. Прежние строки `uv sync → Flet signed build → пароль` удалить. Для unsigned использовать локальный frozen `uv` и проверенный toolchain; ключ и пароль не передавать в build context/env, учитывая остаточный риск доступа хоста по §F2. До `sign_one` повторить `check_pair_inputs`, main TLS gate и сверку pin/CA; пароль только через `/dev/tty` для `apksigner`.

```bash
host_home_canon=$(cd -P -- "$PREFLIGHT_HOST_HOME" && pwd -P) || exit 2
[[ "$host_home_canon" == "$PREFLIGHT_HOST_HOME" && -O "$PREFLIGHT_HOST_HOME" &&
   "$PREFLIGHT_HOST_HOME" != "$P0_HOME" ]] || exit 2
preflight_rc=0
preflight_log=$(mktemp "$PRIVATE_DIR/preflight.XXXXXX") || exit 2
HOME="$PREFLIGHT_HOST_HOME" "$ROOT/scripts/preflight" --heavy >"$preflight_log" 2>&1 || preflight_rc=$?
case "$preflight_rc" in 0) ;; 2) exit 2 ;; *) exit 1 ;; esac
```

**Приёмка, README и дальнейшие шаги.** Передать `pair-evidence.txt`, его однократный seal, intent, протокол toolchain/решения владельца, SHA release-скриптов, dependency manifests, записи accepted N/V и TLS receipts. Использовать `digest=$(sha_file "$PRIVATE_DIR/pair-evidence.txt") || exit 2; printf '%s\n' "$digest" | seal_once "$PRIVATE_DIR/pair-evidence.sha256" || exit 2` только при отсутствующем seal; тот же SHA внести в R01. В `mobile/README.md` заменить P6 build-команды ссылкой на порядок с путями из `pair-evidence.txt`. В R03, негативах и публикации читать поля исходного evidence следующей командой. Сверить sidecars/файл с этими значениями, SHA манифеста и template отдельно. Заглушками проверить границу N, занятый выход/оба вида symlink, неподходящий toolchain, дрейф snapshots/caches/verifier, FAIL N → V не вызван, V-only resume, после успешного V или обрыва между evidence и seal вызовов build ноль.

```bash
evidence_sha=$(sha_file "$PRIVATE_DIR/pair-evidence.txt") || exit 2
[[ "$evidence_sha" == "$ACCEPTED_PAIR_EVIDENCE_SHA" ]] || exit 1
{
  IFS= read -r BASE && IFS= read -r CAND && IFS= read -r N && IFS= read -r V &&
  IFS= read -r BASE_SHA && IFS= read -r TESTED_SHA &&
  IFS= read -r BASE_SIZE && IFS= read -r TESTED_SIZE &&
  IFS= read -r PAIR_PIN && IFS= read -r TESTED_CA_SHA &&
  IFS= read -r INPUT_SHA && IFS= read -r TEMPLATE_SHA
} <"$PRIVATE_DIR/pair-evidence.txt" || exit 2
[[ "$N" =~ ^[1-9][0-9]{0,9}$ && "$V" =~ ^[1-9][0-9]{0,9}$ ]] || exit 1
(( N < 2100000000 && V == N + 1 )) || exit 1
candidate_path "$BASE" && candidate_path "$CAND" || exit 2
for digest in "$BASE_SHA" "$TESTED_SHA" "$PAIR_PIN" "$TESTED_CA_SHA" "$INPUT_SHA" "$TEMPLATE_SHA"; do
  [[ "$digest" =~ ^[0-9a-f]{64}$ ]] || exit 1
done
```

**Матрица.** R01 заменить `«новый файл»` на `«новая пара N/V с одним утверждённым snapshot, двумя свежими build-копиями, закреплёнными template/toolchain, фактическими разрешёнными зависимостями Android Python/Flutter/Gradle из одного локального набора, TLS evidence и SHA/pin/CA/размер/versionCode каждого APK. При resume сверены неизменяемые intent/accepted/evidence, принятый V переиспользуется по SHA»`. Отсутствие доверенной истории, local dependency capsule, snapshot, template или toolchain — BLOCKED. DRIFT и ошибка verifier после принятия входов — FAIL. Остальные проверки идентичности R01 применить к обоим APK.

**Чек-лист.** В P8.6-01 добавить `«два полных unsigned N/V в отдельных свежих work на доверенном Mac без передачи ключа в сборку, принятые aligned SHA и полный состав/producer evidence, единый input snapshot и фактические Android Python/Pub/Gradle manifests; host heavy preflight с HOME оператора; подпись только принятых aligned N/V, отдельные TLS receipts, accepted и seal без перезаписи; resume подписывает только прежний unsigned SHA»`. В P8.7-01 добавить `«читать пару и сверять байты с оригинальным pair-evidence»`.

**Сверка.** Flet сначала ищет managed Flutter под `Path.home()`, затем PATH. Отдельный приватный context исключает унаследованный `mobile/build/flutter`. Подготовленный venv не находится в context, ключ не передаётся в build context или env; host `apksigner` читает его после приёмки обоих unsigned outputs. [build-apk](../../scripts/build-apk) · [SDK selection](../../mobile/.venv/lib/python3.12/site-packages/flet_cli/commands/flutter_base.py#L208) · [Cache шаблона](../../mobile/.venv/lib/python3.12/site-packages/flet_cli/commands/build_base.py#L1611)

## 4. TLS, фактический leaf и единое доверие APK

**План.** В P8.7-00 заменить команды и положительные/отрицательные критерии следующим блоком. `ROOT/P8/RPY` определяются общим прологом раздела 3. Для первоначального TLS gate достаточно этих переменных и проверки приватного `P8`. `C`/`Q` берутся из утверждённых пакетов. `QA_PROJECT` — подтверждённое имя из `$qa/project`, префикс `aiinterview-p8-` и тот же project, к которому привязан wrapper. Перед build используется только `main_tls_gate`. `controlled_tls_gate` выполняется после фиксации N+1, отдельно перед R03/M и после изменений QA. Проверку IP SAN через Mac loopback учитывать отдельно от фактического Android-маршрута. В M01 сохранить строгий UI `/health/live` и добавить готовность `/health/ready` из AVD по процедуре ниже.

```bash
der_sha() {
  "$RPY" -E - "$ROOT/scripts/verify-apk.py" "$1" <<'PYCA' || return 1
import hashlib
from pathlib import Path
import runpy
import sys
p6 = runpy.run_path(sys.argv[1])
print(hashlib.sha256(p6["certificate_der"](Path(sys.argv[2]).read_bytes())).hexdigest())
PYCA
}
leaf_sha() {
  openssl x509 -in "$1" -outform DER | shasum -a 256 | awk 'NR==1 {print $1}' || return 1
}
compose_id() {
  local project=$1 service=$2 id labels
  shift 2
  id=$("$@" ps -q "$service") || return 2
  [[ "$id" =~ ^[0-9a-f]{12,64}$ ]] || return 2
  labels=$(docker --context orbstack inspect \
    --format '{{index .Config.Labels "com.docker.compose.project"}} {{index .Config.Labels "com.docker.compose.service"}} {{.State.Running}}' \
    "$id") || return 2
  [[ "$labels" == "$project $service true" ]] || return 2
  printf '%s\n' "$id"
}
tls_gate() {
  local profile=$1 proxy=$2 port=$3 cert_dir=$4 evidence=$5 lan=${6:-}
  local ports ca_before leaf_before ca_after leaf_after
  private_dir "$evidence" || return 2
  [[ -f "$cert_dir/ca.crt" && ! -L "$cert_dir/ca.crt" &&
     -f "$cert_dir/server.crt" && ! -L "$cert_dir/server.crt" ]] || return 2
  install -m 600 "$cert_dir/ca.crt" "$evidence/ca.crt" || return 2
  install -m 600 "$cert_dir/server.crt" "$evidence/server.crt" || return 2
  ca_before=$(der_sha "$evidence/ca.crt") || return 1
  leaf_before=$(leaf_sha "$evidence/server.crt") || return 1
  ports=$(docker --context orbstack inspect \
    --format '{{json .NetworkSettings.Ports}}' "$proxy") || return 2
  openssl verify -purpose sslserver -CAfile "$evidence/ca.crt" "$evidence/server.crt" || return 1
  openssl x509 -in "$evidence/server.crt" -noout -checkend 3600 -ext subjectAltName || return 1
  "$RPY" -E - "$ROOT/scripts/verify-apk.py" "$profile" "$proxy" "$port" "$lan" \
    "$ports" "$evidence/ca.crt" "$ca_before" "$leaf_before" <<'PYTLS' || return $?
import hashlib
import http.client
from datetime import datetime, timezone
from ipaddress import ip_address, ip_network
import json
from pathlib import Path
import runpy
import socket
import ssl
import sys

p6_file, profile, proxy, port_value, lan, ports, ca_file, ca_sha, leaf_sha = sys.argv[1:]
port = int(port_value)
if profile not in {"main", "controlled"} or not 1 <= port <= 65535:
    sys.exit("FAIL TLS profile/port")
expected = {("127.0.0.1", str(port))}
if profile == "main":
    if not any(ip_address(lan) in ip_network(net) for net in
               ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
        sys.exit("FAIL expected private LAN IPv4")
    expected.add((lan, str(port)))
bindings = json.loads(ports).get("8443/tcp") or []
observed = {(row["HostIp"], row["HostPort"]) for row in bindings}
if observed != expected:
    sys.exit("FAIL TLS bind set")
ca_bytes = Path(ca_file).read_bytes()
p6 = runpy.run_path(p6_file)
if hashlib.sha256(p6["certificate_der"](ca_bytes)).hexdigest() != ca_sha:
    sys.exit("FAIL CA snapshot drift")
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
ctx.hostname_checks_common_name = False
ctx.load_verify_locations(cadata=ca_bytes.decode("ascii"))
if ctx.cert_store_stats()["x509"] != 1:
    sys.exit("FAIL expected one trusted certificate")

def peer(sock, scenario):
    digest = hashlib.sha256(sock.getpeercert(binary_form=True)).hexdigest()
    if digest != leaf_sha:
        sys.exit("FAIL served TLS leaf differs from disk")
    print(f"TLS+ {scenario} peer_leaf_sha256={digest}")

print(f"TLS {datetime.now(timezone.utc).isoformat()} {profile} proxy={proxy}"
      f" bind={sorted(observed)} ca_sha256={ca_sha} disk_leaf_sha256={leaf_sha}")
try:
    for host in (("localhost", lan) if profile == "main" else ("localhost",)):
        conn = http.client.HTTPSConnection(host, port, context=ctx, timeout=5)
        try:
            conn.connect()
            peer(conn.sock, f"readiness {host}")
            conn.request("GET", "/health/ready")
            response = conn.getresponse()
            if response.status != 200 or json.loads(response.read(4096)).get("status") != "ok":
                sys.exit("FAIL TLS readiness")
        finally:
            conn.close()

    for context, host, code in (
        (ctx, "10.0.2.2", None),
        (ctx, "192.0.2.254", 64),
        (ctx, "p8-mismatch.invalid", 62),
        (ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT), "localhost", "untrusted"),
    ):
        with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
            try:
                with context.wrap_socket(raw, server_hostname=host) as sock:
                    if code is not None:
                        sys.exit("FAIL TLS unexpectedly accepted")
                    peer(sock, "IP SAN 10.0.2.2 via Mac loopback")
            except ssl.SSLCertVerificationError as exc:
                if code == exc.verify_code or (code == "untrusted" and exc.verify_code in {19, 20, 21}):
                    print(f"TLS- {host} rejected verify_code={exc.verify_code}")
                    continue
                sys.exit(f"FAIL TLS verify code {exc.verify_code}")
except (ConnectionError, TimeoutError, socket.gaierror) as exc:
    print(f"BLOCKED TLS route: {type(exc).__name__}", file=sys.stderr)
    sys.exit(2)
PYTLS
  ca_after=$(der_sha "$cert_dir/ca.crt") || return 1
  leaf_after=$(leaf_sha "$cert_dir/server.crt") || return 1
  [[ "$ca_before" == "$ca_after" && "$leaf_before" == "$leaf_after" ]] || return 1
  printf '%s\n' "$ca_before" >"$evidence/ca.sha256" || return 1
}
main_tls_gate() {
  local proxy
  [[ -n "${PORT:-}" && -n "${LAN_IP:-}" ]] || return 2
  proxy=$(compose_id aiinterview proxy "${C[@]}") || return 2
  MAIN_TLS_EVIDENCE=$(mktemp -d "$P8/tls-main.XXXXXX") || return 2
  tls_gate main "$proxy" "$PORT" "$ROOT/.local/tls" "$MAIN_TLS_EVIDENCE" "$LAN_IP" \
    >"$MAIN_TLS_EVIDENCE/gate.log" 2>&1 || return $?
}
controlled_tls_gate() {
  local proxy got expected
  [[ "${QA_PROJECT:-}" == aiinterview-p8-* && -n "${CAND:-}" ]] || return 2
  proxy=$(compose_id "$QA_PROJECT" proxy "${Q[@]}") || return 2
  CONTROLLED_TLS_EVIDENCE=$(mktemp -d "$P8/tls-controlled.XXXXXX") || return 2
  tls_gate controlled "$proxy" 28766 "$qa/.local/tls" "$CONTROLLED_TLS_EVIDENCE" \
    >"$CONTROLLED_TLS_EVIDENCE/gate.log" 2>&1 || return $?
  got=$(read_sha "$CONTROLLED_TLS_EVIDENCE/ca.sha256") || return 1
  expected=$(read_sha "$CAND/ca.sha256") || return 1
  [[ "$got" == "$expected" && "$got" == "$TESTED_CA_SHA" ]] || return 1
}
main_tls_gate || exit $?
```

> `main_tls_gate` записывает снимок публичных сертификатов и лог со временем, ID proxy, bind, CA SHA, дисковым и выданным leaf и результатами TLS−. Для первичной сборки использовать `$MAIN_TLS_EVIDENCE/ca.crt` как утверждённый вход §3 после PASS. Перед каждым build сравнить его с CA пары. В R03 и каждой карточке M указывать source TLS evidence, SHA APK и DER CA. Для двух профилей указать origin/evidence отдельно по фазе. При смене leaf под прежним CA применить согласованное обновление proxy и повторить `openssl verify -purpose sslserver`, peer/readiness и TLS− того же проекта. При смене CA остановить старый кандидат, заново подготовить controlled CA/leaf, собрать пару и повторить только проверки, привязанные к байтам APK (R01–R03/R05, APK I12 и M01–M11); для следующего live M05 требуется новый явный бюджет. Доступный заявленный маршрут с SAN/leaf/bind/CA mismatch — FAIL. Недоступный предназначенный маршрут/неподтверждённая конфигурация — BLOCKED.

В P8.6-01 и P8.7-02 использовать общую проверку `verify_candidate` ниже. Она читает полученный путь и ожидаемый versionCode, новый приватный каталог отчёта, путь проверенного CA; сверяет его с sidecars, pin и файлом. При возобновлении и публикации дополнительно сравнивать SHA/размер/версию с исходным `pair-evidence.txt`, а не только с sidecars. Не вкладывать проверки exit в аргументы другой команды.

```bash
select_content_manifest() {
  case "$1" in
    "$N") CONTENT_SELECTED="$CONTENT_N"; CONTENT_SELECTED_SHA="$CONTENT_N_SHA" ;;
    "$V") CONTENT_SELECTED="$CONTENT_V"; CONTENT_SELECTED_SHA="$CONTENT_V_SHA" ;;
    *) return 2 ;;
  esac
  local actual
  actual=$(sha_file "$CONTENT_SELECTED") || return 2
  [[ "$actual" == "$CONTENT_SELECTED_SHA" ]] || return 1
}
verify_candidate() {
  candidate_path "$1" || return 2
  verify_release_directory "$@" || return $?
}
verify_release_directory() {
  local dir=$1 version=$2 report=$3 ca_file=$4 apk sha sha_line size size_side
  local ca_actual ca_side pin_expected pin_side
  private_dir "$dir" || return 2
  private_dir "$report" || return 2
  apk="$dir/aiinterview-release.apk"
  sha=$(sha_file "$apk") || return 1
  [[ -f "$dir/apk-sha256.txt" && ! -L "$dir/apk-sha256.txt" &&
     -f "$dir/apk-size.txt" && ! -L "$dir/apk-size.txt" ]] || return 1
  sha_line=$(cat -- "$dir/apk-sha256.txt") || return 1
  size=$(stat -f%z -- "$apk") || return 1
  size_side=$(cat -- "$dir/apk-size.txt") || return 1
  pin_expected=$(read_sha "$PIN") || return 2
  pin_side=$(read_sha "$dir/cert.sha256") || return 1
  ca_actual=$(der_sha "$ca_file") || return 1
  ca_side=$(read_sha "$dir/ca.sha256") || return 1
  [[ "$sha_line" == "$sha  aiinterview-release.apk" && "$size" == "$size_side" &&
     "$pin_expected" == "$pin_side" && "$pin_expected" == "$PAIR_PIN" && "$ca_actual" == "$ca_side" ]] || return 1
  select_content_manifest "$version" || return $?
  "$RPY" -E "$ROOT/scripts/verify-release-apk.py" "$TOOLS" "$apk" \
    "$report" "$ca_file" "$pin_expected" "$version" --android-manifest "$ANDROID_MANIFEST" --android-manifest-sha256 "$ANDROID_MANIFEST_SHA" \
    --content-manifest "$CONTENT_SELECTED" --content-manifest-sha256 "$CONTENT_SELECTED_SHA" >"$report/result.log" 2>&1 || return 1
}
```

В P8.7-02 заменить абзац `«Команды: повторить P8.7-00 непосредственно перед копированием»`. Перед каждым fresh/resume в §5 повторить проверку ниже. `TESTED_SHA/TESTED_CA_SHA/TESTED_SIZE` берутся из original pair evidence, сводка R03/R05/M01–M11 подтверждает тот же SHA/CA. Проверки подписи запускаются тем же JDK 17/TOOLS. Файлы `apk-{badging,manifest,signing}.txt` для staging взять из `pub_verify` после PASS.

```bash
verify_dir="$CAND"
if [[ "$PUBLICATION_MODE" == resume ]]; then
  verify_dir=$("$RPY" -E "$ROOT/scripts/p8-publish-release.py" inspect-resume \
    "$APPROVED_ARTIFACT_PARENT" "$PRIVATE_DIR" "$CAND" "$PRIVATE_DIR" "$PRIVATE_DIR" \
    "$TESTED_SHA" "$TESTED_SIZE" "$PAIR_PIN" "$TESTED_CA_SHA") || exit $?
fi
main_tls_gate || exit $?
current_ca=$(read_sha "$MAIN_TLS_EVIDENCE/ca.sha256") || exit 1
current_sha=$(sha_file "$verify_dir/aiinterview-release.apk") || exit 1
current_size=$(stat -f%z -- "$verify_dir/aiinterview-release.apk") || exit 1
[[ "$current_ca" == "$TESTED_CA_SHA" && "$current_sha" == "$TESTED_SHA" &&
   "$current_size" == "$TESTED_SIZE" ]] || exit 1
pub_verify=$(mktemp -d "$PRIVATE_DIR/prepublish.XXXXXX") || exit 2
if [[ "$verify_dir" == "$CAND" ]]; then
  verify_candidate "$verify_dir" "$V" "$pub_verify" "$MAIN_TLS_EVIDENCE/ca.crt" || exit $?
else
  [[ "$PUBLICATION_MODE" == resume && "$verify_dir" == "$APPROVED_ARTIFACT_PARENT/apk" ]] || exit 2
  verify_release_directory "$verify_dir" "$V" "$pub_verify" "$MAIN_TLS_EVIDENCE/ca.crt" || exit $?
fi
printf '%s\n' "$verify_dir" "$current_sha" | seal_once "$pub_verify/verified-source.txt" || exit 2
```

Для M01 после boot clean N+1 и R05 clean login, до регистрации C, предложить автономный probe готовности на Android. Он не меняет APK, системный trust store и настройки origin. Создать `P8TlsReady.java` и DEX только внутри свежего `$PRIVATE_DIR/avd-tls.XXXXXX`. Использовать зафиксированные JDK 17, android-35.jar и d8 build-tools 36.0.0. На AVD передать один публичный CA из успешного TLS снимка, peer pin того же TLS gate и обращаться к §10.0.2.2`. Для обоих профилей выполнять с соответствующим evidence, отдельно от реальных UI health/API запросов. При неизвестной совместимости `app_process` на образе проверить пробу в исполнении, недоступность обязательного Android evidence — BLOCKED M01.

```java
import java.io.ByteArrayOutputStream;
import java.io.FileInputStream;
import java.io.InputStream;
import java.net.Proxy;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.cert.Certificate;
import java.security.cert.CertificateFactory;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.TrustManagerFactory;
import org.json.JSONObject;

public final class P8TlsReady {
    public static void main(String[] args) throws Exception {
        int port = Integer.parseInt(args[0]);
        KeyStore trust = KeyStore.getInstance(KeyStore.getDefaultType());
        trust.load(null, null);
        try (InputStream input = new FileInputStream(args[1])) {
            Certificate ca = CertificateFactory.getInstance("X.509").generateCertificate(input);
            trust.setCertificateEntry("p8-ca", ca);
        }
        TrustManagerFactory factory = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
        factory.init(trust);
        SSLContext context = SSLContext.getInstance("TLS");
        context.init(null, factory.getTrustManagers(), null);
        URL url = new URL("https://10.0.2.2:" + port + "/health/ready");
        HttpsURLConnection conn = (HttpsURLConnection) url.openConnection(Proxy.NO_PROXY);
        conn.setSSLSocketFactory(context.getSocketFactory());
        conn.setInstanceFollowRedirects(false);
        conn.setConnectTimeout(5000);
        conn.setReadTimeout(5000);
        try {
            if (conn.getResponseCode() != 200) throw new IllegalStateException("readiness HTTP");
            byte[] fingerprint = MessageDigest.getInstance("SHA-256")
                    .digest(conn.getServerCertificates()[0].getEncoded());
            StringBuilder hex = new StringBuilder();
            for (byte b : fingerprint) hex.append(String.format("%02x", b & 255));
            if (!hex.toString().equals(args[2])) throw new IllegalStateException("peer leaf differs");
            try (InputStream body = conn.getInputStream()) {
                ByteArrayOutputStream bytes = new ByteArrayOutputStream();
                for (int next; (next = body.read()) != -1; ) {
                    if (bytes.size() >= 4096) throw new IllegalStateException("readiness body limit");
                    bytes.write(next);
                }
                if (!new JSONObject(new String(bytes.toByteArray(), StandardCharsets.UTF_8))
                        .getString("status").equals("ok")) {
                    throw new IllegalStateException("readiness status");
                }
            }
            System.out.println("PASS AVD readiness 200, peer_leaf_sha256=" + hex);
        } finally {
            conn.disconnect();
        }
    }
}
```

```bash
select_qa_avd "$clean_avd" "$clean_port" || exit 2
# probe_dir — свежий приватный каталог с P8TlsReady.java, cert_gate — TLS evidence профиля.
test -x "$TOOLS/d8" || exit 2
android_jar="$ANDROID_HOME/platforms/android-35/android.jar"
test -f "$android_jar" || exit 2
ca_for_probe=$(der_sha "$cert_gate/ca.crt") || exit 1
[[ "$ca_for_probe" == "$TESTED_CA_SHA" ]] || exit 1
leaf_for_probe=$(leaf_sha "$cert_gate/server.crt") || exit 1
"$JAVA_HOME/bin/javac" --release 8 -classpath "$android_jar" -d "$probe_dir" \
  "$probe_dir/P8TlsReady.java" || exit 2
"$TOOLS/d8" --min-api 24 --lib "$android_jar" --output "$probe_dir" \
  "$probe_dir/P8TlsReady.class" || exit 2
[[ "$profile_port" =~ ^[1-9][0-9]{0,4}$ ]] && (( profile_port <= 65535 )) || exit 2
remote_tag=$(openssl rand -hex 6) || exit 2
remote="/data/local/tmp/p8-tls-$remote_tag"
[[ "$remote" =~ ^/data/local/tmp/p8-tls-[a-f0-9]{12}$ ]] || exit 2
"$ADB" -s "$serial" shell mkdir "$remote" || exit 2
"$ADB" -s "$serial" push "$probe_dir/classes.dex" "$remote/classes.dex" || exit 2
"$ADB" -s "$serial" push "$cert_gate/ca.crt" "$remote/ca.crt" || exit 2
"$ADB" -s "$serial" shell \
  "CLASSPATH=$remote/classes.dex app_process /system/bin P8TlsReady $profile_port $remote/ca.crt $leaf_for_probe" \
  >"$probe_dir/avd-ready.log" || exit 1
grep -Fxq "PASS AVD readiness 200, peer_leaf_sha256=$leaf_for_probe" "$probe_dir/avd-ready.log" || exit 1
"$ADB" -s "$serial" shell rm "$remote/classes.dex" "$remote/ca.crt" || exit 2
"$ADB" -s "$serial" shell rmdir "$remote" || exit 2
```

> Перед командой `adb shell` проверить `profile_port` как числовой порт 1…65535 из `cert_gate`. Зафиксировать окно каждого probe и корреляцию `GET /health/ready` с тем же TLS proxy. При остановке сохранить диагностику своего временного каталога и адресно завершить уборку только на том же clean AVD. UI `/health/live`, отрицательный HTTP и регистрация/consent/login остаются обязательными M01.

**Матрица.** R01 указывает DER SHA встроенного CA обеих сборок. R03/R05 и преамбула M требуют тот же SHA N+1, DER CA и источник TLS evidence. В R04 повторный verifier и main TLS/LAN по тому же SHA из раздела 5. В M01 заменить общий `«health 200»` на `«строгий UI health /health/live, /health/ready с clean AVD под тем же доверенным CA на controlled/main и Android-запросы в proxy trace»`. В разделе 7 заменить старые подстановки proxy на явный `controlled_tls_gate`, который валидирует identity и проверяет exit каждого обязательного шага.

**Чек-лист.** P8.7-00 — точный bind, один CA, TLS+/TLS−, readiness, DER выданного и дискового leaf. P8.6-01 — повтор main gate перед каждым build. P8.7-01/P8.5-01 — controlled gate под CA N+1 перед тестами и после изменений стенда, SHA/CA каждой фазы. P8.7-02 — текущий main gate и verifier. Будущие негативы: второй PEM, прежний live leaf, чужой project/service, неверный SAN/CA и ошибка `ps` в cleanup M11. [Проверка одного PEM](../../scripts/verify-apk.py#L51) · [Compose](../../infra/compose.yaml#L221)

## 5. R04, публикация с возобновлением и подтверждение передачи

**План.** Заменить строку P8.7-02 в таблице зависимостей, `«Зависимости»`, `«Алгоритм»`, `«Ожидается»`, `«Артефакты»` и `«Публикация»`, а также первый абзац `«Приёмка»` в соответствии с §10 и следующим текстом. Удалить обе формулы `«проверен по R01–R05»` / `«R01–R05 PASS до публикации»`. Список критериев P9 сохранить. В cleanup применять новое правило владельцев controlled из §10.

> Предпубликационный вход — PASS R01/R02/R03/R05, все обязательные A/I/M с применимым evidence, подтверждённые A07 и принятое решение владельца об историческом budget FAIL, повторный main TLS/LAN gate и verifier для SHA N+1, согласованный защищённый канал. R04 PASS ставится после атомарной публикации и фактической передачи APK с тем же SHA и инструкции. Хранить private intent, доказательства свежего verifier, факт rename/итоговый SHA и обезличенную квитанцию канала либо подтверждение владельца, связывающее доставку с SHA. Honor и реальный перенос secure storage остаются P9.

После §4 выполнить предлагаемый ниже приватный helper. `PUBLICATION_MODE=fresh` допускается только при свободном конечном пути и отсутствии intent текущей попытки. `resume` требует тот же intent, ту же пару и повторный gate §4. `TESTED_SHA/TESTED_SIZE/TESTED_CA_SHA` и ожидаемый pin уже сверены с pair evidence. `APPROVED_ARTIFACT_PARENT` — заранее утверждённый `$ROOT/experiments/p8/artifacts`; проверить канонический путь и 0700. `publication-intent.json` создаётся до rename. `publication-done.json` фиксирует момент проверки опубликованного каталога. Перед вызовом повторно сверить текущий CA отдельным присваиванием с проверкой exit.

```bash
parent="$ROOT/experiments/p8/artifacts"
[[ "$parent" == "$APPROVED_ARTIFACT_PARENT" && -d "$parent" && ! -L "$parent" ]] || exit 2
private_dir "$parent" || exit 2
final="$parent/apk"
if [[ "$PUBLICATION_MODE" == fresh ]]; then
  [[ ! -e "$final" && ! -L "$final" ]] || exit 2
fi
current_ca=$(der_sha "$ROOT/.local/tls/ca.crt") || exit 1
[[ "$current_ca" == "$TESTED_CA_SHA" ]] || exit 1
pin_from_evidence="$PAIR_PIN"
"$RPY" -E "$ROOT/scripts/p8-publish-release.py" "$PUBLICATION_MODE" "$parent" "$PRIVATE_DIR" \
  "$CAND" "$pub_verify" "$MAIN_TLS_EVIDENCE" "$TESTED_SHA" "$TESTED_SIZE" \
  "$pin_from_evidence" "$TESTED_CA_SHA" || exit $?
```

Предлагаемый `scripts/p8-publish-release.py` для будущего implementation. Функции записи создают журналы атомарно без перезаписи intent. Evidence свежего gate проверяется вызывающим блоком §4 и связывается с intent через зафиксированные каталоги. `fresh` берёт три отчёта только из `pub_verify`. При прерывании после rename уже имеющееся намерение связывает `final` с устройством и inode stage. После возобновления свежие отчёты остаются дополнительным evidence, а сравнение staged файлов выполняется с хешами исходного intent.

```python
import ctypes
import errno
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

APK = "aiinterview-release.apk"
REPORTS = {"apk-badging.txt", "apk-manifest.txt", "apk-signing.txt"}
SIDECARS = {"apk-sha256.txt", "apk-size.txt", "cert.sha256", "ca.sha256"}
ALLOWLIST = REPORTS | SIDECARS | {APK}


def exists(path):
    return os.path.lexists(path)


def utc():
    return datetime.now(timezone.utc).isoformat()


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def identity(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("directory identity or mode")
    return [info.st_dev, info.st_ino]


def check_release(path, expected):
    identity(path)
    entries = {p.name: p for p in path.iterdir()}
    if set(entries) != ALLOWLIST:
        raise ValueError("publication allowlist")
    for p in entries.values():
        st = p.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) != 0o600:
            raise ValueError("publication file type or mode")
    fields = {
        "apk-sha256.txt": expected["sha"] + "  " + APK + "\n",
        "apk-size.txt": str(expected["size"]) + "\n",
        "cert.sha256": expected["pin"] + "\n",
        "ca.sha256": expected["ca"] + "\n",
    }
    if any(entries[name].read_text() != value for name, value in fields.items()):
        raise ValueError("publication metadata")
    if entries[APK].stat().st_size != expected["size"] or sha(entries[APK]) != expected["sha"]:
        raise ValueError("publication APK bytes")
    return {name: sha(entries[name]) for name in sorted(ALLOWLIST)}


def journal(path, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        json.dump(data, handle, sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        # Atomic publication of the record, preserving any existing record.
        os.link(temp, path)
    finally:
        temp.unlink()


def rename_exclusive(stage, final):
    rename = ctypes.CDLL(None, use_errno=True).renamex_np
    rename.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(os.fsencode(stage), os.fsencode(final), 0x00000004):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def read_journal(path):
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) != 0o600:
        raise ValueError("invalid private journal")
    return json.loads(path.read_text())


def load_intent():
    intent = read_journal(intent_path)
    stage = Path(intent["stage"])
    if (intent["attempt"] != str(attempt) or intent["final"] != str(final)
            or stage.parent != parent or not re.fullmatch(r"\.apk-stage\.[A-Za-z0-9_]+", stage.name)
            or intent["expected"] != expected or intent["gate"] != "PASS"):
        raise ValueError("publication intent mismatch")
    return intent, stage


def existing_final(intent, stage):
    if not exists(final):
        return False
    st = final.lstat()
    if (exists(stage) or not stat.S_ISDIR(st.st_mode)
            or final.resolve() != final or [st.st_dev, st.st_ino] != intent["identity"]):
        raise SystemExit(2)
    if check_release(final, expected) != intent["files"]:
        raise ValueError("published directory drift")
    return True


mode, parent_arg, attempt_arg, candidate_arg, report_arg, tls_arg, apk_sha, size, pin, ca = sys.argv[1:]
parent, attempt, candidate, report, tls = map(Path, (parent_arg, attempt_arg, candidate_arg, report_arg, tls_arg))
final = parent / "apk"
intent_path = attempt / "publication-intent.json"
done_path = attempt / "publication-done.json"
expected = {"sha": apk_sha, "size": int(size), "pin": pin, "ca": ca}
if sys.platform != "darwin" or any(p != p.resolve() for p in (parent, attempt, candidate, report, tls)):
    sys.exit(2)
if not all(re.fullmatch(r"[a-f0-9]{64}", s) for s in (apk_sha, pin, ca)):
    sys.exit(2)
identity(parent)
identity(attempt)
try:
    if mode == "inspect-resume":
        if not exists(intent_path):
            raise SystemExit(2)
        intent, stage = load_intent()
        if existing_final(intent, stage):
            print(final)
        else:
            if not exists(stage) or exists(done_path):
                raise SystemExit(2)
            if identity(stage) != intent["identity"] or check_release(stage, expected) != intent["files"]:
                raise ValueError("staging drift")
            print(candidate)
        raise SystemExit(0)
    verified_source = (report / "verified-source.txt").read_text().splitlines()
    gate_ca = (tls / "ca.sha256").read_text().strip()
    if gate_ca != ca or verified_source not in ([str(candidate), apk_sha], [str(final), apk_sha]):
        raise ValueError("resume verifier source or trust")
    if mode == "fresh":
        if exists(final) or exists(intent_path) or exists(done_path):
            sys.exit(2)
        if verified_source != [str(candidate), apk_sha]:
            raise ValueError("fresh verifier source")
        stage = Path(tempfile.mkdtemp(prefix=".apk-stage.", dir=parent))
        print(f"publication staging={stage}", flush=True)
        try:
            for name in sorted(ALLOWLIST):
                source = (report if name in REPORTS else candidate) / name
                if source.is_symlink() or not source.is_file():
                    raise ValueError("publication source file")
                shutil.copyfile(source, stage / name)
                (stage / name).chmod(0o600)
            hashes = check_release(stage, expected)
        except (OSError, ValueError):
            print("FAIL stage copy/validation, staging retained", file=sys.stderr)
            sys.exit(1)
        intent = {
            "attempt": str(attempt), "stage": str(stage), "final": str(final),
            "identity": identity(stage), "expected": expected, "files": hashes,
            "utc": utc(), "gate": "PASS", "tls": str(tls), "verifier": str(report),
        }
        journal(intent_path, intent)
    elif mode == "resume":
        if not exists(intent_path):
            sys.exit(2)
        intent, stage = load_intent()
        intended_source = final if existing_final(intent, stage) else candidate
        if verified_source != [str(intended_source), apk_sha]:
            raise ValueError("publication state changed after verifier")
    else:
        sys.exit(2)

    if (intent["attempt"] != str(attempt) or intent["final"] != str(final)
            or stage.parent != parent or not re.fullmatch(r"\.apk-stage\.[A-Za-z0-9_]+", stage.name)
            or intent["expected"] != expected or intent["gate"] != "PASS"):
        raise ValueError("publication intent mismatch")

    if exists(final):
        if exists(stage):
            sys.exit(2)
        st = final.lstat()
        if not stat.S_ISDIR(st.st_mode) or [st.st_dev, st.st_ino] != intent["identity"]:
            sys.exit(2)
    else:
        if not exists(stage) or exists(done_path):
            sys.exit(2)
        if identity(stage) != intent["identity"] or check_release(stage, expected) != intent["files"]:
            raise ValueError("staging drift")
        rename_exclusive(stage, final)

    if identity(final) != intent["identity"] or check_release(final, expected) != intent["files"]:
        raise ValueError("published directory drift")
    done = {"identity": intent["identity"], "expected": expected, "final": str(final),
            "verified_utc": utc(), "verifier": str(report), "tls": str(tls)}
    if exists(done_path):
        old = read_journal(done_path)
        if any(old[key] != done[key] for key in ("identity", "expected", "final")):
            raise ValueError("publication journal drift")
    else:
        journal(done_path, done)
    print(f"PASS publication sha={apk_sha}")
except OSError as exc:
    print(f"BLOCKED publication errno={exc.errno}", file=sys.stderr)
    sys.exit(2 if exc.errno != errno.EIO else 1)
except (ValueError, KeyError) as exc:
    print(f"FAIL publication validation: {type(exc).__name__}", file=sys.stderr)
    sys.exit(1)
```

> Если stage сохранился и final свободен, пройти свежий TLS/verifier по исходному CAND, повторно проверить intent, хеш каждого файла и inode, затем выполнить exclusive rename. Если stage исчез и final соответствует intent по device/inode и хешам всего allowlist, verifier запускается над `final`, даже если исходный CAND недоступен. Состояние проверяется снова непосредственно до записи `publication-done`. Если прервались до intent, частичный staging хранить с диагностикой. При свободном final подготовить новый полный staging. Чужой final, symlink или утраченный intent — BLOCKED. Изменение проверяемого содержимого собственного stage/final — FAIL. Для передачи сохранить SHA, свежие verifier/TLS evidence именно этого resume и квитанцию. При повторе проверить по квитанции, не произошла ли уже передача. Недоступный канал после rename блокирует R04, опубликованный файл сохраняется. При смене CA остановить передачу, старый каталог сохраняется до решения о пути новой публикации. В будущей изолированной проверке покрыть коллизию, symlink, прерывание до и после rename, корректный final без CAND, подмену inode/отчёта/CA и отсутствие повторного копирования.

**Матрица.** Заменить строку R04.

```markdown### Неопределённый исход передачи R04

До первой отправки оператор создаёт через `seal_once "$PRIVATE_DIR/delivery-intent.txt"` приватную запись: стабильный ID операции, идентификатор получателя и канала, `TESTED_SHA`, SHA актуальных TLS/verifier receipts, UTC. Отправка начинается только после проверки записи и SHA `final`. Канал должен поддерживать поиск по ID либо владелец подтверждает получение с теми же ID и SHA. После подтверждения создать неизменяемый `delivery-confirmed.txt` с источником подтверждения и SHA свежих receipts. При обрыве после начала отправки отсутствие подтверждения означает **UNKNOWN**, а не отказ доставки: повторная отправка запрещена до сверки канала или владельца. Подтверждённое отсутствие доставки фиксируется отдельной записью со ссылкой на проверку; только после неё допускается новый ID отправки. Невозможность сверки — BLOCKED R04. При любом resume после `publication-done` повторить TLS/verifier и связать их SHA с подтверждением либо новой разрешённой операцией. R04 PASS только после доказанной доставки.


| R04 | TLS/LAN, публикация и передача | P8.7-02, Mac, защищённый канал владельца | До rename PASS R01/R02/R03/R05 и обязательных A/I/M, учтены закрытый A07 и принятое решение по инциденту, повторены main TLS/LAN и verifier для того же SHA/CA N+1, канал согласован. Проверенный allowlist и intent, exclusive rename с проверяемым resume. PASS после передачи этого APK, SHA и инструкции владельцу с квитанцией или подтверждением | TLS/CA/SHA mismatch или изменение собственных файлов → FAIL. Коллизия, отсутствующий допуск или канал → BLOCKED. Honor и secure storage между устройствами → P9 |
```

**Чек-лист.** Заменить открытый пункт P8.7-02.

```markdown
- [ ] **P8.7-02** — до публикации PASS R01/R02/R03/R05 и обязательных A/I/M, закрытый A07 и принятое решение владельца по инциденту. Повторить TLS/LAN и verifier на SHA N+1 с текущим CA, согласовать защищённый канал. Полный allowlist, SHA и device/inode сохранить в intent до exclusive rename. При прерывании сверить intent со stage/final. R04 PASS после подтверждённой передачи этого APK, SHA и инструкции. Honor, secure storage между устройствами, STT corpus/180 s, экспертная оценка P5 и первоисточники всех 396 вопросов остаются P9.
```

## 6. Отдельные AVD, сохранение сессии и проверяемый возврат bmgr

**План.** В P8.7-01 заменить зависимости и команды до заголовка `«Изоляция Android backup и secure storage»`. Использовать функции `create_qa_avd/start_qa_avd/stop_qa_avd` из P8.5-00 в отдельной release-сессии Bash, после SDK-настроек P8.5-00. Для их вызова не подключать stage-4 AVD env и хелперы. В P8.5-00 заменить `«для R03 и M01–M11»` на `«для R03 update, R05 backup и M02–M11»` и после `«для отдельного clean N+1»` добавить `«R03 clean, R05 clean login и единственный M01»`. Новые release/clean AVD и данные сохраняются. При конфликте порта выбрать другой свободный чётный порт и его соседний +1. Остальные AVD исключить по имени и serial до любых действий.

```bash
PKG=dev.redcollar.aiinterview
avd_id=$(openssl rand -hex 4)
release_avd="aiinterview-p8-release-$avd_id"
clean_avd="aiinterview-p8-clean-$avd_id"
: "${release_port:=5562}" "${clean_port:=5564}"
[[ "$release_port" != "$clean_port" ]] || exit 2
port_clear() {
  local pid rc=0
  pid=$(lsof -nP -tiTCP:"$1" -sTCP:LISTEN 2>"$PRIVATE_DIR/avd-port-stderr.log") || rc=$?
  [[ ! -s "$PRIVATE_DIR/avd-port-stderr.log" && -z "$pid" && "$rc" == 1 ]] || return 2
}
avd_ports_clear() {
  local port=$1 inventory
  [[ "$port" =~ ^[1-9][0-9]{3,4}$ ]] || return 2
  (( port >= 5554 && port < 5682 && port % 2 == 0 )) || return 2
  inventory=$("$ADB" devices) || return 2
  if awk -v s="emulator-$port" '$1==s {seen=1} END{exit !seen}' <<<"$inventory"; then
    return 2
  fi
  port_clear "$port" && port_clear "$((port + 1))" || return 2
}

select_qa_avd() {
  local expected=$1 port=$2 actual boot abi sdk state
  serial="emulator-$port"
  state=$("$ADB" -s "$serial" get-state) || return 2
  [[ "$state" == device ]] || return 2
  actual=$("$ADB" -s "$serial" emu avd name | sed -n '1p' | tr -d '\r') || return 2
  boot=$("$ADB" -s "$serial" shell getprop sys.boot_completed | tr -d '\r') || return 2
  abi=$("$ADB" -s "$serial" shell getprop ro.product.cpu.abi | tr -d '\r') || return 2
  sdk=$("$ADB" -s "$serial" shell getprop ro.build.version.sdk | tr -d '\r') || return 2
  [[ "$actual" == "$expected" && "$boot" == 1 && "$abi" == arm64-v8a && "$sdk" == 35 ]] || return 2
  printf '%s %s boot=%s abi=%s api=%s\n' "$actual" "$serial" "$boot" "$abi" "$sdk"
}
require_clean() {
  local packages
  packages=$("$ADB" -s "$serial" shell pm list packages "$PKG") || return 2
  packages=${packages//$'\r'/}
  if [[ -n "$packages" ]]; then
    awk '!/^package:[A-Za-z0-9_.]+$/ {bad=1} END{exit bad}' <<<"$packages" || return 2
  fi
  case $'\n'"$packages"$'\n' in
    *$'\n'"package:$PKG"$'\n'*) return 1 ;;
  esac
}
installed_version() {
  "$ADB" -s "$serial" shell dumpsys package "$PKG" |
    tr -d '\r' |
    awk -v expected="$1" '/versionCode=/ && !seen++ {ok=($1=="versionCode=" expected)} END{exit !ok}'
}
launch_qa() {
  "$ADB" -s "$serial" shell monkey -p "$PKG" -c android.intent.category.LAUNCHER 1
}
record_avd() {
  select_qa_avd "$1" "$2" || return 2
  printf '%s %s %s\n' "$1" "$2" "$serial" >>"$PRIVATE_DIR/release-avds.txt" || return 2
}
stop_release_avd() {
  local expected=$1 port=$2 recorded_pid args actual
  select_qa_avd "$expected" "$port" || return 2
  grep -Fxq "$expected $port $serial" "$PRIVATE_DIR/release-avds.txt" || return 2
  if [[ "${name:-}" == "$expected" && "${emu_pid:-}" =~ ^[0-9]+$ ]] &&
      jobs -p | awk -v pid="$emu_pid" '$1==pid {ok=1} END{exit !ok}'; then
    recorded_pid="$emu_pid"
  else
    recorded_pid=$(lsof -nP -tiTCP:"$port" -sTCP:LISTEN) || return 2
    [[ "$recorded_pid" =~ ^[0-9]+$ ]] || return 2
    args=$(ps -p "$recorded_pid" -o args=) || return 2
    [[ "$args" == *"$expected"* && "$args" == *"$port"* ]] || return 2
  fi
  kill -0 "$recorded_pid" || return 2
  actual=$("$ADB" -s "$serial" emu avd name | sed -n '1p' | tr -d '\r') || return 2
  [[ "$actual" == "$expected" ]] || return 2
  "$ADB" -s "$serial" emu kill || return 2
  for _ in {1..30}; do
    if avd_ports_clear "$port"; then return 0; fi
    sleep 1 || return 2
  done
  return 2
}
# pair evidence (§3) has already supplied expected hashes and version codes.
base_check=$(sha_file "$BASE/aiinterview-release.apk") || exit 1
cand_check=$(sha_file "$CAND/aiinterview-release.apk") || exit 1
[[ "$base_check" == "$BASE_SHA" && "$cand_check" == "$TESTED_SHA" ]] || exit 1
cmp "$BASE/cert.sha256" "$CAND/cert.sha256" || exit 1
cmp "$BASE/ca.sha256" "$CAND/ca.sha256" || exit 1
controlled_tls_gate || exit $?
avd_ports_clear "$release_port" || exit 2
create_qa_avd "$release_avd"
start_qa_avd "$release_avd" "$release_port"
record_avd "$release_avd" "$release_port"
require_clean
"$ADB" -s "$serial" install "$BASE/aiinterview-release.apk" >"$PRIVATE_DIR/R03-install-n.txt" 2>&1
installed_version "$N"
launch_qa
```

> На N сохранить controlled origin, зарегистрировать синтетического A, принять consent и открыть тренировку. Зафиксировать активного пользователя, endpoint, interview UUID, item UUID/ordinal, отличимый локальный черновик и исходные counts Answer/job для того же item. Ввести черновик, уйти Home, дождаться сохранения. N служит подготовкой R03. Формальный M01 относится к SHA N+1.

```bash
select_qa_avd "$release_avd" "$release_port"
installed_version "$N"
cand_check=$(sha_file "$CAND/aiinterview-release.apk") || exit 1
[[ "$cand_check" == "$TESTED_SHA" ]] || exit 1
"$ADB" -s "$serial" install -r "$CAND/aiinterview-release.apk" >"$PRIVATE_DIR/R03-update.txt" 2>&1
installed_version "$V"
"$ADB" -s "$serial" shell am force-stop "$PKG"
launch_qa
```

> После холодного запуска без ввода учётных данных открыть профиль A и продолжить прежнюю тренировку. Сверить endpoint, пользователя, оба UUID, ordinal и уникальный черновик в UI. Из probe сравнить точные множества ID Answer и Job для одного item до/после, включая пустые списки. Сохранить только boolean равенства черновика и обезличенный кадр. Допускается штатное обновление токенов. Ручной login до снятия evidence означает FAIL. Ошибка ADB, неверный формат `pm` или отсутствие чистого AVD — BLOCKED. При наличии пакета выбрать новый выделенный AVD. Неверный versionCode, несовместимая подпись и потеря состояния — FAIL. В R03 приложить результаты adb, package/code, SHA двух APK, общий pin, DER CA и обезличенные UI/ORM evidence с именем AVD.

В блоке `«Изоляция Android backup и secure storage»` выполнить следующий subshell до остановки release AVD со всё ещё живой подтверждённой сессией A. Событие, которое не может обработать trap, требует сверить identity и восстановить по сохранённому before-evidence до stop или следующих действий.

```bash
(
  set -euo pipefail
  select_qa_avd "$release_avd" "$release_port" || exit 2
  bm() { "$ADB" -s "$serial" shell bmgr "$@" | tr -d '\r'; }
  selected_transport() {
    awk '$1=="*" {n++; t=$2} END {if(n!=1 || !length(t)) exit 2; print t}' <<<"$1"
  }
  old_list=$(bm list transports) || exit 2
  old_transport=$(selected_transport "$old_list") || exit 2
  old_enabled=$(bm enabled) || exit 2
  case "$old_enabled" in
    'Backup Manager currently enabled') old_flag=true ;;
    'Backup Manager currently disabled') old_flag=false ;;
    *) exit 2 ;;
  esac
  target=com.android.localtransport/.LocalTransport
  awk -v t="$target" '$1==t || ($1=="*" && $2==t) {ok=1} END{exit !ok}' <<<"$old_list" || exit 2
  printf '%s\n%s\n' "$old_transport" "$old_enabled" >"$PRIVATE_DIR/R05-bmgr-before.txt"
  restore_bmgr() {
    local status=$? restore_failed=0 after_list= after_enabled= after_transport=
    trap - EXIT
    if select_qa_avd "$release_avd" "$release_port"; then
      bm transport "$old_transport" >/dev/null || restore_failed=1
    else restore_failed=1; fi
    if select_qa_avd "$release_avd" "$release_port"; then
      bm enable "$old_flag" >/dev/null || restore_failed=1
      after_list=$(bm list transports) || restore_failed=1
      after_enabled=$(bm enabled) || restore_failed=1
      after_transport=$(selected_transport "$after_list") || restore_failed=1
    else restore_failed=1; fi
    printf '%s\n%s\n' "$after_transport" "$after_enabled" >"$PRIVATE_DIR/R05-bmgr-after.txt"
    cmp -s "$PRIVATE_DIR/R05-bmgr-before.txt" "$PRIVATE_DIR/R05-bmgr-after.txt" || restore_failed=1
    if [ "$restore_failed" = 1 ]; then
      printf 'restore=BLOCKED probe_exit=%s\n' "$status" >"$PRIVATE_DIR/R05-restore.txt"
      exit 2
    fi
    printf 'restore=PASS probe_exit=%s\n' "$status" >"$PRIVATE_DIR/R05-restore.txt"
    exit "$status"
  }
  trap restore_bmgr EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  bm enable true || exit 2
  bm transport "$target" || exit 2
  current_list=$(bm list transports) || exit 2
  current_transport=$(selected_transport "$current_list") || exit 2
  [[ "$current_transport" == "$target" ]] || exit 2
  backup_rc=0
  bm backupnow "$PKG" >"$PRIVATE_DIR/R05-backupnow.txt" 2>&1 || backup_rc=$?
  printf 'backup_rc=%s\n' "$backup_rc" >"$PRIVATE_DIR/R05-backup-status.txt"
  if grep -Fxq "Package $PKG with result: Success" "$PRIVATE_DIR/R05-backupnow.txt"; then exit 1; fi
  [[ "$backup_rc" == 0 ]] || exit 2
  grep -Fxq "Package $PKG with result: Backup is not allowed" "$PRIVATE_DIR/R05-backupnow.txt" || exit 2
)
```

После проверки backup на release AVD добавить последовательность. Перед каждым UI/ADB блоком заново вызвать `select_qa_avd`. При прерывании сверить конфигурацию AVD по `release-avds.txt` и текущее состояние до продолжения, не выводя credentials.

Перед clean фазой использовать единственный stop ниже. В тексте P8.5-00 сослаться на этот адресный helper для release/clean вместо условного вызова старого `stop_qa_avd`. Обе ветки проверяют PID и повторно считывают имя непосредственно перед `emu kill`, независимо от `errexit`. После выхода проверяется исчезновение serial и освобождение обоих портов. При неподтверждённой идентичности AVD сохраняется. Будущая проверка с ADB-заглушкой возвращает чужое имя или disconnect между первым select и последним вызовом, включая вызов `helper || …`: `emu kill` вызывается ноль раз. Штатный child и адресный resume завершают только подтверждённый AVD.

```bash
stop_release_avd "$release_avd" "$release_port"
avd_ports_clear "$clean_port" || exit 2
create_qa_avd "$clean_avd"
start_qa_avd "$clean_avd" "$clean_port"
record_avd "$clean_avd" "$clean_port"
require_clean
cand_check=$(sha_file "$CAND/aiinterview-release.apk") || exit 1
[[ "$cand_check" == "$TESTED_SHA" ]] || exit 1
"$ADB" -s "$serial" install "$CAND/aiinterview-release.apk" >"$PRIVATE_DIR/R03-install-clean.txt" 2>&1
installed_version "$V"
launch_qa
# После появления login, до действий M01.
"$ADB" -s "$serial" exec-out screencap -p >"$PRIVATE_DIR/R05-clean-login.png"
```

> На clean AVD выполнить M01 с отдельным синтетическим аккаунтом C. Для A/B кейсов аккаунт C не используется. После M01 сверить SHA N+1, записать clean AVD/serial, CA и приложить протокол. Остановить clean, вновь запустить release, подтвердить его имя/serial и закрыть тренировку A штатным UI. M02–M11 идут под A/B на release AVD. При FAIL/BLOCKED по R05 сохранить первичный результат и отдельно состояние восстановления. Не засчитывать принятый backup как PASS, даже если восстановление настроек требует дополнительной диагностики.

**Матрица.** В R03 заменить `«сохраняет сессию и черновик»` на `«после cold launch без credentials доступны прежний профиль, endpoint, interview/item UUID, ordinal и уникальный draft, новых Answer/job до submit нет»`. R05 дополнить `«backupnow на release AVD с живой сессией A, перечитать выбранный transport и enabled и сверить с исходными, login на clean до M01»`. В строке и карточке M01 поставить `«единственный полный прогон на clean N+1 в P8.7-01, аккаунт C, SHA/CA и AVD/serial; зачёт в P8.5-01 по ссылке на этот протокол»`. В шаге 2 M01 заменить имя `P8 QA A` на `P8 QA C`. В общей преамбуле уточнить, что исходное состояние release A относится к M02–M11. В P8.5-01 плана заменить вводное `«использовать … release AVD и матрицу M01–M11»` на то же правило.

**Чек-лист.** В P8.7-01 записать `«раздельные release/clean AVD, проверка имени/serial/SDK/ABI/boot и кода pm; cold update без ввода credentials, совпадают endpoint/профиль/UUID/ordinal/draft и Answer/job counts; R05 per-package отказ и сверка восстановленных transport/enabled, clean login до M01»`. В P8.5-01 добавить `«M01 берётся из clean N+1 P8.7-01, M02–M11 на release N+1»`.

**Сверка.** Текущие `p8-start-avd.sh/p8-stop-avd.sh` предназначены для host/live. Сохранённый `serial=emulator-5560` не адресует release/clean. На исполнении различать корректный пустой `pm` и отказ ADB/неверный формат, несовместимую подпись/versionCode и потерю сессии/draft, отсутствие LocalTransport, per-package отказ с успешным exit, принятие backup и отказ возврата. При неподтверждённом возврате R05 release AVD оставить живым, старый исход и `restore=BLOCKED` сохранить раздельно. Secure storage восстанавливает токены при запуске, draft привязан к item. [Хелпер](../../.local/p8/p8-start-avd.sh) · [Токены](../../mobile/aiinterview/tokens.py#L73) · [Локальный draft](../../mobile/aiinterview/app.py#L1353)


## 7. M11, изолированное окно Redis и возврат backend/proxy

**План.** В P8.5-01 после инструкции M04 добавить ссылку на два шага карточки M11 ниже и на `controlled_tls_gate` из раздела 4. В `observe_mobile_db.py` после определения `result`, до обхода интервью, добавить IDs только для M11.

```python
    if case == "M11":
        from django.utils import timezone

        result["active_session_ids"] = sorted(str(pk) for pk in
            DeviceSession.objects.filter(
                user=user, revoked_at__isnull=True, expires_at__gt=timezone.now(),
            ).values_list("pk", flat=True))
```

**Матрица.** В шаге 1 M11 после `up proxy` добавить `controlled_tls_gate || exit $?` и сверку сохранённого controlled origin APK до повтора submit. Сохранить draft/Answer/job criteria шагов 1–2. Шаг 3 заменить следующим текстом и блоком.

> На release N+1 подтвердить controlled проект, CA и сохранённый origin. Получить окно без других клиентов и выйти из A до override. Снять DeviceSession A/B в `A-before/B-before`. Для 401 ввести допустимый по формату неправильный пароль. Затем заново ввести верный пароль, отправить в пределах 30 секунд и получить 429. Приложение сбрасывает пароль после запроса и локальной блокировки. Перед промежуточным кликом заново ввести верный пароль, нажать до истечения Retry-After, увидеть конкретное сообщение ожидания сервера или локальной блокировки, удостовериться в отсутствии ошибки валидации. Сохранить UTC с долями секунды, обезличенный кадр сообщения и `blocked_ui=retry_after` в `blocked-ui.txt` без пароля и его длины. Снять A/B `during` после клика до финального входа. После Retry-After + 1 с снова ввести верный пароль, нажать один раз, дождаться 200 и сохранить A/B `after`. В nginx ровно три POST. Невалидный или просроченный клик не засчитывается. Повторять только после возврата Q с новым префиксом.

```bash
(
  set -euo pipefail
  umask 077
  select_qa_avd "$release_avd" "$release_port" || exit 2
  attempt=$(openssl rand -hex 12) || exit 2
  run=$(mktemp -d "$PRIVATE_DIR/M11.XXXXXX") || exit 2
  printf '%s\n' "$attempt" "$TESTED_SHA" "$release_avd" "$serial" "$QA_PROJECT" >"$run/identity.txt" || exit 2
  override="$qa/infra/login-limit-$attempt.yaml"
  [[ ! -e "$override" && ! -L "$override" ]] || exit 2
  cat >"$override" <<YAML
services:
  backend:
    environment:
      RATE_LIMIT_ENABLED: "1"
      RATE_LIMIT_KEY_PREFIX: "aiinterview:p8:m11:$attempt"
      LOGIN_REQUEST_LIMIT: "1"
      LOGIN_RATE_WINDOW_SECONDS: "30"
YAML
  QL=("${Q[@]}" -f "$override")
  rate_config() {
    "$@" exec -T backend python -E -c '
from config import settings
print(int(settings.RATE_LIMIT_ENABLED), settings.RATE_LIMIT_KEY_PREFIX,
      settings.LOGIN_REQUEST_LIMIT, settings.LOGIN_RATE_WINDOW_SECONDS)
'
  }
  now_utc() {
    "$RPY" -E -c 'from datetime import datetime, timezone; print(datetime.now(timezone.utc).isoformat())'
  }
  backend_before=$(compose_id "$QA_PROJECT" backend "${Q[@]}") || exit 2
  proxy_before=$(compose_id "$QA_PROJECT" proxy "${Q[@]}") || exit 2
  before=$(rate_config "${Q[@]}") || exit 2
  printf '%s\n' "$backend_before" "$proxy_before" "$before" >"$run/before.txt" || exit 2
  restore_m11() {
    local status=$? restore_failed=0 backend_rc=0 proxy_rc=0 tls_rc=0 after= new_backend= new_proxy=
    trap - EXIT
    "${Q[@]}" up -d --no-deps --no-build --pull never --force-recreate \
      --wait --wait-timeout 90 backend || backend_rc=$?
    "${Q[@]}" restart proxy || proxy_rc=$?
    if [[ "$backend_rc" == 0 && "$proxy_rc" == 0 ]]; then
      new_backend=$(compose_id "$QA_PROJECT" backend "${Q[@]}") || restore_failed=1
      new_proxy=$(compose_id "$QA_PROJECT" proxy "${Q[@]}") || restore_failed=1
      after=$(rate_config "${Q[@]}") || restore_failed=1
      [[ "$after" == "$before" && "$new_proxy" == "$proxy_before" ]] || restore_failed=1
      controlled_tls_gate || tls_rc=$?
    else restore_failed=1; fi
    [[ "$tls_rc" == 0 ]] || restore_failed=1
    printf 'original_exit=%s backend_rc=%s proxy_rc=%s tls_rc=%s restore_failed=%s backend=%s proxy=%s\n' \
      "$status" "$backend_rc" "$proxy_rc" "$tls_rc" "$restore_failed" "$new_backend" "$new_proxy" \
      >"$run/restore.txt" || exit 2
    [[ "$restore_failed" == 0 ]] || exit 2
    exit "$status"
  }
  trap restore_m11 EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  "${QL[@]}" up -d --no-deps --no-build --pull never --force-recreate --wait --wait-timeout 90 backend
  "${QL[@]}" restart proxy
  active_backend=$(compose_id "$QA_PROJECT" backend "${QL[@]}") || exit 2
  active_proxy=$(compose_id "$QA_PROJECT" proxy "${QL[@]}") || exit 2
  controlled_tls_gate || exit $?
  limited=$(rate_config "${QL[@]}") || exit 2
  [[ "$limited" == "1 aiinterview:p8:m11:$attempt 1 30" ]] || exit 1
  printf '%s\n' "$active_backend" "$active_proxy" "$limited" >"$run/limited.txt" || exit 2
  printf 'Private evidence: %s\n' "$run"
  # Во втором терминале использовать этот run, CASE=M11, EMAIL_FILE A/B,
  # тот же проверенный AVD. До Enter подготовить A-before.json/B-before.json.
  IFS= read -r -p 'Перед первым нажатием Войти нажмите Enter: ' _ </dev/tty || exit 2
  START_UTC=$(now_utc) || exit 2
  printf '%s\n' "$START_UTC" >"$run/start.txt" || exit 2
  # Выполнить 401/429, фактическое блокированное действие с UTC в blocked-utc.txt
  # и blocked.png, снять during, выполнить финальный вход.
  IFS= read -r -p 'Сразу после ответа 200 нажмите Enter: ' _ </dev/tty || exit 2
  END_UTC=$(now_utc) || exit 2
  printf '%s\n' "$END_UTC" >"$run/end.txt" || exit 2
  IFS= read -r -p 'После сохранения A-after.json/B-after.json нажмите Enter: ' _ </dev/tty || exit 2
  "${QL[@]}" logs --since "$START_UTC" --until "$END_UTC" --no-color --no-log-prefix proxy |
    awk '$2=="POST" && $3=="/api/v1/auth/login" {print $1, $2, $3, $4, $5}' >"$run/http.txt"
  awk '
    NR==1 {wrong=$4; first=$1}
    NR==2 {limited=$4; since=$1; delay=$5}
    NR==3 {accepted=$4; after=$1}
    END {
      exit !(NR==3 && wrong==401 && limited==429 && since>=first &&
             since-first<30 && delay~/^[1-9][0-9]*$/ &&
             accepted==200 && after>=since+delay)
    }
  ' "$run/http.txt"
  "$RPY" -E - "$run" <<'PYM11'
from datetime import datetime
import json
from pathlib import Path
import sys

run = Path(sys.argv[1])
http = [line.split() for line in (run / "http.txt").read_text().splitlines()]
utc = datetime.fromisoformat((run / "blocked-utc.txt").read_text().strip())
limited_at, delay = float(http[1][0]), int(http[1][4])
if not (limited_at <= utc.timestamp() < limited_at + delay
        and (run / "blocked.png").stat().st_size > 0
        and (run / "blocked-ui.txt").read_text().strip() == "blocked_ui=retry_after"):
    raise SystemExit("FAIL M11 blocked action evidence")

def ids(user, phase):
    return set(json.loads((run / f"{user}-{phase}.json").read_text())["active_session_ids"])

a0, a1, a2 = (ids("A", phase) for phase in ("before", "during", "after"))
if not (a0 == a1 and a0 <= a2 and len(a2 - a0) == 1
        and ids("B", "before") == ids("B", "during") == ids("B", "after")):
    raise SystemExit("FAIL M11 DeviceSession drift")
print("PASS M11 blocked UI window and DeviceSession sets")
PYM11
)
```

> Записывать время блокированного действия той же командой UTC и прикладывать конкретное состояние disabled или текст ожидания. После прерывания выполнить возврат через основной Q, проверить labels/recreate/TLS/readiness и сохранённый origin до других UI. Записывать исход отдельно от результата восстановления. Синтетически проверить будущий parser для раннего 200, четвёртого POST, отсутствующего Retry-After, выхода времени клика за окно и drift DeviceSession B. Существующее A01/A05 evidence идемпотентности и Retry-After сохраняется. Нарушение контракта, дубли или отсутствие обязательного видимого действия при доступной среде — FAIL. Недоступная изоляция или неподтверждённый возврат — BLOCKED продолжения. Повторять после выяснения причины только с новым префиксом и после возврата Q.

В строку M11 добавить `«обе фазы, повтор после проверенного TLS, 401/429/200 во времени с зафиксированной блокированной попыткой, множества DeviceSession, подтверждённый возврат Q»`.

**Чек-лист.** В P8.5-01 добавить `«M11: новый namespace, обе фазы, UTC заблокированного клика, nginx 401/429/200, DeviceSession A/B и подтверждённый возврат основной конфигурации Q и TLS»`. [Rate limiter](../../backend/apps/common/rate_limit.py#L26) · [Login](../../mobile/aiinterview/api.py#L548)

## 8. M08 с реальной непустой рекомендацией в UI

**План.** В P8.5-01, после блока `observe_mobile_db.py` и до `«Для M01 перед регистрацией…»` добавить фазу подготовки M08. Для существующего controlled проекта предложено добавить отдельную копию fixture и Compose overlay с той же точкой монтирования. Это даёт выбор режима для worker без редактирования текущей копии `$qa/controlled.py`, которую использует в том числе STT fixture. После оценки вернуть worker через основной `Q`. Запускать после M07 и после освобождения стенда этапом 4. Задолженности и UUID других сценариев должны быть закрыты до переключения worker. Использовать один новый training с одним вопросом под A.

```bash
(
  set -euo pipefail
  umask 077
  m08=$(mktemp -d "$qa/m08.XXXXXX")
  "$RPY" -E - "$qa/controlled.py" "$m08/controlled.py" <<'PYWEAK'
import sys
from pathlib import Path

source, dest = map(Path, sys.argv[1:])
text = source.read_text()
needle = "            else:\n                result = evaluation_payload((2, 2, 2, 2))\n"
if text.count(needle) != 1:
    raise SystemExit("BLOCKED M08: unexpected controlled provider source")
weak = ('            elif os.environ.get("P8_QA_LLM_MODE") == "m08-weak":\n'
        '                result = evaluation_payload((1, 2, 2, 2))\n')
dest.write_text(text.replace(needle, weak + needle), encoding="utf-8")
PYWEAK
  chmod 644 "$m08/controlled.py"
  cat >"$m08/worker.yaml" <<YAML
services:
  worker:
    volumes:
      - "$m08/controlled.py:/app/p8_controlled.py:ro"
YAML
  QW=("${Q[@]}" -f "$m08/worker.yaml")
  original_sha=$(sha_file "$qa/controlled.py") || exit 2
  queue_clear() {
    "${Q[@]}" exec -T backend python -E -c '
import django
django.setup()
from django.db import connection, transaction
from apps.interviews.models import Job, JobOutbox
with transaction.atomic():
    with connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")
    pending = Job.objects.filter(state__in=("pending", "processing")).count()
    outbox = JobOutbox.objects.filter(published_at__isnull=True).count()
    print(pending, outbox)
    if pending or outbox:
        raise SystemExit(2)
'
  }
  check_mount() {
    local id=$1 expected=$2 source
    source=$(docker --context orbstack inspect \
      --format '{{range .Mounts}}{{if eq .Destination "/app/p8_controlled.py"}}{{println .Type .Source .RW}}{{end}}{{end}}' "$id") || return 2
    [[ "$source" == "bind $expected false" ]] || return 2
  }
  worker_fixture() {
    local mode=$1
    shift
    "$@" exec -T worker python -E -c '
import hashlib, os, sys
from pathlib import Path
from config import settings
if (os.environ.get("P8_QA_LLM_MODE") != sys.argv[1]
        or settings.LLM_PROVIDER_FACTORY != "p8_controlled.factory"
        or settings.STT_URL != "http://fixture:8765/v1/transcriptions"):
    raise SystemExit(2)
print(hashlib.sha256(Path("/app/p8_controlled.py").read_bytes()).hexdigest())
' "$mode"
  }
  worker_before=$(compose_id "$QA_PROJECT" worker "${Q[@]}") || exit 2
  check_mount "$worker_before" "$qa/controlled.py" || exit 2
  before_sha=$(worker_fixture normal "${Q[@]}") || exit 2
  [[ "$before_sha" == "$original_sha" ]] || exit 2
  queue_clear >"$m08/queue-before.txt" || exit 2
  printf '%s\n' "$worker_before" "$before_sha" >"$m08/worker-before.txt" || exit 2
  P8_QA_LLM_MODE=m08-weak "${QW[@]}" config --format json |
    "$RPY" -E -c '
import json, sys
worker = json.load(sys.stdin)["services"]["worker"]
mounts = [x for x in worker["volumes"] if x["target"] == "/app/p8_controlled.py"]
if (len(mounts) != 1 or mounts[0]["source"] != sys.argv[1] or mounts[0]["read_only"] is not True
        or worker["environment"]["P8_QA_LLM_MODE"] != "m08-weak"):
    raise SystemExit(2)
print("PASS weak fixture overlay and mount")
' "$m08/controlled.py" >"$m08/overlay-check.txt" || exit 2
  restore_m08() {
    local status=$? after= worker_after= queue_rc=0 recreate_rc=0 verify_rc=0
    trap - EXIT
    queue_clear >"$m08/queue-before-restore.txt" || queue_rc=$?
    if [[ "$queue_rc" == 0 ]]; then
      P8_QA_LLM_MODE=normal "${Q[@]}" up -d --no-deps --no-build --pull never --force-recreate \
        --wait --wait-timeout 60 worker || recreate_rc=$?
      if [[ "$recreate_rc" == 0 ]]; then
        worker_after=$(compose_id "$QA_PROJECT" worker "${Q[@]}") || verify_rc=2
        check_mount "$worker_after" "$qa/controlled.py" || verify_rc=2
        after=$(worker_fixture normal "${Q[@]}") || verify_rc=2
        [[ "$after" == "$original_sha" ]] || verify_rc=2
      fi
    fi
    printf 'original=%s queue=%s recreate=%s verify=%s worker=%s sha=%s\n' \
      "$status" "$queue_rc" "$recreate_rc" "$verify_rc" "$worker_after" "$after" \
      >"$m08/restore.txt" || exit 2
    [[ "$queue_rc" == 0 && "$recreate_rc" == 0 && "$verify_rc" == 0 ]] || exit 2
    exit "$status"
  }
  trap restore_m08 EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  P8_QA_LLM_MODE=m08-weak "${QW[@]}" up -d --no-deps --no-build --pull never --force-recreate \
    --wait --wait-timeout 60 worker
  local_sha=$(sha_file "$m08/controlled.py") || exit 2
  worker_weak=$(compose_id "$QA_PROJECT" worker "${QW[@]}") || exit 2
  check_mount "$worker_weak" "$m08/controlled.py" || exit 2
  actual_sha=$(worker_fixture m08-weak "${QW[@]}") || exit 2
  [[ "$actual_sha" == "$local_sha" ]] || exit 2
  queue_clear >"$m08/queue-weak.txt" || exit 2
  printf '%s\n' "$worker_weak" "$actual_sha" >"$m08/worker-weak.txt" || exit 2
  printf 'M08 private evidence: %s\n' "$m08"
  # На release N+1 под A выполнить training на один вопрос.
  # Отправить один синтетический текст, дождаться оценки и открыть итог.
  IFS= read -r -p 'После завершения новой тренировки нажмите Enter: ' _ </dev/tty
  worker_done=$(compose_id "$QA_PROJECT" worker "${QW[@]}") || exit 2
  [[ "$worker_done" == "$worker_weak" ]] || exit 2
)
```

> Перед сменой worker записать baseline истории A и проверить непересечение с A07/другими клиентами, fixture service identity, fake factory и fake STT. Worker normal, unavailable и clarification сохраняют прежние ответы. После overlay до отправки UI queue/outbox пусты. На weak выполнить ровно один training, снять оценку и terminal Job, контейнер worker и его PID/start/restart из безопасных полей inspect до и после. Привязка результата включает UUID training/item/answer/job/evaluation и модель `P8-Controlled`. При прерывании с живой job дождаться её терминальности и дренирования, затем выполнить и проверить основной Q. Отказ возврата или невыясненная очередь блокируют дальнейшие кейсы и выпуск, первичный исход сохраняется отдельно.

В `observe_mobile_db.py` плана импортировать `urlsplit`, `UUID` и `QuestionRevision`, добавить read-only функции ниже, при записи `rows.append` добавить `"weak_criteria": weak_criteria`, `"sources_checked": sources_checked(item.snapshot) if case == "M08" else []`, `"evaluation_id": str(evaluation.pk) if evaluation else None` и `"evaluation_model": evaluation.model if evaluation else None`. В `answers` и `jobs` использовать существующие IDs. Для ORM probe M08 выполнять `SET TRANSACTION READ ONLY` в `transaction.atomic()` до запросов.

```python
def https_sources(raw):
    results = {}
    if not isinstance(raw, list):
        return []
    for row in raw:
        if not isinstance(row, dict) or not isinstance(row.get("url"), str):
            continue
        url = row["url"]
        try:
            parts = urlsplit(url)
            valid = parts.scheme == "https" and bool(parts.hostname)
        except ValueError:
            continue
        if valid and url not in results:
            title = row.get("title")
            results[url] = {"url": url, "title": title if isinstance(title, str) else ""}
    return list(results.values())


def sources_checked(snapshot):
    sources = https_sources(snapshot.get("sources"))
    if sources:
        return sources
    try:
        revision_id = UUID(str(snapshot.get("revision_id")))
    except (ValueError, TypeError):
        return []
    revision = QuestionRevision.objects.filter(pk=revision_id, verified=True).first()
    if revision is None:
        return []
    if "question_id" in snapshot and str(snapshot["question_id"]) != str(revision.question_id):
        return []
    if "revision" in snapshot and snapshot["revision"] != revision.revision:
        return []
    return https_sources(revision.sources)
```

Перед `rows.append(...)`:

```python
            weak_criteria = []
            if case == "M08" and evaluation:
                rubric = {c["id"]: c for c in item.snapshot["rubric"]["criteria"]}
                for criterion in evaluation.raw["criteria"]:
                    if criterion["level"] < 2:
                        stored = rubric[criterion["id"]]
                        weak_criteria.append({
                            "id": criterion["id"],
                            "level": criterion["level"],
                            "title": stored["title"],
                            "level_2_descriptor": stored["levels"]["2"]["descriptor"],
                        })
```

В Bash-вызов `PYM08` добавить `"$M08_INTERVIEW_ID" "$m08" "$TESTED_SHA" "$release_avd" "$serial"`. В `$m08/baseline.json` записать probe A до новой сессии. `M08-before.json` исходного PYM08 — итоговый probe после оценки и возврата worker, его неизменность сохранить. В Python перед `history` добавить `from datetime import timezone` и `run_dir = Path(sys.argv[4])`. После сверки history/count/average добавить следующий блок перед итоговым PASS, чтобы запись содержит подтверждённые агрегаты.

```python
    interview_id = sys.argv[3]
    baseline = json.loads((run_dir / "baseline.json").read_text())["interviews"]
    previous_ids = {row["id"] for row in baseline}
    current_ids = {row["id"] for row in probe}
    check(previous_ids <= current_ids and current_ids - previous_ids == {interview_id},
          "M08 exactly one new training")
    weak_runs = [row for row in probe if row["id"] == interview_id]
    check(len(weak_runs) == 1, "M08 weak run missing")
    run = weak_runs[0]
    check(run["mode"] == "training" and run["state"] == "completed"
          and len(run["items"]) == 1, "M08 weak completed training")
    item = run["items"][0]
    check(item["evaluation_model"] == "P8-Controlled" and bool(item["evaluation_id"]),
          "M08 controlled evaluation identity")
    answers = item["answers"]
    check(len(answers) == 1 and answers[0]["kind"] == "main", "M08 one main answer")
    jobs = answers[0]["jobs"]
    check(len(jobs) == 1 and jobs[0]["stage"] == "evaluation" and jobs[0]["state"] == "completed",
          "M08 one terminal controlled evaluation job")
    weak = item["weak_criteria"]
    check(len(weak) == 1 and weak[0]["id"] == "correctness"
          and weak[0]["level"] == 1, "M08 persisted weak criterion")
    criterion = weak[0]
    title = criterion["title"].strip()
    descriptor = criterion["level_2_descriptor"].strip()
    check(bool(title and descriptor), "M08 rubric title and level-2 descriptor")
    expected = f"{title}: {descriptor}"
    sources = item["sources_checked"]
    if sources:
        labels = [f"{source['title']} — {source['url']}" if source["title"] else source["url"]
                  for source in sources]
        expected = f"{expected} Источники: {'; '.join(labels)}"
    topic_rows = [entry for entry in stats["topics"] if entry["topic_id"] == item["topic_id"]]
    check(len(topic_rows) == 1, "M08 weak topic in API")
    normalize = lambda value: " ".join(value.split())
    matching = [rec for rec in topic_rows[0]["recommendations"]
                if normalize(rec) == normalize(expected)]
    check(len(matching) == 1, "M08 recommendation matches persisted rubric")
    (run_dir / "M08-recommendation.json").write_text(json.dumps({
        "interview_id": interview_id,
        "item_id": item["id"],
        "answer_id": answers[0]["id"],
        "job_id": jobs[0]["id"],
        "evaluation_id": item["evaluation_id"],
        "topic_id": item["topic_id"],
        "criterion_id": criterion["id"],
        "level": criterion["level"],
        "recommendation": matching[0],
        "apk_sha": sys.argv[5],
        "avd": sys.argv[6],
        "serial": sys.argv[7],
        "utc": datetime.now(timezone.utc).isoformat(),
        "aggregate_checks": ["history", "series", "topics", "technologies"],
    }, ensure_ascii=False))
```

> Сопоставить topic ID с точным именем из того же каталога. Сверить полную строку в API и карточке темы с ожидаемой из ORM, включая проверенные HTTPS-источники в исходном порядке после дедупликации. Разрешить нормализацию переноса/пробелов. Снять кадр этой карточки и сохранить JSON с привязкой к worker evidence и к SHA. Метка темы «слабая» имеет отдельный порог и не входит в критерий. Окно отменённых сессий без оценки не расширять. Flet debug evidence этапа 4 сохраняется независимо.

**Матрица.** В M08 вставить перед шагом 1 `«Под A после M07 добавить одну завершённую тренировку с m08-weak (1,2,2,2), сохранить UUID, тему, слабый критерий; вернуть worker normal при любом исходе»`. В шагах 2–3 и строке M08 добавить `«непустая рекомендация целевой темы совпадает с рубрикой ORM, API и UI; снимок карточки и M08-recommendation.json обязательны»`. Не найденная рекомендация, неверный текст или другая тема — FAIL. Недоступен fixture/не удалось восстановить normal — BLOCKED продолжения.

**Чек-лист.** В P8.5-01 добавить `«M08: controlled weak training, UUID/topic/criterion из ORM, непустая рекомендация на APK равна API и рубрике, history/count/average сверены, worker возвращён normal»`.

**Сверка.** `evaluation_payload` первым ставит `correctness`. Аналитика рендерит рекомендации для уровней ниже 2 с текстом из сохранённой рубрики и проверенными источниками. Режим normal в существующей копии выдаёт четыре 2. Путь CA блока PYM08 корректен относительно `qa`, правки пути не требуются. [Controlled fixture](../../experiments/p8/controlled.py) · [Payload](../../backend/tests/p5_support.py#L79) · [Аналитика](../../backend/apps/analytics/services.py#L136) · [UI](../../mobile/aiinterview/ui/screens/statistics.py#L136)


## 9. M05, отдельный бюджет STT и работа с результатом

### 9.1 Допуск, который ждёт решения владельца

**План.** В первом абзаце P8.5-01 заменить предложение о live smoke. После ограничения серверных проверок синтетическими аккаунтами вставить раздел 9 целиком. В P8.4-01 после бюджета live API добавить `«Окно P8.4-01 и его резервации сохраняются. Дополнительный M05-live на APK возможен только по отдельному утверждённому бюджету и одноразовой резервации P8.5-01. Live UI submit запрещён»`.

> Предложение владельцу для текущего main. Один отдельный синтетический аккаунт, одна тренировка на один вопрос, один основной audio Answer, одна logical transcription Job с `attempt=1` и одно действие upload. Потолок расхода — до фактического `B` этой Job на случай сбоя, где B — максимальный эффективный `JOB_MAX_PHYSICAL_ATTEMPTS` всех подтверждённых потребителей очереди `transcription`, §1 ≤ B ≤ 3`. Recovery должен иметь то же значение. LLM generation и LLM OAuth для этого аккаунта — ноль. PASS только при одном физическом резерве, одном доказанном native POST и полном UI/cleanup evidence. Более одного физического резерва или подтверждённого вызова даёт FAIL с фиксацией расхода и безопасным возвратом. При B=1 код ограничивает одну Job одним физическим резервом. При B=2/3 штатный retry той же Job может использовать весь согласованный B. Если владелец требует жёсткий потолок один при B>1, main-вариант BLOCKED, отдельное изолированное исполнение потребует отдельного решения. Дополнительный расход сейчас не утверждён. Основные worker/sweeper остаются без изменений.

> До регистрации должны быть согласованы M05-бюджет, один оператор, отсутствие конкурирующих действий под этим аккаунтом, route/CA main и controlled, read-only наблюдение и TTY. После Save перечитать live origin из APK. Проверить main trace регистрации, consent и start для выделенной попытки, ноль соответствующих действий в controlled окне, сверить интервью/item UUID перед upload. Исключить другие сессии/вопросы, повторный upload, `submit` и UI/API `retry`. Повтор доставки idempotent POST тем же ключом на 429/после auth refresh считать отдельно от резерва worker. Эффективные потребители, config, release SHA и окно должны оставаться неизменными. Drift до upload блокирует; после upload фиксируется и прекращает новые действия, остаются только сбор evidence и безопасное восстановление.

**Предпроверка выполняется в будущем утверждённом окне.** В operator Bash отключить xtrace, запускать Python с `-E`. До регистрации получить подтверждённый inventory доступа к main broker и очереди `transcription`. Для текущего Compose expected consumer — существующий `worker`; рассматривать дополнительные/неответившие consumers как BLOCKED, пока не установлены их running code и cap. `celery inspect active_queues` видит только responders. Проверить по меткам и именам сеть broker без непроверенных peers, внешнюю экспозицию Redis, разрешённые процессы и конфигурацию credentials. При неполной карте воздержаться от резерва. Подтвердить native listener на Mac и прямой маршрут worker→native без повторяющего HTTP-прокси. В окно не менять конфигурацию, processes, listeners, брокер и число consumers.

В `M05_OWNER_APPROVAL` хранить приватный JSON `decision_id`, `apk_sha256`, `approved_physical_cap`, `llm_generation`, `llm_oauth`. Обязательные guards явно возвращают 2 при отсутствии предпосылок и 1 при установленном нарушении контракта, сообщение фиксированное. Числа типа `bool` не принимаются. Записать `M05_RUN` как часть evidence, не создавать новую попытку при восстановлении после расходованной резервации.

```bash
( : </dev/tty >/dev/tty ) 2>/dev/null || exit 2
private_dir "$P8" && private_dir "$PRIVATE_DIR" || exit 2
M05_RUN=$(mktemp -d "$PRIVATE_DIR/M05.XXXXXX") || exit 2
private_dir "$M05_RUN" || exit 2
(umask 077; set -o noclobber; openssl rand -hex 32 >"$M05_RUN/broker-compare.key") || exit 2
main_tls_gate || exit $?
controlled_tls_gate || exit $?
admission_args=("$ROOT" "$qa" "$TESTED_SHA" "$TESTED_CA_SHA" "$EXPECTED_STT_PORT" "$M05_TOPOLOGY")
m05_audit() {
  local phase=$1 gate_ca gate_proxy
  main_tls_gate || return $?
  gate_ca=$(read_sha "$MAIN_TLS_EVIDENCE/ca.sha256") || return 2
  [[ "$gate_ca" == "$TESTED_CA_SHA" ]] || return 2
  gate_proxy=$(compose_id aiinterview proxy "${C[@]}") || return 2
  grep -Fq "proxy=$gate_proxy " "$MAIN_TLS_EVIDENCE/gate.log" || return 2
  "$RPY" -E - "$phase" "$MAIN_TLS_EVIDENCE" "$gate_proxy" "$gate_ca" <<'PYGATE' |
import hashlib, json, re, sys
from pathlib import Path
phase, directory, proxy, ca = sys.argv[1:]
p = Path(directory) / "gate.log"
raw = p.read_bytes()
lines = raw.decode("utf-8").splitlines()
rows = [re.fullmatch(r"TLS (\S+) main proxy=([0-9a-f]+) bind=.* ca_sha256=([0-9a-f]{64}) disk_leaf_sha256=([0-9a-f]{64})", x) for x in lines]
rows = [m for m in rows if m]
if len(rows) != 1 or rows[0][2] != proxy or rows[0][3] != ca: raise SystemExit(2)
m = rows[0]
print(json.dumps({"phase":phase,"utc":m[1],"proxy":proxy,"ca_sha":ca,"leaf_sha":m[4],
                  "gate_log":str(p),"gate_sha":hashlib.sha256(raw).hexdigest()}, sort_keys=True))
PYGATE
    seal_once "$M05_RUN/$phase-tls.json" || return 2
  "$RPY" -E "$ROOT/scripts/p8-m05-admission.py" "$phase" "$M05_RUN" "${admission_args[@]}" "$M05_RUN/$phase-tls.json" || return $?
}
m05_audit admission || exit $?
```

`p8-m05-admission.py` — предлагаемый исполнительский collector. Снимки `admission.json`, `pre-upload.json` и `post-window.json` создавать эксклюзивно, закрытый каталог 0700 и файлы 0600. Не переиспользовать имя файла при ошибке, не перезаписывать baseline. Дополнительный диагностический снимок сохранять под отдельным именем, отмечая, что он не заменяет допуск. Ниже команды-источники для collector. `C`/`Q` те же подтверждённые массивы, безопасный вывод Docker ограничен нужными полями. Для `"$RPY" -E` collector выполнять subprocess с `stdout=PIPE, stderr=PIPE` и фиксированной меткой при ошибке, не писать в файлы исходный stdout команд, содержащих внутреннюю конфигурацию.

```bash
# Для каждого service операторского C получить ровно один ID и текущие labels.
for service in backend dispatcher worker recovery proxy postgres redis; do
  id=$(compose_id aiinterview "$service" "${C[@]}") || exit 2
  docker --context orbstack inspect \
    --format '{{.Id}} {{.Image}} {{.State.Pid}} {{.State.StartedAt}} {{.RestartCount}} {{.Config.Hostname}}' \
    "$id" || exit 2
done
qa_proxy=$(compose_id "$QA_PROJECT" proxy "${Q[@]}") || exit 2
docker --context orbstack inspect \
  --format '{{.Id}} {{.Image}} {{.State.Pid}} {{.State.StartedAt}} {{.RestartCount}} {{.Config.Hostname}}' "$qa_proxy"
"${C[@]}" exec -T worker celery -A config inspect --timeout=5 --json active_queues
native_pid=$(lsof -nP -tiTCP:"$EXPECTED_STT_PORT" -sTCP:LISTEN) || exit 2
[[ "$native_pid" =~ ^[0-9]+$ ]] || exit 2
ps -p "$native_pid" -o pid=,lstart=,comm= || exit 2
# GET only, без POST и без учётных данных. Сверить маршрут из worker с этим listener.
curl --noproxy '*' -fsS --max-time 5 \
  "http://127.0.0.1:$EXPECTED_STT_PORT/health" |
  "$RPY" -E -c 'import json,sys; sys.exit(0 if json.load(sys.stdin).get("status") == "ok" else 2)' || exit 2
```

Для каждого running процесса `backend/dispatcher/worker/recovery` проверить команды из Compose и PID процесса, а не только новый env от `exec`. В штатном контейнере ожидается PID 1 (gunicorn, outbox_dispatcher, celery worker, recover_jobs соответственно). Если PID 1 — wrapper, сначала определить действительный PID и сверить процесс по тому же inventory, иначе BLOCKED. Чтение running env и settings делать в контейнере, сырые значения возвращать **только** в pipe collector в памяти. Для будущего collector сохранить только тело следующего Python heredoc в `$M05_RUN/proc-check.py` и передавать в stdin дочернему `compose exec`. Передавать роль и PID без секретов.

```bash
"${C[@]}" exec -T "$service" python -E - "$service" "$running_pid" <<'PYM05PROC'
import os
from pathlib import Path
import sys

service, pid = sys.argv[1:]
proc = Path("/proc") / str(int(pid))
try:
    command = proc.joinpath("cmdline").read_bytes()
    checks = {
        "backend": (b"gunicorn", b"config.wsgi"),
        "dispatcher": (b"manage.py", b"outbox_dispatcher"),
        "worker": (b"celery", b"worker"),
        "recovery": (b"manage.py", b"recover_jobs"),
    }
    if not all(token in command for token in checks[service]):
        raise SystemExit(2)
    runtime_env = dict(x.split(b"=", 1) for x in proc.joinpath("environ").read_bytes().split(b"\0") if b"=" in x)
    code = """
import json
from config import settings
print(json.dumps({
    "broker": settings.CELERY_BROKER_URL,
    "database": settings.DATABASES["default"],
    "media": str(settings.PRIVATE_MEDIA_ROOT),
    "cap": settings.JOB_MAX_PHYSICAL_ATTEMPTS,
    "queue_deadline": settings.JOB_QUEUE_DEADLINE_SECONDS,
    "processing_deadline": settings.JOB_DEADLINE_SECONDS,
    "stt_url": settings.STT_URL,
    "token_set": bool(settings.STT_TOKEN),
}))
"""
    os.execve(os.fsencode(sys.executable), [sys.executable, "-E", "-c", code], runtime_env)
except (OSError, KeyError, ValueError):
    raise SystemExit("BLOCKED M05 running process identity")
PYM05PROC
```

> В collector сравнить эффективный `CELERY_BROKER_URL` dispatcher, consumers и recovery целиком в памяти (transport, credentials, адрес, db/vhost, query). В текущей конфигурации требовать подтверждённый main Redis и базу из принятой конфигурации, не принимать «совпали все на чужом брокере». Сверить published ports и Compose network через `docker inspect --format '{{json .NetworkSettings.Networks}}' "$id"`, `docker network inspect --format '{{json .Containers}}' "$main_network"` и правило ограниченного доступа. Зафиксировать связь Celery nodename с hostname конкретного worker, ровно ожидаемые queue names из `active_queues` и отсутствие неизвестных peers/consumers. Сверить DB из running settings и probe env у backend (полный `DATABASES["default"]` сравнивается только в памяти), endpoint с подтверждённым main postgres. Сверить media path и выбранный именованный mount у backend и worker через `docker inspect --format '{{json .Mounts}}' "$id"`. Dispatcher и recovery могут не монтировать media, их проверяют по брокеру/DB. Сверить direct `STT_URL=http://host.docker.internal:<native_port>/v1/transcriptions` и наличие токена без вывода. Допуск проверяет `1 ≤ B ≤ 3`, B — максимум эффективных caps проверенных consumers, recovery совпадает. Deadline settings сохраняются числами. В отчёт идут только безопасные IDs, `broker_match=1`, сервис/queue, `db_media_match=1`, flags direct URL и token set. Для обнаружения смены всех endpoints одновременно сохранить в закрытом baseline HMAC канонического broker/DB/native tuple под одноразовым ключом, содержимое и digest не переносить в отчёт. Любая неоднозначность на входе — BLOCKED.

Предлагаемое тело host collector для текущих штатных Compose, PID 1 и одного worker. Разместить функцию `save_snapshot` из следующего блока до вызова `collect`. Закрытый `M05_TOPOLOGY` фиксирует `worker_node`, `redis_db`, `postgres_name`, `postgres_user`, `native_comm` и положительные флаги `broker_access_reviewed` / `direct_native_reviewed` по уже проверенным inventory, доступу и прямому маршруту. Это исполнительское evidence, ответа active_queues самого по себе недостаточно.

```python
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit


def check(condition):
    if not condition:
        raise ValueError("M05 admission")


def collect():
    phase, dirname, root, qa, apk_sha, ca_sha, stt_port, topology, tls_path = sys.argv[1:]
    run_dir, qa_dir = Path(dirname), Path(qa)
    approved = json.loads(Path(topology).read_text())
    check(phase in {"admission", "pre-upload", "post-window"})
    check(approved["broker_access_reviewed"] is True and approved["direct_native_reviewed"] is True)
    docker = ["docker", "--context", "orbstack"]
    main = ["env", "-i", f"PATH={os.environ['PATH']}", f"HOME={os.environ['HOME']}",
            f"TMPDIR={os.environ.get('TMPDIR', '/tmp')}", *docker,
            "compose", "--env-file", ".env", "-p", "aiinterview", "-f", "infra/compose.yaml"]
    controlled = ["bash", str(qa_dir / "compose-p8")]
    qa_project = (qa_dir / "project").read_text().strip()
    check(qa_project.startswith("aiinterview-p8-"))

    def run(argv, stdin=None):
        reply = subprocess.run(argv, cwd=root, input=stdin, text=True, capture_output=True, check=False)
        check(reply.returncode == 0)
        return reply.stdout.strip()

    def service_info(compose, project, name):
        cid = run([*compose, "ps", "-q", name])
        check(re.fullmatch(r"[a-f0-9]{12,64}", cid))
        template = ('{{.Id}} {{.Image}} {{.State.Pid}} {{.State.StartedAt}} {{.RestartCount}} '
                    '{{.Config.Hostname}} {{index .Config.Labels "com.docker.compose.project"}} '
                    '{{index .Config.Labels "com.docker.compose.service"}} {{.State.Running}}')
        row = run([*docker, "inspect", "--format", template, cid]).split()
        check(len(row) == 9 and row[-3:] == [project, name, "true"] and row[0].startswith(cid))
        return row[:6]

    services = ("backend", "dispatcher", "worker", "recovery", "sweeper", "proxy", "postgres", "redis")
    members = {svc: service_info(main, "aiinterview", svc) for svc in services}
    qa_proxy = service_info(controlled, qa_project, "proxy")
    tls_bytes = Path(tls_path).read_bytes()
    tls = json.loads(tls_bytes)
    gate_bytes = Path(tls["gate_log"]).read_bytes()
    check(tls["phase"] == phase and tls["ca_sha"] == ca_sha
          and tls["proxy"] == members["proxy"][0]
          and hashlib.sha256(gate_bytes).hexdigest() == tls["gate_sha"]
          and re.fullmatch(r"[a-f0-9]{64}", tls["leaf_sha"]) is not None)
    peers = json.loads(run([*docker, "network", "inspect", "--format", "{{json .Containers}}",
                            "aiinterview_internal"]))
    check(set(peers) == {row[0] for row in members.values()})
    for service in ("postgres", "redis"):
        ports = json.loads(run([*docker, "inspect", "--format", "{{json .NetworkSettings.Ports}}",
                                members[service][0]]))
        check(not any((ports or {}).values()))
    queues = json.loads(run([*main, "exec", "-T", "worker", "celery", "-A", "config",
                             "inspect", "--timeout=5", "--json", "active_queues"]))
    node = approved["worker_node"]
    check(set(queues) == {node} and node.rsplit("@", 1)[-1] == members["worker"][-1]
          and {q["name"] for q in queues[node]} == {"transcription", "default"})

    probe = (run_dir / "proc-check.py").read_text()
    settings = {svc: json.loads(run([*main, "exec", "-T", svc, "python", "-E", "-", svc, "1"], probe))
                for svc in ("backend", "dispatcher", "worker", "recovery")}
    broker = settings["worker"]["broker"]
    check(all(v["broker"] == broker for v in settings.values()))
    broker_url = urlsplit(broker)
    check(broker_url.scheme == "redis" and broker_url.hostname == "redis"
          and (broker_url.port or 6379) == 6379 and broker_url.path == f"/{approved['redis_db']}"
          and not broker_url.query and not broker_url.fragment)
    database = settings["backend"]["database"]
    probe_values = json.loads(run([*main, "exec", "-T", "backend", "python", "-E", "-c",
        "import json; from config import settings; print(json.dumps([settings.DATABASES['default'], str(settings.PRIVATE_MEDIA_ROOT)]))"]))
    check([database, settings["backend"]["media"]] == probe_values
          and all(v["database"] == database for v in settings.values()))
    check(database["HOST"] == "postgres" and int(database["PORT"]) == 5432
          and database["NAME"] == approved["postgres_name"] and database["USER"] == approved["postgres_user"])
    for svc in ("backend", "worker"):
        mounts = json.loads(run([*docker, "inspect", "--format", "{{json .Mounts}}", members[svc][0]]))
        media = [entry for entry in mounts if entry["Destination"] == settings[svc]["media"]]
        check(len(media) == 1 and media[0]["Type"] == "volume" and media[0]["Name"] == "aiinterview_media_data")
    worker, recovery = settings["worker"], settings["recovery"]
    check(type(worker["cap"]) is int and 1 <= worker["cap"] <= 3 and recovery["cap"] == worker["cap"])
    check(worker["token_set"] is True and worker["stt_url"] ==
          f"http://host.docker.internal:{int(stt_port)}/v1/transcriptions")
    native_pid = run(["lsof", "-nP", f"-tiTCP:{int(stt_port)}", "-sTCP:LISTEN"])
    check(re.fullmatch(r"[1-9][0-9]*", native_pid))
    native = run(["ps", "-p", native_pid, "-o", "pid=,lstart=,comm="])
    check(native.split()[0] == native_pid and native.endswith(" " + approved["native_comm"]))
    health = run(["curl", "--noproxy", "*", "-fsS", "--max-time", "5",
                  f"http://127.0.0.1:{int(stt_port)}/health"])
    check(json.loads(health)["status"] == "ok")
    key = bytes.fromhex((run_dir / "broker-compare.key").read_text().strip())
    check(len(key) == 32)
    binding = json.dumps([broker, database, worker["stt_url"]], sort_keys=True).encode()
    identity = {"main": members, "qa_proxy": qa_proxy, "native": native, "worker_node": node,
                "broker_match": 1, "db_media_match": 1, "direct_native": 1,
                "cap": worker["cap"], "queue_deadline": worker["queue_deadline"],
                "processing_deadline": worker["processing_deadline"],
                "private_binding": hmac.new(key, binding, hashlib.sha256).hexdigest(),
                "topology_sha": hashlib.sha256(Path(topology).read_bytes()).hexdigest()}
    save_snapshot(run_dir, phase, identity, apk_sha, ca_sha, tls_path, hashlib.sha256(tls_bytes).hexdigest())
    print("M05 gate PASS: broker_match=1 db_media_match=1 direct_native=1")


```

Одинаковая процедура выполняется трижды. `admission` до регистрации, `pre-upload` после подтверждения ровно одного ожидаемого интервью/item и до резерва, `post-window` после cleanup/logout и закрытия окна обоих прокси. UTC с долями секунды в каждом JSON через `datetime.now(timezone.utc).isoformat()`. Сравнить `identity` baseline со следующими фазами целиком. Во внешний протокол выводить только факт сравнения и безопасные поля. Side metadata хранит имя фазы, SHA APK/CA, ID попытки и UTC отдельно от стабильной идентичности. Пример обязательного commit/check:

```python
from datetime import datetime, timezone
import json
from pathlib import Path


def save_snapshot(run, phase, identity, apk_sha, ca_sha, tls_path, tls_sha):
    path = Path(run) / f"{phase}.json"
    document = {"phase": phase, "identity": identity, "apk_sha": apk_sha, "ca_sha": ca_sha,
                "run": Path(run).name, "utc": datetime.now(timezone.utc).isoformat(),
                "tls_path": tls_path, "tls_sha": tls_sha}
    with path.open("x", encoding="utf-8") as handle:
        json.dump(document, handle, sort_keys=True)
    if phase == "admission":
        return
    original = json.loads((Path(run) / "admission.json").read_text())
    fields = ("identity", "apk_sha", "ca_sha", "run")
    if original["phase"] != "admission" or any(original[key] != document[key] for key in fields):
        raise SystemExit(2 if phase == "pre-upload" else 1)
    if not (original["utc"] < document["utc"]):
        raise SystemExit(2 if phase == "pre-upload" else 1)
    if phase == "post-window":
        pre = json.loads((Path(run) / "pre-upload.json").read_text())
        if pre["phase"] != "pre-upload" or not (original["utc"] < pre["utc"] < document["utc"]):
            raise SystemExit(1)
        if any(pre[key] != original[key] for key in fields):
            raise SystemExit(1)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        collect()
    except (KeyError, OSError, TypeError, ValueError, IndexError):
        print("BLOCKED M05 admission or route evidence unavailable", file=sys.stderr)
        sys.exit(2)
```

Approval проверяется до регистрации и непосредственно перед резервом. Обязательный контроль вне `assert` с запретом bool и ошибкой без значения полей:

```bash
m05_check_approval() {
  "$RPY" -E - "$M05_OWNER_APPROVAL" "$TESTED_SHA" "$B" <<'PYAPPROVAL' || return 2
import json
import re
import sys
from pathlib import Path

path, sha, cap = sys.argv[1:]
try:
    approval = json.loads(Path(path).read_text())
    decision = approval["decision_id"]
    fields = ("approved_physical_cap", "llm_generation", "llm_oauth")
    if (not isinstance(decision, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", decision)
            or not re.fullmatch(r"[a-f0-9]{64}", sha)
            or not all(type(approval[name]) is int for name in fields)
            or approval["apk_sha256"] != sha or approval["approved_physical_cap"] != int(cap)
            or int(cap) not in range(1, 4)
            or approval["llm_generation"] != 0 or approval["llm_oauth"] != 0):
        raise ValueError()
except (ValueError, KeyError, OSError, TypeError):
    raise SystemExit("BLOCKED M05 approval mismatch")
print(decision)
PYAPPROVAL
}
```

> Сразу после admission выполнить `B=$("$RPY" -E -c 'import json,sys; print(json.load(open(sys.argv[1]))["identity"]["cap"])' "$M05_RUN/admission.json") || exit 2` и `M05_APPROVAL_ID=$(m05_check_approval) || exit 2` до регистрации. После setup, до `mkdir`, выполнить `m05_audit pre-upload || exit $?`. Сверить M05 owner approval повторно, тот же origin и SHA/CA. Проверить snapshot `before-upload` из §9.2: ID совпадают, ровно один ожидаемый active training, item `awaiting_main`, Answer/Job/Evaluation отсутствуют, ровно одна активная APK DeviceSession. После live-окна вызвать `m05_audit post-window`, сохранив отдельный результат. Несовпадение CA до резерва блокирует, после него сохраняется расход и отдельный BLOCKED audit. Разрешённую смену leaf под тем же CA записать и повторить TLS gate. Пример резерва:

```bash
"$RPY" -E - "$before_upload" "$LIVE_INTERVIEW_ID" "$LIVE_ITEM_ID" "$M05_RUN_ID" <<'PYSTTREADY' || exit 2
import json
from pathlib import Path
import sys

path, interview, item, run = sys.argv[1:]
baseline = json.loads(Path(path).read_text())
if (baseline["phase"] != "before-upload" or baseline["run"] != run or baseline["accounts"] != 1
        or baseline["interviews"] != [{"id": interview, "state": "active", "mode": "training", "question_count": 1}]
        or len(baseline["items"]) != 1 or baseline["items"][0]["id"] != item
        or baseline["items"][0]["interview_id"] != interview or baseline["items"][0]["state"] != "awaiting_main"
        or baseline["answers"] or baseline["evaluations"] or len(baseline["sessions"]) != 1
        or baseline["sessions"][0]["revoked_at"] is not None):
    raise SystemExit("BLOCKED M05 before-upload state")
PYSTTREADY
approval_now=$(m05_check_approval) || exit 2
[[ "$approval_now" == "$M05_APPROVAL_ID" ]] || exit 2
reservation="$P8/live-apk-stt.reserved"
reservation_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ) || exit 2
mkdir -m 700 -- "$reservation" || exit 2
printf '%s\n' "$M05_RUN" "$M05_RUN_ID" "$M05_APPROVAL_ID" "$reservation_utc" \
  "$TESTED_SHA" "$TESTED_CA_SHA" "$LIVE_INTERVIEW_ID" "$LIVE_ITEM_ID" "$M05_WINDOW_ID" "$B" |
  seal_once "$reservation/reservation.txt" || exit 2
```

> Каталог остаётся расходованной резервацией даже при падении до записи metadata. При ошибке upload не выполнять. После live-окна post-window audit обязательный отдельный вход к PASS. Смена listener/process, topology/broker, SHA или контейнера после upload фиксируется отдельно, сохраняются фактические counts. При недоказанном потолке PASS не ставить. Установленное превышение остаётся FAIL при любой полноте аудита. Никаких изменений основных сервисов ради M05.

**Расход.** Зафиксировать UTC начала/конца и безопасную выборку обеих прокси для upload, submit, retry, finish, DELETE и logout. Upload/finish привязать к target UUID. Для DELETE/logout, где UUID нет в URL, выделить узкое окно и связать уникальный наблюдённый запрос с действием UI/API; при неоднозначной корреляции оставить BLOCKED. Общие сервисы ради окна не перенастраивать. Транспортные повторные POST APK считать отдельно. Посчитать все Answer, Job по стадиям, сумму `physical_attempts` и Evaluation для выделенного пользователя, включая FAIL. Неизменные snapshots admission/pre-upload/post-window, `completed` + `physical_attempts=1` + `transcript_ready` и успешный HTTP 200 с тем же Job UUID доказывают ровно один дошедший native POST по проверенному прямому маршруту. При сбое зафиксировать `reserved=n` и подтверждённое число доставок. Без корреляции оставить `native_received=unknown (0..n)`. Ноль submit/retry и ноль decision/evaluation Job/Evaluation подтверждают ноль связанных LLM generation/OAuth. Случайные чужие вызовы в окне учитывать отдельно. Для будущих заглушек покрыть неверный JSON approval и чужой target даже при `PYTHONOPTIMIZE=1`, смену только broker URL, неизвестного consumer, native PID или restart; baseline не должен перезаписываться. Использовать уже имеющиеся A01/I08/I09 и controlled STT fault evidence, новый native POST для проверки cap не нужен. [Резервирование](../apps/interviews/worker.py#L311) · [STT client](../apps/interviews/audio/client.py#L21) · [Native handler](../../native_stt/server.py#L169)

### 9.2 Read-only evidence успеха и аварийного восстановления

Предлагаемый `m05-live-probe.py` записать в приватный каталог при будущем исполнении. Два типа данных через stdin — синтетический адрес и приватный одноразовый hex-ключ для сравнения HMAC транскрипта. CLI получает только фазу и связанный target UUID. Ключ, адрес и HMAC не переносятся в отчёт, для равенства публикуется boolean. В `absent` ID ещё пустые. Для остальных фаз UUID привязать к `start` и одной синтетической учётной записи, инвентарь фиксирует все принадлежащие ей неожиданные объекты для учёта расхода. Ошибочные состояния и 0/несколько объектов должны дать JSON, проверка ожидаемого результата выполняется отдельно.

```python
import hashlib
import hashlib
import hmac
import json
import re
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

import django
django.setup()
from django.conf import settings
from django.db import connection, transaction
from apps.accounts.models import DeviceSession, User
from apps.evaluation.models import Evaluation
from apps.interviews.models import Answer, AudioCleanup, Interview, InterviewItem, Job

def media_state(name):
    observed_at = datetime.now(timezone.utc).isoformat()
    if not name:
        return "no_path", observed_at
    if not isinstance(name, str) or not re.fullmatch(r"[a-f0-9]{32}\.audio", name):
        return "unsafe", observed_at
    try:
        path = Path(settings.PRIVATE_MEDIA_ROOT).resolve(strict=True) / name
    except OSError:
        return "unknown", observed_at
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return "absent", observed_at
    except OSError:
        return "unknown", observed_at
    return ("present" if stat.S_ISREG(mode) else "unsafe"), observed_at


phase, run_id, target_interview, target_item = sys.argv[1:]
if phase not in {"absent", "before-upload", "recognized", "after-finish", "before-delete",
                 "after-delete", "failure", "recovery"}:
    raise SystemExit(2)
if not re.fullmatch(r"M05\.[A-Za-z0-9_]+", run_id):
    raise SystemExit(2)
email = sys.stdin.readline().strip()
key_text = sys.stdin.readline().strip()
try:
    key = bytes.fromhex(key_text)
except ValueError:
    raise SystemExit(2)
if (not re.fullmatch(r"p8-m05-[a-zA-Z0-9._-]+@example\.com", email)
        or (len(key) != 32 and not (not key and phase in {"failure", "recovery"}))):
    raise SystemExit(2)
for target in (target_interview, target_item):
    if target and str(UUID(target)) != target:
        raise SystemExit("invalid M05 target")
now = datetime.now(timezone.utc)
with transaction.atomic():
    with connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    owners = User.objects.filter(email__iexact=email).values_list("pk", flat=True)
    interviews = Interview.objects.filter(owner_id__in=owners)
    items = InterviewItem.objects.filter(interview__in=interviews)
    result = {
        "phase": phase, "run": run_id, "utc": now.isoformat(),
        "target_interview": target_interview, "target_item": target_item,
        "accounts": owners.count(),
        "interviews": list(interviews.order_by("pk").values("id", "state", "mode", "question_count")),
        "items": list(items.order_by("pk").values("id", "interview_id", "state", "ordinal")),
        "evaluations": list(Evaluation.objects.filter(item__in=items).order_by("pk").values("id", "status")),
        "sessions": list(DeviceSession.objects.filter(user_id__in=owners).order_by("pk")
                         .values("id", "revoked_at", "expires_at")),
        "answers": [],
    }
    for answer in Answer.objects.filter(item__in=items).order_by("pk"):
        marker = AudioCleanup.objects.filter(audio_name=answer.audio_path).first() if answer.audio_path else None
        file_state, file_utc = media_state(answer.audio_path)
        result["answers"].append({
            "id": answer.pk, "item_id": answer.item_id, "kind": answer.kind,
            "state": answer.state, "input_type": answer.input_type,
            "text_present": bool((answer.transcript or "").strip()),
            "text_hmac": hmac.new(key, (answer.transcript or "").encode(), hashlib.sha256).hexdigest() if key else None,
            "marker_present": marker is not None, "marker_completed": bool(marker and marker.completed_at),
            "marker_completed_at": marker.completed_at if marker else None,
            "file_state": file_state, "file_utc": file_utc,
            "jobs": list(Job.objects.filter(answer=answer).order_by("pk").values(
                "id", "stage", "attempt", "state", "physical_attempts", "oauth_attempts",
                "error_code", "queue_deadline", "deadline",
            )),
        })
print(json.dumps(result, default=str))
```

```bash
umask 077
small_private_file() (
  local target=$1 mode owner
  [[ -f "$target" && ! -L "$target" ]] || return 2
  mode=$(stat -f %Lp -- "$target") || return 2
  owner=$(stat -f %u -- "$target") || return 2
  [[ "$mode" == 600 && "$owner" == "$EUID" ]] || return 2
)
init_m05_probe() {
  private_dir "$M05_RUN" || return 2
  [[ "${M05_RUN%/*}" == "$PRIVATE_DIR" ]] || return 2
  M05_RUN_ID=${M05_RUN##*/}
  LIVE_EMAIL_FILE="$M05_RUN/live.email"
  small_private_file "$LIVE_EMAIL_FILE" || return 2
  (set -o noclobber; openssl rand -hex 32 >"$M05_RUN/transcript.key") || return 2
  sha_file "$LIVE_EMAIL_FILE" | seal_once "$M05_RUN/address.sha256" || return 2
  sha_file "$M05_RUN/transcript.key" | seal_once "$M05_RUN/transcript-key.sha256" || return 2
  M05_DIAGNOSTIC_ONLY=0
}
load_m05_probe() {
  local reserved="$P8/live-apk-stt.reserved" saved_run saved_id approval utc apk ca iid item window cap digest saved key_digest
  private_dir "$PRIVATE_DIR" && private_dir "$reserved" || return 2
  small_private_file "$reserved/reservation.txt" || return 2
  {
    IFS= read -r saved_run && IFS= read -r saved_id && IFS= read -r approval && IFS= read -r utc &&
    IFS= read -r apk && IFS= read -r ca && IFS= read -r iid && IFS= read -r item &&
    IFS= read -r window && IFS= read -r cap
  } <"$reserved/reservation.txt" || return 2
  [[ "${saved_run%/*}" == "$PRIVATE_DIR" && "${saved_run##*/}" == "$saved_id" &&
     "$saved_id" == M05.* && "$apk" == "$TESTED_SHA" && "$ca" == "$TESTED_CA_SHA" &&
     "$iid" =~ ^[0-9a-f-]{36}$ && "$item" =~ ^[0-9a-f-]{36}$ &&
     -n "$approval" && -n "$utc" && -n "$window" && "$cap" =~ ^[123]$ ]] || return 2
  M05_RUN="$saved_run"
  M05_RUN_ID="$saved_id"
  LIVE_INTERVIEW_ID="$iid"
  LIVE_ITEM_ID="$item"
  LIVE_EMAIL_FILE="$M05_RUN/live.email"
  private_dir "$M05_RUN" && small_private_file "$LIVE_EMAIL_FILE" || return 2
  saved=$(read_sha "$M05_RUN/address.sha256") || return 2
  digest=$(sha_file "$LIVE_EMAIL_FILE") || return 2
  [[ "$saved" == "$digest" ]] || return 2
  M05_DIAGNOSTIC_ONLY=1
  if small_private_file "$M05_RUN/transcript.key"; then
    saved=$(read_sha "$M05_RUN/transcript-key.sha256") || return 2
    key_digest=$(sha_file "$M05_RUN/transcript.key") || return 2
    [[ "$saved" == "$key_digest" ]] || return 2
    M05_DIAGNOSTIC_ONLY=0
  fi
}
live_probe() {
  local phase=$1 code output email key=
  code=$(cat -- "$PRIVATE_DIR/m05-live-probe.py") || return 2
  output=$(mktemp "$M05_RUN/$phase.XXXXXX") || return 2
  IFS= read -r email <"$LIVE_EMAIL_FILE" || return 2
  if [[ "$M05_DIAGNOSTIC_ONLY" == 0 ]]; then
    IFS= read -r key <"$M05_RUN/transcript.key" || return 2
  else
    [[ "$phase" == failure || "$phase" == recovery ]] || return 2
  fi
  printf '%s\n%s\n' "$email" "$key" |
    "${C[@]}" exec -T backend python -E -c "$code" \
      "$phase" "$M05_RUN_ID" "${LIVE_INTERVIEW_ID:-}" "${LIVE_ITEM_ID:-}" >"$output" || return 2
  printf '%s\n' "$output"
}
```

Команды будущего прогона и критерии в указанном порядке:

| Команда | Отдельная проверка |
|---|---|
| `absent=$(live_probe absent)` до регистрации | 0 аккаунтов и доменных записей по новому синтетическому адресу. |
| `before_upload=$(live_probe before-upload)` после setup и до резерва | Один account, ожидаемая активная training на 1 вопрос, совпадают interview/item UUID. Один APK DeviceSession. Answer/Job/Evaluation отсутствуют. |
| `recognized=$(live_probe recognized)` после UI STT | Тот же активный training, одна main audio Answer `transcript_ready`, непустой текст, одна completed transcription Job с `attempt=1` и `physical_attempts=1`, marker создан. Сохранить наблюдаемые `file_state/file_utc` и marker. Файл может уже отсутствовать. |
| `after_finish=$(live_probe after-finish)` после адресного API finish | Тот же training и Answer `cancelled`, 0 оценок. APK DeviceSession активна; дополнительная API DeviceSession отозвана. |
| `before_delete=$(live_probe before-delete)` непосредственно перед подтверждением DELETE | Тот же target/Job и transcript HMAC, UTC файла и состояние marker до запроса. При `absent` и completed marker отметить auto-cleanup до DELETE. При absent/pending до DELETE сделать ограниченное повторное чтение с интервалом 1 с до 10 с, сохраняя каждый snapshot. Если marker завершился только после запроса, фиксировать отсутствие файла до DELETE и durable cleanup отдельно. При `present` перед запросом и `absent` после записать только окно наблюдения. `unsafe/unknown` требуют диагностики. |
| `live_probe after-delete` каждые 5 с, не более 120 с | Сохранять отдельные снимки. Сравнить IDs и HMAC с recognized, marker completed, файл отсутствует. Отдельно UI-уведомление и DELETE 202. Если файл исчез до DELETE, отметить auto-cleanup. Существующие AudioDeleteEndpointTests/CleanupTests из P8.4-02 дают evidence причинности DELETE. Общий sweeper продолжает работать. |
| `live_probe recovery` после logout | APK DeviceSession отозвана; отдельно подтвердить host mic off, возврат к controlled origin и профиль A. Выполнить `post-window` audit и проверку прокси-границ. |

Для свежей попытки сначала положить синтетический адрес в `$M05_RUN/live.email` с 0600, затем вызвать `init_m05_probe || exit 2` перед регистрацией. Для восстановления вызвать только `load_m05_probe || exit 2`: ключ не генерируется заново. При отсутствии исходного ключа доступны только `failure/recovery`. Проверку равенства текста оставить BLOCKED. При повреждённой/неполной записи резерва не восстанавливать её по догадке; для адресного recovery подтвердить target/адрес по первичным evidence и остановиться при неоднозначности. Любое расходованное состояние блокирует повторный upload.

После UI и всех checkpoint запустить отдельный success validator. `events.json` строится из закрытых логов main/controlled proxy только для подтверждённого окна и этой попытки. Поля `run, start, end, finish, api_logout, delete, apk_logout` — UTC с долями секунды или вложенные `{utc, http}` для HTTP событий. `upload_http_events[]` хранит все входные POST с `utc`, `method`, `http` и безопасной корреляцией; `logical_upload_count` задаёт число логических операций по inventory. Каждая запись содержит подтверждённую корреляцию того же item и ключа без раскрытия ключа; неоднозначная связь — BLOCKED. Разрешены предшествующие 401/429 и повторные 202, первый 202 задаёт границу recognized; все POST должны находиться в окне. Для main proxy сверять route/UUID и timestamp из `docker compose logs --timestamps --since "$START_UTC" --until "$END_UTC" proxy`, исключать тела/заголовки, проверять что upload_http_events для всех POST того же item с подтверждением одной логической операции. Ambiguous DELETE/logout не маркировать как подтверждённые, сохранить диагностическую причину. `scope_verified` ставится только при подтверждённой корреляции, `submit_count` и `retry_count` должны быть нулём для target. Нужен также валидный `post-window.json`. `cleaned` — последний snapshot после завершения durable cleanup, `logged_out` — read-only snapshot после APK logout; оба принадлежат исходному `M05_RUN_ID`. Ошибка проверки оставляет первичное evidence, выполняется только recovery.

```bash
"$RPY" -E - "$M05_RUN" "$absent" "$before_upload" "$recognized" "$after_finish" \
  "$before_delete" "$cleaned" "$logged_out" <<'PYM05CHECK'
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys


def require(condition, label):
    if not condition:
        raise SystemExit(f"FAIL M05 {label}")


def utc(value):
    parsed = datetime.fromisoformat(value)
    require(parsed.utcoffset() is not None, "UTC timestamp")
    return parsed.timestamp()


run = Path(sys.argv[1])
try:
    absent, before, recognized, finished, predelete, cleaned, out = (
        json.loads(Path(path).read_text()) for path in sys.argv[2:]
    )
    admission, preaudit, postaudit, events = (
        json.loads((run / name).read_text()) for name in
        ("admission.json", "pre-upload.json", "post-window.json", "events.json")
    )
except (OSError, ValueError):
    print("BLOCKED M05 missing or invalid audit input", file=sys.stderr)
    sys.exit(2)
phases = (absent, before, recognized, finished, predelete, cleaned, out)
require([s["phase"] for s in phases] == ["absent", "before-upload", "recognized",
        "after-finish", "before-delete", "after-delete", "recovery"], "snapshot phases")
require(all(s["run"] == run.name for s in (*phases, admission, preaudit, postaudit, events)),
        "attempt identity")
require([s["phase"] for s in (admission, preaudit, postaudit)] ==
        ["admission", "pre-upload", "post-window"], "audit phases")
for key in ("identity", "apk_sha", "ca_sha"):
    require(admission[key] == preaudit[key] == postaudit[key], "post-window drift")
for snapshot in (admission, preaudit, postaudit):
    try:
        tls_bytes = Path(snapshot["tls_path"]).read_bytes()
        tls = json.loads(tls_bytes)
        gate = Path(tls["gate_log"]).read_bytes()
        require(hashlib.sha256(tls_bytes).hexdigest() == snapshot["tls_sha"], "TLS receipt SHA")
        require(hashlib.sha256(gate).hexdigest() == tls["gate_sha"], "TLS gate SHA")
        require(tls["phase"] == snapshot["phase"] and tls["ca_sha"] == snapshot["ca_sha"]
                and tls["proxy"] == snapshot["identity"]["main"]["proxy"][0]
                and utc(tls["utc"]) <= utc(snapshot["utc"]), "TLS receipt binding")
    except (OSError, KeyError, ValueError, TypeError):
        raise SystemExit(2)
times = [utc(s["utc"]) for s in phases]
require(all(a < b for a, b in zip(times, times[1:])), "snapshot order")
require(events["scope_verified"] is True and events["submit_count"] == events["retry_count"] == 0,
        "scoped no-submit/no-retry trace")
uploads = events["upload_http_events"]
if not uploads or events.get("upload_correlation_verified") is not True:
    raise SystemExit(2)  # неоднозначная корреляция — BLOCKED evidence
require(events["logical_upload_count"] == 1, "logical upload count")
require(all(e["method"] == "POST" and e["http"] in (401, 429, 202) for e in uploads), "upload replay")
upload_times = [utc(e["utc"]) for e in uploads]
require(upload_times == sorted(upload_times), "upload replay order")
require(all(utc(events["start"]) <= t <= utc(events["end"]) for t in upload_times), "upload replay window")
accepted = [utc(e["utc"]) for e in uploads if e["http"] == 202]
require(bool(accepted), "accepted upload")
require(uploads[-1]["http"] == 202, "last upload accepted")
upload = accepted[0]
http_phases = ("finish", "api_logout", "delete", "apk_logout")
require([events[k]["http"] for k in http_phases] == [200, 204, 202, 204], "proxy statuses")
finish, logout_api, delete, logout_apk = (utc(events[k]["utc"]) for k in http_phases)
require(utc(admission["utc"]) <= times[0] and times[1] <= utc(preaudit["utc"]) <= upload
        and utc(events["start"]) <= upload <= times[2] <= finish <= logout_api <= times[3]
        and times[4] <= delete <= times[5] <= logout_apk <= times[6]
        and logout_apk <= utc(events["end"]) <= utc(postaudit["utc"]), "event/snapshot order")
require(absent["accounts"] == 0, "fresh synthetic account")
require(not any(absent[k] for k in ("interviews", "items", "answers", "evaluations", "sessions")),
        "fresh synthetic inventory")
require(not before["answers"] and not before["evaluations"], "before-upload inventory")
iid, item_id = before["target_interview"], before["target_item"]
require(bool(iid and item_id), "target UUIDs")


def training(snapshot, state):
    require(snapshot["accounts"] == 1 and not snapshot["evaluations"], "one account, no evaluation")
    require((snapshot["target_interview"], snapshot["target_item"]) == (iid, item_id), "target drift")
    require(len(snapshot["interviews"]) == 1 and len(snapshot["items"]) == 1, "training size")
    expected = {"id": iid, "state": state, "mode": "training", "question_count": 1}
    require(snapshot["interviews"][0] == expected, "interview state")
    require(snapshot["items"][0]["id"] == item_id and snapshot["items"][0]["interview_id"] == iid, "item ID")


training(before, "active")
training(recognized, "active")
for snapshot in (finished, predelete, cleaned, out):
    training(snapshot, "cancelled")
require(len(recognized["answers"]) == 1, "one audio answer")
answer = recognized["answers"][0]
require(answer["kind"] == "main" and answer["input_type"] == "audio" and answer["item_id"] == item_id,
        "audio answer identity")
require(answer["state"] == "transcript_ready" and answer["text_present"] and answer["marker_present"],
        "recognized state")
require(len(answer["jobs"]) == 1 and bool(answer["text_hmac"]), "one job and transcript HMAC")
job = answer["jobs"][0]
require((job["stage"], job["state"], job["attempt"], job["physical_attempts"], job["oauth_attempts"]) ==
        ("transcription", "completed", 1, 1, 0), "STT consumption")
for snapshot in (finished, predelete, cleaned, out):
    require(len(snapshot["answers"]) == 1, "preserved answer count")
    row = snapshot["answers"][0]
    require(row["id"] == answer["id"] and row["state"] == "cancelled", "preserved answer")
    require(row["text_hmac"] == answer["text_hmac"] and row["text_present"], "preserved transcript")
    require(row["jobs"] == [job], "preserved transcription job")
observations = (recognized, predelete, cleaned)
for snapshot in observations:
    observed = snapshot["answers"][0]
    require(utc(snapshot["utc"]) <= utc(observed["file_utc"]), "file observation clock")
    require(observed["file_state"] in {"present", "absent"}, "unsafe or unknown media")
pre = predelete["answers"][0]
post = cleaned["answers"][0]
require(utc(pre["file_utc"]) <= delete <= utc(post["file_utc"]), "media observation window")
require(post["marker_completed"] and post["file_state"] == "absent", "durable cleanup")
if pre["file_state"] == "absent":
    print("file_absent_before_delete=true")
    if pre["marker_completed"]:
        print("auto_cleanup_before_delete=true")
    else:
        print("marker_completed_after_observation=true")
else:
    print("file_disappeared_inside_observed_delete_window=true")
require(len(before["sessions"]) == 1 and before["sessions"][0]["revoked_at"] is None, "APK session before")
apk_sid = before["sessions"][0]["id"]
sessions = {row["id"]: row for row in finished["sessions"]}
require(len(sessions) == 2 and apk_sid in sessions and sessions[apk_sid]["revoked_at"] is None,
        "APK session after API finish")
api_sid, = set(sessions) - {apk_sid}
require(sessions[api_sid]["revoked_at"] is not None, "API logout")
require({row["id"] for row in out["sessions"]} == {apk_sid, api_sid}
        and all(row["revoked_at"] for row in out["sessions"]), "APK logout")
print("PASS M05 read-only identity, post-window audit, transcript unchanged, cleanup and logout")
PYM05CHECK
```

> `auto_cleanup_before_delete=true` означает отсутствие файла уже на том же снимке before-delete. Если файл был непосредственно перед нажатием, доказано окно исчезновения, а не причинность. При работающем sweeper причинность DELETE подтверждается существующими AudioDeleteEndpointTests/CleanupTests. Собственный UI DELETE, `202` и уведомление остаются обязательными. Синтетически проверить auto-cleanup до recognized и между recognized и before-delete, переставленные фазы, ложный timestamp, отсутствие лога, unsafe media и перезапуск shell после mkdir резерва. Возобновление предназначено для наблюдения и очистки того же аккаунта.

**Аварийный маршрут.** Сразу сохранить `live_probe failure` и окно proxy/worker/native. Исключить новые upload/retry/submit. При активной Job дождаться терминальности в оставшихся исходных queue/processing deadlines либо вызвать штатное DELETE из APK выделенного аккаунта для инвалидации активной STT и постановки durable marker. Уже отправленный запрос остаётся в аудите. После терминализации закрыть активный training тем же адресным API finish. Для исходного failed Answer допустимо состояние failed после закрытия, к такой записи не применять success assertions. При непринятом upload ожидаются 0 Answer/Job, marker для отсутствующего файла не требуется. После корректирующих действий снять новый `live_probe recovery`, проверить отсутствие созданного аудио или durable cleanup, отозвать APK/API сессии, выключить host mic и подтвердить origin/профиль A в controlled. При недоступном UI сохранить отдельный исход, остановить APK только на именованном release AVD и завершить адресное восстановление выделенной учётной записи до дальнейших M-кейсов. Аварийный API DELETE, если нужен для очистки того же синтетического аккаунта, фиксируется как recovery и не засчитывается как UI DELETE. Не требовать marker при отсутствии принятого upload. `restore=BLOCKED` записывать отдельно от уже установленного FAIL. Будущие синтетические проверки покрытия collector/validator — auto-cleanup до recognized, cleanup после DELETE, отказ до Job, active timeout, failed Answer и множественные Job. [Автоочистка](../apps/interviews/worker.py#L532) · [Cleanup](../apps/interviews/audio/cleanup.py#L25) · [Finish и инвалидация](../apps/interviews/services.py#L671)

### 9.3 Вспомогательный API finish и проверки на APK

После записи/прослушивания/распознавания на APK и кадра правки нажать «Вернуться к вопросу». Это действие открывает главную, поскольку processing заменил стек экраном transcript. «Продолжить» снова откроет тот же transcript. Finish через API — вспомогательное закрытие конкретного training и серверное evidence. Самостоятельный UI finish проверяется в M07, продуктовая доработка кнопки понадобится только при новом требовании finish прямо с успешного transcript.

Сохранить один `Idempotency-Key` finish до вызова и использовать при любом допустимом сетевом replay этого действия, без нового ключа. При неопределённом результате проверить DB/GET и не повторять действие с новым ключом. У Driver предусмотрен ограниченный replay 429 с тем же ключом, указать число POST отдельно. До логина проверить TTY, записать список активных APK DeviceSession из recognized. Проверить `GET detail` с ожидаемыми interview/item/audio IDs. В `finally` отозвать отдельную API-сессию и сохранить свой результат без затирания исходного FINISH. Затем по after-finish snapshot сверить, что создан только один новый API DeviceSession с `revoked_at`, а прежняя APK DeviceSession ещё активна. После UI logout сверить обе как отозванные. При аварийном завершении опираться на адресные ID из failure probe, разрешая уже failed Answer и проверяя отсутствие активных Jobs перед finish.

```bash
( : </dev/tty >/dev/tty ) 2>/dev/null || exit 2
finish_key_file="$PRIVATE_DIR/M05-finish-key.txt"
if [[ ! -e "$finish_key_file" && ! -L "$finish_key_file" ]]; then
  ( set -o noclobber; "$RPY" -E -c 'from uuid import uuid4; print(uuid4())' >"$finish_key_file" ) || exit 2
fi
[[ -f "$finish_key_file" && ! -L "$finish_key_file" ]] || exit 2
main_tls_gate || exit $?
actual_ca=$(read_sha "$MAIN_TLS_EVIDENCE/ca.sha256") || exit 1
[[ "$actual_ca" == "$TESTED_CA_SHA" ]] || exit 1
FINISH_VARIANT=${FINISH_VARIANT:-success}
FINISH_PROBE=${FINISH_PROBE:-$recognized}
finish_log=$(mktemp "$PRIVATE_DIR/M05-finish.XXXXXX") || exit 2
"$RPY" -E - "$PORT" "$LIVE_EMAIL_FILE" "$FINISH_PROBE" "$MAIN_TLS_EVIDENCE/ca.crt" \
  "$finish_key_file" "$FINISH_VARIANT" >"$finish_log" <<'PYFINISH'
from getpass import getpass
import json
from pathlib import Path
import ssl
import sys
from types import SimpleNamespace
from uuid import UUID

sys.path.insert(0, "experiments/p8")
from p8_integration import Driver, check

port, email_file, probe_file, ca, key_file, variant = sys.argv[1:]
email = Path(email_file).read_text().strip()
check(email.startswith("p8-m05-") and email.endswith("@example.com"), "M05 synthetic account")
before = json.loads(Path(probe_file).read_text())
check(variant in {"success", "recovery"}, "M05 finish variant")
if variant == "success":
    check(before["phase"] == "recognized" and len(before["answers"]) == 1, "M05 live evidence")
else:
    check(before["phase"] in {"failure", "recovery"}, "M05 terminal recovery probe")
    check(not any(j["state"] in {"pending", "processing"} for a in before["answers"] for j in a["jobs"]),
          "M05 active STT before recovery finish")
iid = str(UUID(before["target_interview"]))
item_id = str(UUID(before["target_item"]))
matching = [answer for answer in before["answers"] if answer["item_id"] == item_id and answer["kind"] == "main"]
check(len(matching) <= 1, "M05 ambiguous target answer")
saved = matching[0] if matching else None
key = str(UUID(Path(key_file).read_text().strip()))
client = Driver(SimpleNamespace(origin=f"https://localhost:{int(port)}", ca=Path(ca)))
client.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
client.context.hostname_checks_common_name = False
client.context.load_verify_locations(cadata=Path(ca).read_text())
check(client.context.cert_store_stats()["x509"] == 1, "M05 single CA")
token = None
finish_rc = 0
logout_rc = 0
try:
    token = client.request("POST", "/auth/login", 200,
                           data={"email": email, "password": getpass("M05 live QA password: ")})
    current = client.detail(token, iid)
    check(current["id"] == iid and current["mode"] == "training"
          and current["state"] == "active" and len(current["items"]) == 1, "M05 finish target")
    item = current["items"][0]
    check(item["id"] == item_id and item["evaluation"] is None, "M05 item before finish")
    answer = item["main_answer"]
    if saved is not None:
        check(answer and answer["id"] == saved["id"] and answer["input_type"] == "audio"
              and answer["state"] == saved["state"], "M05 audio answer before finish")
    else:
        check(variant == "recovery" and answer is None, "M05 no accepted upload")
    if variant == "success":
        check(answer and answer["state"] == "transcript_ready", "M05 transcript state")
    result = client.request("POST", "/interviews/{id}/finish", 200, token, oid=iid, data={}, key=key)
    check(result["id"] == iid and result["state"] == "cancelled" and len(result["items"]) == 1
          and result["items"][0]["id"] == item_id and result["items"][0]["evaluation"] is None,
          "M05 finish result")
except Exception as exc:
    finish_rc = 1
    print(f"finish_error={type(exc).__name__}")
finally:
    if token is not None:
        try:
            client.request("POST", "/auth/logout", 204, token, data={"refresh": token["refresh"]})
        except Exception as exc:
            logout_rc = 2
            print(f"logout_error={type(exc).__name__}")
    else:
        logout_rc = 2
print(f"finish_rc={finish_rc} api_logout_rc={logout_rc}")
sys.exit(finish_rc or logout_rc)
PYFINISH
```

> Для аварийного пути выбрать `FINISH_VARIANT=recovery` и `FINISH_PROBE` из свежего terminal `failure/recovery`. До вызова подтвердить, что сессия ещё active. После неопределённого finish и уже cancelled прекратить повторный POST, записать состояние из GET/DB и перейти к cleanup/logout. Если исходное `recognized` ещё не создавалось, явно задать FINISH_PROBE, чтобы не зависеть от этой переменной.

**Матрица.** В карточке M05 сохранить controlled шаги 1–3 с явными результатами PATCH 200 с исправленной строкой, одного submit 202, DELETE 202, открытия результата из истории на APK, `edited_check=true`, сохранённой Evaluation и завершённой очистки. В I05/I11 указать P8.4-01 как доказательство live API PATCH и сохранения текста после удаления. Заменить live-часть на следующий текст.

> 4. На N+1 после допуска M05 и проверки фактического origin подключить выделенный синтетический аккаунт по HTTPS. Через APK записать и прослушать одну синтетическую фразу, нажать upload один раз после резервации, получить осмысленный native transcript, изменить поле и подтвердить возврат на главную. Сохранить обезличенные APK кадры поля до/после. Отдельный вспомогательный API finish закрывает конкретную тренировку. Открыть тот же cancelled результат из истории APK и подтвердить отсутствие оценки. Выполнить «Профиль → Удалить аудио → Удалить» на APK, сверить уведомление и DELETE 202 отдельно от durable marker и файла. Закончить APK logout, host mic off и доказанным возвратом на controlled под A. UI finish засчитывается в M07. Локальная правка видна на APK; live сохранение PATCH подтверждают I05/I11. Вспомогательный API не засчитывается за UI запись, загрузку, редактирование или удаление.

В строку M05 и критерий карточки добавить `«PASS по controlled и live APK, одному физическому резерву и одному доказанному native POST, нулю submit/retry/LLM, сохранённому транскрипту, cleanup и возврату. Продуктовый отказ при доступной среде, более одного резерва/вызова, вторая Job, потеря текста или нарушенная очистка при работающем sweeper → FAIL. Отсутствие допуска/TTY/аудио/изоляции/наблюдаемости → BLOCKED до upload. Поздняя недоступность наблюдения/возврата → запись отдельно от уже установленного FAIL»`.

**Чек-лист.** P8.5-01 — `«M05 live: один APK upload/Job с отдельно согласованным cap B, одноразовая резервация и неизменный admission/pre-upload/post-window. APK запись/прослушивание/upload/STT/правка/история/DELETE/logout, вспомогательный API finish и его отдельный logout, counts и before-delete/after-delete. Успех требует ровно одного физического резерва, одного доказанного native POST и нуля LLM. Отметить auto-cleanup, окно исчезновения файла или аварийное восстановление отдельно. Без live-допуска выполнить независимые controlled проверки, выпуск остаётся открыт»`. [Навигация](../../mobile/aiinterview/app.py#L1220) · [Транскрипт](../../mobile/aiinterview/flows.py#L146) · [Live API P8.4-01](../../experiments/p8/p8_integration.py#L275)

## 10. Связи плана, матрицы и чек-листа и актуальный этап 4

| Место замены / вставки | Готовый текст |
|---|---|
| План, `«Порядок без циклов»` и P8.7-00 | «Main TLS P8.7-00 зависит от P8.2-03 и предшествует P8.6-01. Controlled TLS с CA кандидата запускается после появления N+1, отдельно перед R03/M и после изменений стенда». |
| План, P8.6-01 `«Зависимости»` и открытый пункт чек-листа | «P8.2-01, применимый A05, main TLS gate P8.7-00 и подтверждённый ключ. Переход к этапу 5 разрешён решением владельца; тяжёлый выпуск ждёт освобождения QA AVD и build cache и остальных условий. Изучение и статические правки release-плана независимы от статуса A07». |
| План, P8.7-01 и P8.5-01 `«Зависимости»`, матрица R03/R05/M01 и преамбула M, чек-лист P8.7-01/P8.5-01 | «P8.7-01 использует P8.6-01, P8.5-00 и P8.4-02. R03 update и R05 backup на release AVD. Clean N+1 подтверждает clean install и login, затем один M01 под C. P8.5-01 требует P8.7-01 и применимые P8.4-01/02. Отдельный допуск M05 требуется для live-фазы M05 и через её PASS для публикации. Независимые controlled проверки выполняются при своих предпосылках. В P8.5-01 ссылка на тот же M01, затем M02–M11». |
| Матрица, строка I13 целиком | «I13 — полное удаление аккаунта и повторный старт. Серверное evidence — сохранённые isolated account-deletion/audio tests P8.3-01/P8.4-02: токены отозваны, данные и файлы удалены по policy, durable marker. Release evidence — P8.7-01/R05 и M10 на SHA N+1. Нарушение очистки, отзыва или повторного старта — FAIL; отсутствующее применимое evidence — BLOCKED». Удалить общую ссылку `P8.7`. |
| Чек-лист, закрытый пункт P8.4-02 до `«PASS»` | «I06, I09–I12, серверное evidence I13, controlled HTTP и stop/return Redis только в отдельном проекте. Ссылка на A01 fault и account-deletion/audio tests. Клиентская часть I13 проверяется P8.7-01/R05 и M10, до публикации». Сохранить чекбокс и весь доступный исторический PASS сервера. |
| План и чек-лист P8.7-02, матрица R04 | «До публикации R01/R02/R03/R05, обязательные A/I/M с применимым evidence, закрытый A07 и принятое решение владельца об историческом инциденте, повторный main TLS/LAN gate и verifier для SHA N+1, канал владельца. Exclusive rename → передача → R04 PASS → P9». Снять все формулировки «R01–R05 до публикации». |
| План общий договор, матрица преамбула M, чек-лист по R03/R05 и M, итоговая сводка | «Один SHA N+1 во всех R03/R05/M01–M11/R04. Доказательства содержат APK/CA SHA, AVD/serial, обезличенного владельца синтетического кейса, origin по фазе, UTC-окно, ID и статусы. Исход и восстановление среды фиксируются раздельно». |
| План P8.7-02 `«Завершение»` и финальный пункт чек-листа | «Завершать controlled только после всех потребителей: P8.7-01, P8.5-01 и всех остальных подтверждённых потребителей. При BLOCKED выпуска сначала сверить владельцев окна и открытые действия. Пока стенд нужен, сохранить его состояние и передать evidence, down отложить. После последнего потребителя выполнить текущую процедуру cleanup только своего проекта, с сохранением volumes». |

**Проверка графа.** `P8.7-00(main) → P8.6-01 → P8.7-01 (R03/R05/M01) → P8.5-01 (M02–M11) → технический R04 → публикация → передача → итоговый R04 → P9`. `I13 = серверное isolated evidence + R05 + M10`, его используют до технического R04. `P8.7-01` не ждёт полного `P8.5-01`. A06/A07 и P8.4-01/02 входят как уже определённые технические предпосылки. Отдельно проверять release admission и исторический live budget. M01 учитывается однократно.

**Актуальный этап 4.** По [решению владельца](stage4_diagnostics/P8_STAGE_4_OWNER_DECISION.md) `P8_STAGE_4_COMPLETED`; переход к этапу 5 разрешён при выполнении остальных условий. A05 на актуальном дереве после патча — 153 passed, 11 deselected, 0 skipped, exit 0. A06 сохраняет полный исторический 9/9 и адресный 2/2 после патча (7 deselected, 0 skipped, два штатных Flutter exit 0). Переносить эти результаты при применимом baseline, повторять только затронутый gate при конкретном drift. Основной патч уже применён. Сохранить актуальные строки A05/A06/A07 и продолжать с первого незакрытого шага этапа 5. [Чек-лист](P8_EXECUTION_CHECKLIST.md) · [Журнал проверок](stage4_diagnostics/p8-stage4-review-verification.txt) · [Follow-up этапа 4](stage4_diagnostics/P8_STAGE_4_FOLLOWUP.md#повторные-android-проверки)

- A07 guarded normal и unavailable технически PASS. Normal 19:06–19:09 UTC с APK SHA `6a1f6538551e4679baacae73583786cc3e718531510edc19ac379dc7f1688850`, unavailable 19:34–19:40 UTC с APK SHA `21882e5dfaf4fce891dcaf80b4634bc862fd6f7b3962e7395f9ee1a37741d30b`. Оба имеют отдельные receipts, один pytest PASS, teardown ACK и Flutter exit 0. Для unavailable подтверждены terminal jobs, отсутствие новых live вызовов, возврат worker normal, viewport и остановка AVD. Первая unavailable 19:11:05–19:16:15 UTC — FAIL по таймауту диалога микрофона, без voice upload; позднее повтор прошёл. Вторая неуспешная попытка также сохранена в журнале. Этап 4 закрыт решением владельца. QA APK и необезличенные логи остаются в приватном staging. [Журнал проверок](stage4_diagnostics/p8-stage4-review-verification.txt) · [Чек-лист](P8_EXECUTION_CHECKLIST.md)

- Исторический `live_budget=FAIL` за 2026-12-07 17:12–17:16 UTC сохраняется отдельно. Один синтетический main submit, +1 OAuth и +1 generation, без дополнительной native STT по доступным данным. Main proxy → DB связан по UUID. Worker HTTP подтверждён окном и счётчиками, полной изначальной картины чужих строк и media нет. Эти ограничения приняты в [решении владельца](stage4_diagnostics/P8_STAGE_4_OWNER_DECISION.md). Новых live вызовов для расследования не выполнять. Действуют отдельные release-гейты и решение по M05; решение об этапе 4 не означает PASS подписанного APK. [Архивная корреляция](stage4_diagnostics/a07-evidence-recovered.txt) · [Решение владельца](stage4_diagnostics/P8_STAGE_4_OWNER_DECISION.md)
- A01–A04, принятые backup/migrations, I01–I11, fault HTTP и P8.4-01 live/OAuth переиспользовать при применимом evidence. Повтор нужен при конкретных изменении или пробеле. Release проверки отделены от QA debug.

## Открытые решения и предпосылки

| Кто и что подтверждает | Что блокируется до подтверждения |
|---|---|
| Переход к этапу 5 разрешён [решением владельца](stage4_diagnostics/P8_STAGE_4_OWNER_DECISION.md); исторический A07 budget FAIL и границы аудита сохранены | Решение выполнено; остальные технические гейты и отдельный допуск M05 действуют |
| Владелец отдельно утверждает бюджет M05 по проверенному main cap. При B>1 и требовании cap=1 main-вариант закрыт до отдельного решения | Live M05 до регистрации и резерва. P8.4-01 и его лимиты сохранены |
| Владелец подтверждает историю applicationId и max versionCode, выбирает ключ и закрепляет публичный pin; восстановимую копию подтверждают на host после двух unsigned сборок | История и pin до unsigned packaging; проверка копии до signing |
| Владелец выбирает защищённый канал, после передачи доступна квитанция или подтверждение с SHA | Предпубликационный вход и итоговый R04 |
| Исполнитель сверяет toolchain/snapshot и локальные Android Python/Pub/Gradle зависимости через offline packaging без пароля, TLS bind и CA/leaf, доступ к QA и native STT, AVD/LocalTransport и аудиомаршрут | Соответствующие технические гейты. Системное разрешение микрофона нужно от владельца только при фактическом запросе ОС |

При переносе правок свести изменения открытого пункта P8.5-01 в одну запись с M01 из clean AVD, M02–M11 на release, а также явными M05/M08/M11. Результат переноса проверяется по соответствию девяти разделов этому документу и по отсутствию цикла R04/M01. Ни один исход исполнения в черновике не присваивается.


## Реализация и оставшиеся блокеры для независимого статического ревью

Реализация идёт последовательными самостоятельными подэтапами; переход к следующему требует принятого результата предыдущего, без запуска подписания до приёмки обоих unsigned:

1. **F2 / входы:** утвердить snapshot, provenance и inventory, реализовать подготовку двух свежих work и allowlist env, offline настройки и F2 receipt из §3. Независимо проверить, что критерий не приписывает полной изоляции; подтвердить pre/post inventory и отсутствие старых outputs. Сохранить оставшийся риск host-файлов и IPC в release evidence.
2. **R02 / состав:** реализовать observer именованных `packageRelease` inputs и независимое преобразование producer outputs в ожидаемую карту из §1. Сохранить staging каждого run и проверять вложенные архивы по их производителям. Проверяющий утверждает алгоритм и rules до сборок. Недостающий producer или неизвестная трансформация — BLOCKED до отдельного решения; не добавлять javaagent/trace заранее.
3. **Две полные unsigned сборки:** поочерёдно N и V на Mac с receipt каждого запуска; проверить полный состав, recursive audit, сертификаты/CA, zipalign и independently approved manifests. Затем запечатать pair intent с обоими aligned SHA. Исторический 585/585 не является доказательством для N/V.
4. **Подпись и продолжение:** проверить восстановимый ключ и TLS, подписать только принятые aligned файлы без сборки; сравнить payload и сертификаты, пройти принятые verifier и resume-v. Далее неизменённые R03/R05, M и R04 по §5–10. Запрещены новая компиляция после приёмки и повторная подпись иного unsigned SHA в старом intent.

Пока план не прошёл независимое ревью и эти этапы не выполнены, F2/R02 и выпуск BLOCKED. Согласование бюджета M05 остаётся отдельным условием live M05 и публикации. Подтверждение полной изоляции VM не является условием новой редакции.

## Сверка адресной перепроверки

| Замечание | Изменение и фактически выполненная проверка |
|---|---|
| F1 High | §3: обе unsigned сборки передают Flet native env, выполняют config-only и полную штатную `assembleRelease` и graph; init запрещает Download и проверяет tarball всех трёх ABI. Статически сверены `build_base.py`, `processes.py`, `build.gradle.kts`, `python_versions.properties` и wrapper 9.3.1. Полный запуск и новый критерий контролируемых входов ещё не проверены. |
| F2 High | §3: по решению владельца установлен менее строгий критерий контролируемых входов на доверенном Mac. Полная изоляция и запрет доступа к файлам/IPC хоста не заявляются; нужны независимое статическое ревью, реализация и evidence обоих запусков. |
| R02 High | §1/§3: две полные unsigned сборки, `signingConfig = null`, zipalign, version-specific манифесты с SHA контейнеров и подпись того же aligned input. Статически сверены локальные Flet template и Gradle цепочка. Способ независимой карты из producer inputs определён в §1; collector ещё не реализован, требуется проверить оба запуска и неизменность payload после подписи. R02 до этого BLOCKED. |
| F3 High | §3: commit и линейная цепочка receipt теперь относятся к подписи; V retry допускается только для того же approved aligned SHA, новая упаковка требует нового intent. Статически сверены запись и чтение цепочки. Старые заглушки не подтверждают новую редакцию; новые тесты не запускались. |
| R04 Medium | §5: intent получателя/ID/SHA, UNKNOWN после прерывания, сверка перед повтором и свежие receipts. Статически сверено с publication-done и final без CAND; доставка не выполнялась. |
| F5 Medium | §9.1/9.2: фазовый TLS JSON связан с фактическим proxy collector, gate SHA и итоговым validator; исправлен отсутствовавший `hashlib` в heredoc итоговой проверки. Статически сверены сигнатуры и данные трёх фаз; реальный gate не запускался. |
| F6 Medium | §9.2: упорядоченные 401/429/202, первая 202, все события в окне и одна логическая операция; неоднозначная корреляция BLOCKED. Статически сверено с контрактом и существующим before-delete. Новые тесты не запускались. |
| F7 Medium | §10 и преамбула: решение владельца закрывает этап 4 и разрешает переход при остальных условиях; датированный FAIL попытки и исторический бюджет сохранены, M05 отдельно ожидает решения. Сверены owner decision и итоговое ревью этапа 4. |

Историческая проверка предыдущей редакции: I13/R04 ацикличен, single-PEM CA и peer leaf gate сохранены. Тогда синтаксически разобраны Bash-блоки (`bash -n`), самостоятельные Python-блоки и Python heredoc; это не подтверждает работоспособность runbook. Новые тесты, probe и сборки не выполнялись. Этот срез не является утверждением реализации или release-допуском.

## Независимое адресное статическое ревью P8.6-01

**Вердикт — CHANGES_REQUIRED. Блокирующих замечаний: 9.** Область: изменённые контракты F2/R02 в §1–3, их входы и выходы, непосредственные зависимости и граница текущей реализации. Порядок проверен по двум материалам о блокерах, установленному Flet 1.1.4, Flutter 3.47.9, Gradle 9.3.1, serious_python 6.1.3, serious_python_android 6.1.4 и существующим скриптам. Для внутренней поверхности AGP сверены зафиксированные в follow-up свойства и сохранённые выходы. Соответствие будущего запуска остаётся условием приёмки. Критерий доверенного Mac принят в заданной редакции, полной изоляции и VM не требуется. Ниже исправления для architect, исходные требования выше оставлены для сверки.

### P8.6-R1 · Устранить цикл между unsigned N/V и pair-intent

**Проблема.** §3 требует записать intent «до N» и сверять его в дочерней сборке, хотя его тело читает результаты обеих сборок. Путь исходного template тоже объявлен отдельно от фактического template в Flet cache. Фраза «до N» в комментарии о R01 не уточняет границу. [Противоречащий порядок и тело intent](#неизменяемый-intent-и-состояния-resume) · [Приёмка unsigned](#приёмка-unsigned-и-подпись)

**Исправление.** В §3 перед `prepare_packaging_env` дать единственную последовательность. Взять pair lock, выделить PRIVATE_DIR, выбрать N/V и публичный pin, пройти host preflight/TLS, утвердить snapshot, CA, template и входы F2. До Flet закрепить SHA существующего `pair-inputs.json` и входных manifests/tool input inventory в R01 как входное решение. Из этого решения передать каждому unsigned его context, approved cache/toolchain/template и build number. Проверить и шаблон, фактически прочитанный Flet, по тому же SHA. Последовательно выполнить unsigned N, unsigned V. Для каждого построить ожидаемый состав из producer records, сверить raw, выровнять, сверить aligned, утвердить manifest и attestation. После обоих PASS выполнить `seal_once pair-intent.txt`, сохранить его SHA в R01 и вызвать `check_pair_inputs`. Только затем открыть фазу восстановления ключа и `sign_one N`, затем V по существующим правилам. «До N» в §3 и комментарии R01 заменить на «до подписи N», требование сравнивать build env с intent заменить сверкой с входным решением, operator HOME оставить в host preflight. `resume-v` требует исходный sealed intent и принятый signed N, читает их без запуска Flet или перезаписи manifests. До seal восстановление не переходит в `resume-v`; незавершённые данные сохранить, новую попытку делать в свежем каталоге.

### P8.6-R2 · Развести строгий XML и утверждённые changing/SNAPSHOT

**Проблема.** F2 разрешает явно замороженный changing/SNAPSHOT. XML валидатор исключает координату по подстроке SNAPSHOT, а связывающего правила для approved байтов, исключённых из XML, нет. Gradle 9.3.1 исключает changing по признаку зависимости, включая явно changing с обычной версией. Текстовый фильтр версии не решает задачу классификации. [XML gate](#f2-промежуточный-независимый-gate-gradle-931) · [Gradle, Scope of dependency verification](../../experiments/p0/gradle/wrapper/dists/gradle-9.3.1-all/9ot9r568e8zfvvd4mn8rbu1j0/gradle-9.3.1/docs/userguide/dependency_verification.html#sub:verification-metadata) · [Блокеры, утверждённый seed](P8_RELEASE_BLOCKERS_REVIEW.md#порядок-для-3-runbook)

**Исправление.** В §F2 определить однозначную проекцию approved provenance. В XML входят точные координаты, имя и единственный SHA файлов из проверяемой non-changing части. В утверждённом provenance выделить changing rows с request, scope/repository, selected GAV/variant и timestamp/build number, если применимо, и точными путями и SHA metadata/payload в store. Для обычной версии, объявленной changing, действует та же ветка. Выбранная фиксированная non-changing версия динамического селектора остаётся в XML. Ключи проверить по provenance, убрать классификацию по подстроке и запретить произвольные исключения. Для наблюдаемых resolutions сопоставить идентичность и SHA с правильной веткой. Для ранних resolutions задокументировать классификацию при утверждении store и ограничение наблюдаемости текущего F2. Если класс/происхождение определить нельзя, BLOCKED до подготовки подтверждённого seed. Сохранить строгий XML без lenient/off, доверительных wildcards и альтернативных digest. Допускающая changing ветка проверяется по инвентарю и receipt, XML ей не приписывается.

### P8.6-R3 · Дать исполняемый интерфейс двух unsigned запусков

**Проблема.** `prepare_packaging_env` присваивает переменные в операторской оболочке, но вызова с полным `env -i` и проверенной раскладкой context/output/receipt нет. Пример launcher после config-only хеширует только `gradlew` и отправляет управление в обычный Flet. В сохранённом wrapper по умолчанию HTTPS и нет согласованного локального URL с SHA. Блок init в примере никто не устанавливает. Flet отдельно может добавить свой env и build args, а serious_python готовит host CPython из своего архива ещё до Gradle. [prepare и Gradle gate](#f2-промежуточный-независимый-gate-gradle-931) · [Flet вызывает Flutter с объединёнными аргументами и env](../../mobile/.venv/lib/python3.12/site-packages/flet_cli/commands/build_base.py#L3904) · [Flutter config-only создаёт wrapper и local.properties до return](../../experiments/p0/home/flutter/3.47.9/packages/flutter_tools/lib/src/android/gradle.dart#L524) · [HTTPS wrapper](../../mobile/build/flutter/android/gradle/wrapper/gradle-wrapper.properties#L5) · [Host CPython в serious_python](../../experiments/p0/pub-cache/hosted/pub.dev/serious_python-6.1.3/bin/package_command.dart#L814)

**Исправление.** В §3 между подготовкой snapshot и приёмкой unsigned описать один вход `build_unsigned(version, unsigned_dir)` и вызвать его для N/V. Ввести фиксированные дочерние `context`, `home`, `tmp`, `gradle-home` и `resolved` под соответствующим work/receipt. Из snapshot создать отдельный context и выполнить `verify` до запуска и `verify-built` после. Flet output задать абсолютным путём вне context. Если нужен offline uv sync, направить venv вне context, явно выбрать Python 3.12 из approved toolchain и исключить автоматическую загрузку Python. Запускать Flet абсолютным executable из утверждённого venv. В единственном вызове `env -i` передать перечисленные в §F2 значения плюс фактические `PUB_CACHE`, `FLET_CACHE_DIR`, `UV_CACHE_DIR`, `SERIOUS_PYTHON_DART_BRIDGE_DIST`, `GRADLE_USER_HOME`, `GRADLE_RO_DEP_CACHE` и адреса observer/receipt. `P8_RO_GRADLE_INPUT` оставить операторским параметром разрешения пути, Gradle получает именно `GRADLE_RO_DEP_CACHE`. Утвердить точные дополнительные переменные, создаваемые Flet/serious_python для Android, включая внутренний PYTHONPATH для pip; запрет относится к унаследованному PYTHONPATH. В argv передать одинаковые version/target/ABI в config-only и полном запуске, затем сверить effective argv/settings и локальные properties. До bootstrap проверить правильный `python-build-standalone/<date>/<platform tarball>`, template, установленные SDK и источник Flet. Для обоих запусков использовать уже принятый офлайн-набор.

После config-only и до первого Gradle вызова проверить settings, `local.properties`, wrapper JAR/properties/скрипт, установить approved XML и observer/init. Переписать ровно ожидаемый URL wrapper на URI проверенного локального ZIP, установить `distributionSha256Sum`, проверить итог SHA/config, пустой `gradle-home`, задать `org.gradle.caching=false` и `org.gradle.configuration-cache=false`, передать `--no-android-gradle-daemon`. После full build сверить неизменяемые generated guards и фактическую идентичность SDK, wrapper и init. В outer runbook закрепить одно ручное offline-окно для N/V с записью состояния до отключения и после, обязательным восстановлением при выходе и правилом восстановления при обрыве из сохранённой записи под тем же lock. TLS/preflight и подпись только вне этого окна. Собрать exit, ровно один raw APK, pre/post diff и результаты collector до допуска.

### P8.6-R4 · Разграничить Gradle builds и исправить классификацию отчёта

**Проблема.** Единственный предложенный init из user home безусловно ищет `:app` и `:serious_python_android` в каждом контексте. В settings есть included build Flutter с собственным root, а Gradle выполняет init при загрузке settings, в том числе в контекстах included builds. Общая проверка там может упасть на поиске app, а строками classpath root projects невозможно подтвердить раннее разрешение settings и работу included build. Критерий одновременно требует доказательство обоих scopes и допускает трансформированные результаты вне store, но алгоритм отклоняет любой внешний non-project artifact без классификации. [Init и p8ResolveRelease](#f2-промежуточный-независимый-gate-gradle-931) · [Flutter includeBuild](../../mobile/build/flutter/android/settings.gradle.kts#L1) · [Собственный build Flutter](../../experiments/p0/home/flutter/3.47.9/packages/flutter_tools/gradle/build.gradle.kts#L7) · [Gradle init до settings](../../experiments/p0/gradle/wrapper/dists/gradle-9.3.1-all/9ot9r568e8zfvvd4mn8rbu1j0/gradle-9.3.1/src/core/org/gradle/initialization/InitScriptHandlingSettingsLoader.java#L30) · [Параметры included build](../../experiments/p0/gradle/wrapper/dists/gradle-9.3.1-all/9ot9r568e8zfvvd4mn8rbu1j0/gradle-9.3.1/src/core/org/gradle/api/internal/BuildDefinition.java#L135)

**Исправление.** В init сделать первую, общую ветку проверки до settings: идентифицировать build по каноническому settings/root, проверять Gradle version, offline, STRICT, пустые write actions и ровно согласованный store/user home, записать фазу и scope. Неизвестный build root остановить. Только для app build регистрировать `p8ResolveRelease`, Python task gates и observer `:app:packageRelease`. Для known included build закрепить его source SHA и входы build script, снять scoped project/buildscript resolutions там, где они наблюдаемы, и отчёт фактически выполненных локальных producers. Хранить стабильные sortable rows `build/scope/kind/component/variant/path-or-producer/sha`, отдельно от run-specific путей и хешей недетерминированных outputs. Для внешних repository artifact потребовать канонический путь внутри `store/modules-2` и совпадение с approved manifest. Для локального output/transform разрешать только известную закрытую ветку `declared producer + approved input IDs/SHA + свежий scratch path + output SHA`. Неизвестный случай BLOCKED, обнаруженный внешний repository payload или drift FAIL. В post-gate запретить новые payload в writable `gradle-home/caches/modules-2`. Уточнить, что pre-settings записи подтверждают конфигурацию среды обоих builds, strict XML/store подтверждают утверждённые входы, а classpath rows доказывают источник только для наблюдаемых артефактов. Эти записи не выдавать за полный список settings/plugin reads.

### P8.6-R5 · Использовать один неизменяемый Gradle store

**Проблема.** Capsule copier копирует `gradle` для каждого запуска. Gradle фактически читает другой `P8_RO_GRADLE_INPUT`, который предписано копировать повторно. Полный `capsule-diff` проверяет не тот каталог, куда указывает реальный Gradle input. Документация Gradle 9.3.1 разрешает общее использование специально подготовленного read-only store, который читается без cache lock. [Копирование и prepare](#фактические-входы-android-packaging) · [Два roots в критерии F2](#f2-контролируемые-входы-на-доверенном-mac--изменённый-критерий-mvp) · [Gradle, shared read-only dependency cache](../../experiments/p0/gradle/wrapper/dists/gradle-9.3.1-all/9ot9r568e8zfvvd4mn8rbu1j0/gradle-9.3.1/docs/userguide/dependency_caching.html#sub:shared-readonly-cache)

**Исправление.** В §3 свернуть оба Gradle roots в один approved `$DEPS/gradle-ro/modules-2`, без `*.lock`, `gc.properties`, distributions, transforms и task outputs. Отделить общую неизменяемую часть от списка writable capsule в обеих функциях inventory и в `seed-roots.json`. Для N/V под lock передавать тот же канонический `GRADLE_RO_DEP_CACHE=$DEPS/gradle-ro`, проверять его фактический inventory до и после каждого запуска и закрепить в F2 receipts. Локальный wrapper ZIP и wheelhouse тоже читать из утверждённого неизменяемого места, если потребителю требуется только чтение, с теми же pre/post SHA. Оставить отдельные writable Pub checkout для generated Gradle/Python файлов, HOME, TMPDIR, Gradle home и generated outputs каждого запуска. Для Pub, Flet и uv не копировать случайные общие cache — брать только нужные утверждённые входы и явно выделять mutable части. Утвердить точные mutable paths до сборки. Не включать разрешение на запись dependency payload или замену SHA в подходе по экономии диска.

В `p8-capsule-diff.py` разделить проверку исходных файлов и новых outputs. Текущий режим разрешает изменившийся обычный файл только при суффиксе `.lock`; фактические `packageApp`, `splitStdlib` и `splitSitePackages` записывают ZIP/JNI под рабочим checkout. Для конкретного канонического checkout `serious_python_android` закрепить до запуска пустые или отсутствующие `android/src/main/assets` и `android/src/main/jniLibs/<abi>` для ABI из pinned manifest, а также рабочий Gradle build output. После запуска новые файлы в этих roots учитывать только по принятым producer records и их SHA. Не сверять их с seed как неизменяемые входы. Изменение исходных файлов вне output roots по-прежнему FAIL. Для Kotlin included build также указать свежий output root или проверенную writable копию с тем же правилом. Нормализованный Pub source digest должен использовать ту же таблицу generated paths. [Пути Python assets и JNI](../../experiments/p0/pub-cache/hosted/pub.dev/serious_python_android-6.1.4/android/build.gradle.kts#L145) · [Gradle Python output tasks](../../experiments/p0/pub-cache/hosted/pub.dev/serious_python_android-6.1.4/android/build.gradle.kts#L273)

### P8.6-R6 · Задать интерфейс observer и независимого collector для внешнего APK

**Проблема.** §1 оставляет implementer выбор между несколькими API и общее «с точными именами/фильтрацией». Не задано, кто устанавливает observer, где он пишет снимки, что именно проверяет при выборе APK и как отделяет AGP inputs от служебных. Нет закреплённой таблицы фильтров/переименований и порядка для фактически поддержанного профиля. Правила нельзя вывести из исторических совпадений, например ранний resource archive дал 15/406 совпадений, а два Java resource кандидата совпадали по SHA. Flutter копирует результат из package output только в `assembleTask.doLast`, поэтому до упаковки выбрать Flutter APK невозможно. [Текущий алгоритм](#r02-точный-состав-внешнего-apk-и-вложенных-контейнеров) · [AGP свойства и данные прошлой попытки](P8_RELEASE_BLOCKERS_FOLLOWUP.md#что-установлено-по-agp-и-сохранённым-выходам) · [Flutter copy producer](../../experiments/p0/home/flutter/3.47.9/packages/flutter_tools/gradle/src/main/kotlin/FlutterPlugin.kt#L383)

**Исправление.** В §1/§3 указать подключение approved observer после config-only из Gradle init, только для app/release. Передать `run_id`, versionCode, ABI, canonical run/receipt roots. Задать один путь выбора: реальные именованные getters `PackageAndroidArtifact` до worker, финальный resource archive по входной AGP metadata и единственный APK по metadata package output после worker. В pre snapshot сохранить копии входов и rows `property, producer task, source root, relative path, type, SHA, upstream configuration SHA` и SHA AGP/Builder/Zipflinger. Сверить общий набор task inputs с этой классификацией, каждому служебному свойству назначить конкретную роль. В post snapshot проверить SHA входов, фактическое исполнение без up-to-date/from-cache/incremental reuse, один output без split filters и тот же SHA у AGP output, Flutter copy и raw APK, переданного verifier. Отсутствие однозначного выбора или обязательной записи — BLOCKED.

Описать один interface независимого collector: на вход только snapshots/сохранённые inputs, выбранный профиль и SHA таблицы правил, без raw APK, на выход ожидаемые `producers.json` и черновой `apk-content-<version>.json`. До реализации вписать в таблицу exact mapping/filters версии 8.13.2 для выбранного resource archive, Java resources, assets, JNI и generated metadata. Зафиксировать, где действует фильтр и где меняется имя, политику для директорий/коллизий и условия optional ART/metadata. Для одного DEX использовать прописанное соответствие `classes.dex`. Для нескольких использовать проверенное fresh renamer state со сверкой полного множества captured DEX/назначений согласно follow-up или завершить BLOCKED при неразрешимом случае. Сначала закрепить SHA ожидаемой карты, затем отдельным verifier читать APK и сравнивать точное именованное множество, типы и SHA. Неизвестные filters/форматы оставляют профиль BLOCKED до уточнения таблицы. Исторический APK служит указателем на producer и не заменяет правило.

### P8.6-R7 · Сопоставить вложенные контейнеры с их предыдущими входами

**Проблема.** Перечень `.soref`, `sysconfigdata` и `.pyc` не задаёт точных правил, момента снятия evidence или проверки против входа, независимого от ZIP. Например, `splitStdlib` удаляет `libpythonbundle.so`, а Flet packaging до Gradle уже компилирует и удаляет `.py`. `splitSitePackages` переносит `opt` отдельной веткой и применяет extract policy до формирования ZIP. Кроме того, ключ на основе конкатенации через `!` неоднозначен при этом символе в имени, а распознавание ZIP с префиксом в `verify_archive` и `verify_composition` различается. [serious_python: app staging](../../experiments/p0/pub-cache/hosted/pub.dev/serious_python-6.1.3/bin/package_command.dart#L319) · [Установка и преобразование wheels](../../experiments/p0/pub-cache/hosted/pub.dev/serious_python-6.1.3/bin/package_command.dart#L484) · [serious_python_android: stdlib](../../experiments/p0/pub-cache/hosted/pub.dev/serious_python_android-6.1.4/android/build.gradle.kts#L291) · [sitepackages/extract](../../experiments/p0/pub-cache/hosted/pub.dev/serious_python_android-6.1.4/android/build.gradle.kts#L364) · [packageApp](../../experiments/p0/pub-cache/hosted/pub.dev/serious_python_android-6.1.4/android/build.gradle.kts#L431)

**Исправление.** В §1 дать таблицу вход/момент/преобразование/выход для четырёх контейнеров. App: из snapshot и утверждённых filter/compile rules получить ожидаемые пути. Прямо перед `packageApp` снять `SERIOUS_PYTHON_APP`; обычные файлы сверить byte-for-byte, для `.py → .pyc` закрепить версию CPython, magic, параметры compileall и применить рекурсивную нормализацию только `co_filename` перед сравнением code objects, без исполнения. В `app.zip` ожидать все обычные файлы принятого staging без переноса произвольных QA/log/guard. Проверить обе CA DER. Python wheels: байты брать из approved wheel set и сверять с зафиксированным installed staging с правилами wheel placement, compile/cleanup и Flutter extension extraction. Прямо перед `splitSitePackages` снять ABI staging и фактический extract list. Зафиксировать точный алгоритм `opt`, tagged и untagged `.so`, содержимого `.soref`, primary ABI и добавления пустых `__init__.py` только в соответствующий ZIP. Stdlib: источники брать из утверждённых tarballs и сверять bundle до потребления, пока producer его не удалил. Для primary ABI описать удаление префиксов, перенос native libs и добавление `_sp_bootstrap.py` из pinned plugin. Для других ABI брать только предусмотренные `stdlib/_sysconfigdata__android*`, ожидаемые по tarballs. Снять SHA произведённых архивов до `mergeReleaseAssets`, сопоставить упаковку и результаты на переходе к AGP. Flutter assets сверять на переходе output Flutter → merge → package inputs, сохраняя producer roots. По метаданным Python закрепить конкретный режим cleanup, при котором нужные `.dist-info/METADATA` доходят до ожидаемого места в APK, вместо выбора режима во время реализации.

В manifest/schema, collector и verifier использовать цепочку имён как кортеж или прямо запретить `!` во всех компонентах при сохранении формата строки. Ввести одно распознавание вложенного ZIP, включая `is_zipfile` для ZIP с префиксом, и тот же реестр declared containers для построения и проверки. Исключить вложенный APK по согласованному правилу до принятия карты. Любое необъяснённое отличие пути, типа, преобразования или SHA останавливает gate.

### P8.6-R8 · Закрыть цепочку run → F2/R02 receipts → подписанная пара

**Проблема.** У F2 receipt и `producers.json` нет проверяемой схемы и единого run ID. `p8-check-unsigned-attestation.py` хеширует эти файлы, но не гарантирует, что они описывают тот же raw APK, тот же run и те `resolved/*` и capsule diffs, которые позже копирует `sign_one`. При замене исходных файлов после approval `completion_body` зафиксирует SHA уже заменённых копий. Ссылок на source manifests/rows и их хеши недостаточно без их повторной проверки перед seal/копированием. [Attestation и подпись](#приёмка-unsigned-и-подпись) · [check_pair_inputs, sign_one и completion_body](#неизменяемый-intent-и-состояния-resume)

**Исправление.** В §3 закрепить одно расположение evidence под `unsigned-<version>/`: `resolved/{pubspec.lock,android-resolved.txt,pub-resolved.tsv,gradle-resolved.tsv}`, `capsule-{pre,post}.json`, observer snapshots/records, raw/aligned APK, `f2-receipt.json`, `producers.json`, `unsigned-attestation.json`. Для файлов, копируемых в signed receipts, использовать те же относительные имена. F2 receipt схемы 1 создаёт outer launcher после успеха/cleanup, с обязательными id/version, SHA raw, входного решения, реально использованных scripts/stores, pre/post и каждого resolved-файла, observer snapshot SHA и проверяемым exit. R02 receipt связывает те же id/version/raw SHA с input roster и SHA всех используемых evidence files, ожидаемой картой и явным решением проверяющего. В attestation добавить id, raw SHA и SHA утверждающего решения. Проверяющий helper валидирует схемы с уникальными ключами, canonical/relative paths под корнем, обязательные поля/результаты, сквозное совпадение run/version/raw SHA и пересчитывает ссылки каждого receipt с approved SHA, включая именно те файлы, которые будут скопированы. Выполнить при первоначальном seal и в `check_pair_inputs` при подписи и resume. После копирования сравнить SHA копий с sealed receipt до выпуска `completed.txt`. Сохранить approved manifests и этот исходный intent отдельно от CAND, чтобы R03/R04, включая final, читали тот же version-specific SHA и решения. Явное решение проверяющего завершает семантический gate, флаг `approved=true` или повторное хеширование новых данных его не заменяет.

### P8.6-R9 · Развести production-разработку, тестирование и выпуск

**Проблема.** §1 предписывает новый тестовый файл и команды pytest, открытый checklist P8.6-01 включает тесты, §3 предписывает stub cases при приёмке, а общий список этапов объединяет разработку с фактическими unsigned сборками. Читатель не может однозначно определить, что имеет право сделать в текущей разработке. [Кейсы I12](#1-точечное-исключение-образца-oauthlib-и-вложенные-zip) · [Подэтапы в конце черновика](#реализация-и-оставшиеся-блокеры-для-независимого-статического-ревью)

**Исправление.** В преамбуле и итоговом блоке дать три явно разрешаемые фазы. Текущая production-реализация после ревью правит release scripts, observer/collector/verifier и runbook. Написание или изменение тестов и fixtures, синтетические и ручные прогоны, сборки и live действия не входят в эту фазу. В самостоятельную последующую фазу тестирования перенести §1 «Будущая проверка», команды, targeted cases I12/R02, ошибочный pin/debug и §3 stub acceptance, сохранив сценарии, критерии, коды и evidence. В checklist разработки поставить ссылку на будущую фазу вместо требования выполнить pytest. Положительные и отрицательные критерии остаются условиями последующей приёмки. В самостоятельной release-фазе после надлежащего допуска пройти F2/R02 на реальных N/V, подписать и выполнить последующие R/M по действующим условиям. Статус production-реализации сам по себе не закрывает ни тестовую приёмку, ни выпуск.
