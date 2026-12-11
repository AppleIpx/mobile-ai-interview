# P8. Этап 4 после повторной диагностики

Дата 2026-12-07. Статус `P8_STAGE_4_NOT_COMPLETED`.

| Пакет | Текущий статус | Основание |
|---|---|---|
| P8.5-00 | PASS | Android 35 arm64-v8a, именованные QA AVD подготовлены. |
| P8.3-02 / A05 | PASS на актуальном дереве | 153 passed, 11 deselected, 0 skipped. Исходный PASS 145/11 сохранён. |
| P8.3-03 / A06 | PASS | Исторический полный прогон 9/9 с девятью Flutter exit 0. Повтор входа после патча 2/2, 0 skips, два Flutter exit 0. |
| P8.5-02 / A07 | Техническая приёмка PASS в обоих guarded профилях. Решение владельца открыто | Для обеих веток подтверждены SHA, controlled HTTPS, pytest, teardown и Flutter exit 0. Для `unavailable` подтверждены терминальные jobs и возврат worker в `normal`. |
| Бюджет этапа 4 | `live_budget=FAIL` | 17:12–17:16 UTC, один синтетический main submit, +1 OAuth 200, +1 GigaChat generation 200. По доступным данным +0 реальных STT. |

## История диагностики и возобновления 2026-12-07

### Установленные причины

1. **Фикстура входа.** `login_main` использует дефолтный `FakeApi.me` с
   `consent_version=None`. После успешного логина приложение открывает
   `consent`, а `test_login_success_reaches_home` ищет
   `home_start_training`. Воспроизведено на реальной Python-сессии Flet 1.1.4
   с проигрыванием полученных от клиента событий. Патч
   [a06-login-fixture.patch](a06-login-fixture.patch) задаёт принятое согласие
   только в этой фикстуре. На копии тот же сценарий достигает `home`.
2. **Заголовок частичного итога.** Исторический прогон сначала нашёл
   `summary_counts`, затем Flutter вернул ошибку рендера при завершении.
   Строка из трёх меток в `summary._header` шириной 288 логических px
   переполняется на 17 px справа. Строка опознана по цепочке
   `Row 371 → Column 374` и трём соседним Container/Text в логе
   `.local/p8/host-three-settle.out:196–216,775–808`.
   [a06-summary-wrap.patch](a06-summary-wrap.patch) разрешает перенос меток
   через штатный `ft.Row(wrap=True)`, как в `progress_header`. На копии
   проверено дерево Flet. Фактический layout на Android ещё нужно проверить.
3. **Два штатных драйвера.** `provision_test_host` в Flet 1.1.4 создаёт
   `runFletDeviceTest` для приложения со встроенным Python. Он ждёт
   `FLET_TEST_SERVER_URL` и ведёт команды через отдельный socket. При
   `FLET_TEST_DEVICE_MODE=0` Python-фреймворк передаёт `FLET_TEST_APP_URL`.
   Ему соответствует `runFletHostTest`, где приложение с фейками выполняется
   в процессе pytest. Исправлена команда плана для уже подготовленного QA
   клиента. [Официальное руководство Flet](https://flet.dev/docs/getting-started/integration-testing/)
   · [исходники Flet v1.1.4](https://github.com/flet-dev/flet/tree/v1.1.4/packages/flet_integration_test/lib/src).

### Что осталось локализовать

- **Доставка ввода.** Исторический кадр `.local/p8/login-after-text.png`
  показывает заполненный email и пустой пароль. Python API передаёт finder
  и текст. В host mode вызов доходит до `FlutterWidgetTester.enterText` через
  Flet service, в device mode до того же метода через `RemoteWidgetTester`.
  Flutter 3.47.9 вызывает `showKeyboard` и синтетический
  `TestTextInput.enterText`. `IntegrationTestWidgetsFlutterBinding`
  по умолчанию оставляет платформенную IME, а Flutter документирует риск
  рассинхронизации при синтетическом вводе. Это проверяемая гипотеза.
  Исторический кадр не различает потерю фокуса, сброс значения при перерисовке,
  эффект IME и потерю события на Dart-стороне Flet. Прогон Python подтверждает
  участок от полученных `UPDATE_CONTROL_PROPS` и `CONTROL_EVENT` до
  `FakeApi.login` и навигации. [Flutter TestTextInput](https://api.flutter.dev/flutter/flutter_test/TestTextInput/updateEditingValue.html)
  · [Flutter binding закреплённой версии](https://github.com/flutter/flutter/blob/c197ca5199e9ee5661e865596c9c07294dfab51c/packages/integration_test/lib/integration_test.dart).
- **Уточнение.** В полном прогоне поиск диалога вернул ноль после клика
  (`.local/p8/p8-3-03-full.out:637–659`). В другом прогоне Flutter потерял
  VM Service на `findExtensionIsolate` перед подключением клиента
  (`.local/p8/host-two-testui-fix.out:247–270`). Это два наблюдения с разными
  точками отказа. Проигрывание декодированных кликов подтверждает, что Python
  показывает диалог и вызывает `skip_item` ровно один раз после подтверждения.
  Для отказа после клика необходимо сверить hit test и доставку события.
  Для отказа запуска — сопоставить лог Flutter с событиями запуска и
  завершения процесса тестового клиента на QA AVD.

### Адресные проверки после восстановления доступа

1. После успешного `scripts/preflight --heavy` использовать только host QA AVD.
   Добавить [text_input_probe_test.dart](text_input_probe_test.dart) в
   `integration_test` приватного Flutter-клиента. Запустить `flutter test
   integration_test/text_input_probe_test.dart -d "$serial"` отдельно со
   штатным binding и затем с `--dart-define=P8_SIMULATED_INPUT=true`.
   Сверить четыре булевы отметки `P8_TEXT_INPUT_PROBE` и итог Flutter.
   Probe не запускает Python или backend и сохраняет обычный вызов
   `WidgetTester.enterText`.
2. Если сбой повторится без Flet и исчезнет с эмулированной клавиатурой,
   проверить узкое изменение binding в Android QA harness с тем же
   `runFletHostTest`. Если граница не подтвердится, снять в Flet-клиенте
   наблюдения для целевого `EditableText` (фокус и совпадение значения
   с синтетическим вводом), факт `onChanged` и получение `change` в Python
   по одному конкретному вводу. Добавлять ожидание только для установленного
   перехода состояния. Для теста уточнения записать полные стадии запуска и
   завершения приложения и факт доставки одного клика.
3. После применения патчей подтвердить воспроизводимость `login_success`,
   `partial_summary` и `clarification` на QA AVD. Запустить полный A06 из
   плана с девятью кейсами и проверить завершение Flutter для каждого, включая
   teardown. Затем провести A07 последовательно в режимах controlled normal
   и unavailable с отдельными итогами и подтверждением HTTPS. После failure
   вернуть controlled worker к normal по процедуре плана.

A06 рендерит Android UI с фейками, включая скрытие оценки в режиме интервью,
явный частичный итог и подтверждение пропуска уточнения. A07 проверяет
упакованное Android-приложение с controlled HTTPS, регистрацию и согласие,
оценку, историю, статистику, retry, профиль и голосовую ветку. Текущий A07
не воспроизводит все сценарии A06 на Android, поэтому эквивалентность переноса
A06 на macOS не установлена. Платформа и gates оставлены по плану.

### Результаты и ограничения

[stage-4-evidence.txt](stage-4-evidence.txt) содержит результаты проверок.
Последовательно проверены оба варианта фикстуры входа, сценарий уточнения,
сбор девяти кейсов A06 на копии и конфигурация заголовка. Анализ Dart-зонда
прошёл. Проверки Python не захватывают Flutter hit testing, транспорт или IME.

Обязательный heavy preflight вернул 2. Сокет OrbStack отклоняет соединение
из сессии, ADB не может открыть listener, минимальный bind на loopback
возвращает EPERM. Запрос запуска read-only Docker probe за пределами песочницы
отклонён политикой `sandbox_approval=false`. Для продолжения нужна сессия
с доступом к loopback, ADB, OrbStack и записью в нужные каталоги проекта.

Исходные `mobile`, `docs`, `experiments` и `.local/p8` доступны только
на чтение. Патчи приложения и теста проверены на изолированной копии.
Этот отчёт дополняет `docs/plans/P8_EXECUTION_REPORT.md`.
[Патч основного отчёта](p8-execution-report.patch) проверен через
`patch --dry-run` на копии. Исторические
`stage-4-status.txt` и `p8-3-03-blocked-final.txt` сохранены.
Дополнительный бюджет GigaChat/STT равен нулю. A07 и этап 5 не запускались.

#### Повторная проверка доступа

В 16:27:39 UTC обязательный heavy preflight вновь завершился `BLOCKED`.
OrbStack отвечает `permission denied`, loopback bind возвращает EPERM.
Исходники, основной отчёт и тестовый Flutter-клиент всё ещё доступны только
на чтение. Все три подготовленных патча прошли `patch --dry-run` на
актуальных файлах. Android-запуски остаются заблокированы.

### Продолжение после восстановления доступа

Heavy preflight прошёл. Патчи фикстуры входа и переноса заголовка применены
к актуальным файлам. Оба Dart-зонда прошли. Системная IME воспроизводимо
перекрывала область `login_submit`: пароль уже был доставлен, а hit test
кнопки вернул промах. Штатный `TestTextInput` зарегистрирован только на
время A06 в [host-драйвере](a06_android_app_test.dart). Для уточнения Flutter
зафиксировал y=747 при высоте 640. Один жест прокрутки в тесте сделал
кнопку доступной и сохранил оба исходных assertion.

После исправлений 3/3 в целевом наборе и 9/9 в полном Android A06 (до новых правок жизненного цикла адреса).
Все процессы Flutter завершились с кодом 0. Потеря VM Service из
исторического лога не повторилась. Актуальный evidence расположен в
`experiments/p8/artifacts/stage4-resume.Wzip2R/`. Host QA AVD остановлен.

### Итог A07

В первоначальном прогоне A07 обнаружено, что «Проверить» перерисовывает
поле backend с прежним адресом. Последующий submit ушёл в основной
backend и вызвал один OAuth и одну генерацию GigaChat. Синтетические
записи сохранены. Отдельно воспроизведён `TypeError` при построении
непустой статистики. Ошибки исправлены, четыре адресных регрессии прошли.

С отдельным устройством Android 35 arm64-v8a, QA viewport 412×915,
[device-драйвером](a07_android_app_test.dart) и [ограничением origin](a07-controlled-origin.patch)
обе ветки A07 дали по одному pytest PASS и exit 0 команды. Controlled HTTPS trace подтверждает
текстовую ошибку и retry, голосовой upload и submit, историю, статистику,
профиль и logout. После прогонов worker normal, размер AVD восстановлен.
Evidence: `experiments/p8/artifacts/stage4-resume.Wzip2R/`.

Логи обеих успешных веток содержат итог pytest. Штатный Flutter exit 0,
teardown ACK и привязка запуска к SHA APK в них отсутствуют.


## Исправления по независимому ревью

- **2–3.** [Патч QA-транспорта](a07-controlled-origin.patch) отключает прокси
  из окружения и сохраняет ограничение HTTPS origin, запрет редиректов и strict
  TLS. [Точка входа](a07_runner.py) проверяет origin, именованный AVD, точный
  device driver, код QA-приложения, stage-копии CA, controlled proxy и
  фактические настройки fake LLM/STT. Gradle проверяет `app.zip` и debug APK
  до установки. В следующем логе требуются отдельные доказательства pytest и
  Flutter. Исторический debug APK хранится отдельно от будущей проверенной сборки.
- **4.** [Обезличенный аудит](a07-evidence-recovered.txt) содержит архивные
  main proxy/worker агрегаты, границы их выгрузки и read-only статистику
  синтетического аккаунта. Для guarded окна восстановлены период аудита
  main worker, HTTPS действия и связь text submit с retry. Сквозная main
  корреляция по UUID, сравнение БД/media baseline и trace main proxy в guarded
  окне остаются открыты. Источники с такими данными искать только read-only.
- **5–6.** [Патч к файлам вне backend](p8-stage4-readonly-files.patch) добавляет
  привязку статуса к актуальной проверке адреса, сброс на редактировании и logout,
  отбрасывание запоздалого результата и регрессии Check/Save, смены origin и
  перезапуска. В патче также актуализированы execution report, stage marker и
  приватная точка входа A07. На момент ревью изменения были проверены на копии
  из-за ограничений записи. При возобновлении патч применён к восьми исходным
  файлам после dry-run без fuzz.
- **7.** Исторические результаты и текущий статус записаны отдельно в
  [чек-листе](../P8_EXECUTION_CHECKLIST.md) и здесь. Для закрытых путей
  актуальные формулировки подготовлены в том же патче.

[Итоги A05, офлайн-проверок A07 и preflight](p8-stage4-review-verification.txt).
Heavy preflight 2026-12-07 17:39:48 UTC вернул 2, чтение Docker API OrbStack
запрещено, loopback bind вернул EPERM. Новые AVD и controlled прогоны не
запускались. Синтетические записи и резервации сохранены.

### Повтор после применения патча

Dry-run без fuzz прошёл на восьми файлах, патч применён к актуальному
дереву. A05 дал 153 PASS, 11 deselected и 0 skips. Обязательный heavy
preflight прошёл вне песочницы. Оба адресных A06 прошли без пропусков,
с двумя Flutter exit 0. Отсутствие host AVD подтверждено через ADB, PID и
порты после ошибки штатного скрипта остановки.

QA-патч origin приведён к точному контексту исходного `api.py`.
20 офлайн-проверок guard прошли. Первая Android-попытка A07 прошла
проверку SHA перед установкой и остановилась на потере Flutter VM Service.
Повтор подтвердил controlled Check/Save, регистрацию, teardown ACK и Flutter
exit 0. Pytest обнаружил, что хелпер после регистрации принимал промежуточный
Home до появления согласия. Оба теста теперь ожидают экран согласия для
нового аккаунта. [Детали прогонов](p8-stage4-review-verification.txt).

Read-only сверка восстановила main proxy за оба исторических окна. Submit
связан по UUID с синтетическим ответом в БД. Worker подтвердил один OAuth
и одну генерацию в окне инцидента. Сквозная привязка HTTP worker по UUID
и сравнимый снимок всех записей и media перед инцидентом отсутствуют.
[Обезличенный аудит](a07-evidence-recovered.txt).

### Техническая приёмка P8.5-02

A05 после правки A07-хелперов: 153 passed, 11 deselected, 0 skipped.
Полный A06 дал 9/9 и девять Flutter exit 0. Адресный A06 после патча дал
2/2 и два Flutter exit 0. На диске совпадают SHA host-драйвера и host APK,
а патчи фикстуры входа и переноса заголовка присутствуют в текущем дереве.

Guarded `normal` от 19:06:54–19:09:32 UTC принят. Сохранённый APK содержит
проверенный `app.zip` с актуальными 32 модулями mobile, двумя CA и текущим
байткодом обоих A07-сценариев. SHA APK и `app.zip` совпали с Gradle receipt.
Журнал содержит pytest exit 0, teardown ACK и Flutter exit 0, аудит
подтверждает controlled HTTPS, 0 API routes main proxy и 0 исходящих HTTP
у обоих worker. A05, A06 и `normal` повторять при подтверждённом drift.

Guarded `unavailable` дважды завершился на ожидании разрешения микрофона.
Вторая попытка за 19:24:16–19:30:03 UTC подтвердила SHA установленного APK,
controlled text submit и retry, teardown ACK и Flutter exit 0. Android
показал системный диалог, запись и voice upload отсутствуют, pytest exit 1.
В 19:30:18 UTC проверен возврат worker в `normal`, viewport восстановлен,
назначенный QA AVD остановлен. [Журнал проверок](p8-stage4-review-verification.txt).

Повтор guarded `unavailable` после heavy preflight прошёл в 19:34:18–19:40:15 UTC.
Существующий QA-скрипт подтвердил появившийся системный диалог микрофона.
Pytest дал 1 passed, 0 skipped и exit 0. В логе есть `P8_A07_TEARDOWN_ACK`,
`All tests passed!` и Flutter exit 0. SHA сохранённого APK, установленного
`base.apk` и Gradle receipt совпали. HTTPS trace подтверждает text submit,
retry, voice upload и submit, профиль и logout. Две текстовые evaluation
jobs и голосовая evaluation завершились `failed / LLM_RETRY_EXHAUSTED`.
Голосовая transcription завершилась `completed`. OAuth attempts равны нулю
у всех четырёх jobs. Main proxy зафиксировал 0 API routes, оба worker —
0 исходящих HTTP. Worker в `normal` проверен в 19:40:39 UTC. Viewport совпал
со снимком до запуска, назначенный QA AVD остановлен и отсутствует в ADB.
[Журнал проверок](p8-stage4-review-verification.txt).

Проверенные APK хранятся в приватном QA staging. Flet включил в отладочные
архивы часть прежних локальных QA-логов, находившихся внутри staging. Их
по-прежнему хранить локально. Для будущего повтора хранить новые каталоги
evidence рядом со staging и отдельно от исходников, которые упаковывает Flet.

Чек-лист и доказательства обновлены. Итоговый раздел основного отчёта и
`stage-4-status.txt` уже отражают принятые результаты. Для устаревшей сводки
отчёта подготовлен [патч](p8-stage4-accepted-results.patch), проверенный
применением к копии без fuzz. Сам отчёт доступен в этой сессии только на чтение.

## Процедура повторных Android-проверок при подтверждённом drift

1. Если патч по итогам ревью ещё не применён, в сессии с доступом к файлам
   проекта, OrbStack и ADB применить его из
   корня проекта через `patch --dry-run -p1 < backend/p8_planning/stage4_diagnostics/p8-stage4-readonly-files.patch`,
   затем ту же команду без `--dry-run`. Перед тяжёлыми задачами запускать
   `./scripts/preflight --heavy`. Поднимать по одному только назначенному QA
   AVD, фиксировать serial и сохранять историю.
2. На host QA AVD выполнить A06 из P8.3-03 с `FLET_TEST_VERBOSE=1`, pytest
   `-s` и `-k 'test_login_screen_and_validation or test_login_success_reaches_home'`.
   Нужны два PASS, ноль skips и два штатных Flutter exit 0. Ранее записанный
   PASS полного A06 используется для итога и уточнения, пока их исходники и
   harness совпадают с проверенными.
3. После остановки host AVD подготовить отдельный staging под `.local/p8`.
   Скопировать актуальные mobile `main.py`, `pyproject.toml`, `uv.lock`,
   `aiinterview`, `assets` и `tests` без `.venv`, `build` и cache-каталогов.
   В staging применить `a07-controlled-origin.patch` через `patch -p1`.
   После heavy preflight выполнить Flet 1.1.4 `provision_test_host` для Android
   с этим staging и serial device AVD. Проверить наличие
   `build/python-app` и `build/site-packages`, затем скопировать
   `a07_android_app_test.dart` в `build/flutter/integration_test/app_test.dart`.
   Использовать закреплённые Flutter 3.47.9 и SDK из P8.3-03 с сохранением
   доступа Docker к OrbStack. Если Flutter запускается с домашним каталогом
   P0, запускать и останавливать QA AVD с тем же каталогом. Иначе ADB
   обращается к консоли с другим токеном и проверка имени AVD блокирует
   запуск. Хранить предыдущий staging отдельно.

   ```bash
   mobile/.venv/bin/python - "$qa_app" "$serial" <<'PY'
   import sys

   from flet_cli.commands.test_host import provision_test_host

   print(provision_test_host(sys.argv[1], platform_name="android", device_id=sys.argv[2]))
   PY
   ```
4. На device AVD восстановить задокументированный viewport 412×915 для A07.
   Из корня проекта, где `$qa_app` указывает на свежий staging и `$serial`
   на `aiinterview-p8-live-863941f6`, выполнить по одному запуску последовательно.
   Использовать новый приватный `$qa_evidence` вне `$qa_app`, отдельный каталог
   на профиль и shell с `set -e`.
   Если доказательства `normal` применимы, выполнить только `unavailable`.
   В `unavailable` следить за системным диалогом разрешения микрофона и
   подтвердить его только после появления запроса приложения на указанном
   QA AVD. Голосовой сценарий ожидает это подтверждение в пределах таймаута.

   ```bash
   export P8_UI_ORIGIN=https://10.0.2.2:28766
   A07=backend/p8_planning/stage4_diagnostics/a07_runner.py
   mobile/.venv/bin/python "$A07" --qa-app "$qa_app" --serial "$serial" \
     --profile normal --evidence "$qa_evidence/review-normal"
   mobile/.venv/bin/python "$A07" --qa-app "$qa_app" --serial "$serial" \
     --profile unavailable --evidence "$qa_evidence/review-unavailable"
   ```

5. Проверить `device.log`, `bundle-verified.txt`, `controlled-https.txt`,
   `window-audit.txt`, а для `unavailable` также `terminal-jobs.json` и
   `worker-restored.txt`. В `device.log` должны быть `P8_A07_TEARDOWN_ACK`,
   `All tests passed!` и `Flutter test process has exited (code 0)`.
   При прерывании проверить, что controlled worker вернулся к `normal`,
   до любых следующих проверок. Восстановить viewport и остановить только
   назначенный QA AVD. Переносить в отчёт только обезличенные данные.
6. При доступе к OrbStack попробовать read-only завершение сверки инцидента.
   Искать main proxy и worker за 17:12–17:16 UTC и сводку до 17:17:40 UTC,
   затем отдельное guarded окно с 17:21:00 до 17:29:52 UTC. Сверить записи
   синтетического аккаунта через `SET TRANSACTION READ ONLY` и доступный
   baseline. Вывести только типы, счётчики, терминальные статусы и одинаковые
   псевдонимы для связанных UUID. Если исходников уже нет, записать именно это.

## Решение владельца

Обе guarded ветки A07 и адресный A06 приняты. Доступная read-only сверка
зафиксирована. Для закрытия этапа 4 требуется явное решение владельца:

> Принимаю последствия инцидента A07 от 2026-12-07 за 17:12–17:16 UTC. Один
> синтетический main submit привёл к одному дополнительному OAuth 200 и одной
> генерации GigaChat 200, без дополнительной реальной STT по доступным данным.
> Принимаю зафиксированные ограничения корреляции и меры защиты. Исторический
> `live_budget=FAIL` сохраняю. На основании приложенных результатов Android,
> SHA и аудита разрешаю завершить этап 4 и перейти к этапу 5.

До этого решения сохраняются `P8_STAGE_4_NOT_COMPLETED` и открытый P8.5-02.
Для подписанного кандидата отдельно действуют P8.7-00, P8.6-01, P8.7-01,
P8.5-01 и M01–M11. В этой работе этап 5 не начинался.
