# AI Interview — мобильный клиент (Flet)

Android-клиент P6 на Flet 1.1.4. Все действия ходят в реальный backend по HTTPS;
mock-режима в продукте нет. Приложение русскоязычное, темы светлая/тёмная/системная.

## Запуск на desktop (dev)

```bash
./scripts/setup                 # CA, .env, сертификаты
./scripts/up                    # backend и TLS proxy
./scripts/preflight --light
uv sync --project mobile
cd mobile && .venv/bin/python main.py
```

По умолчанию desktop использует `https://localhost:18766`, Android —
`https://10.0.2.2:18766`. Адрес можно изменить в «Профиль и настройки» и проверить
соединение кнопкой «Проверить».

## TLS и CA

- `requests` всегда получает `verify=<локальный CA>`; `verify=False` запрещён.
- CA — публичный `.local/tls/ca.crt` (SAN: `10.0.2.2`, LAN IP, `localhost`,
  `127.0.0.1`). Приватный ключ CA в APK не попадает.
- `scripts/build-apk` копирует актуальный CA в `aiinterview/ca.crt` и `assets/ca.crt`.
- Если CA не найден, приложение показывает инструкцию выполнить `./scripts/setup`
  и пересобрать APK.
- `AIINTERVIEW_CA_BUNDLE` позволяет указать CA явно для запуска с хоста.

## Тесты

```bash
scripts/test-mobile                 # unit/API без устройства
scripts/test-mobile --ui            # flet.testing на provisioned Flutter host
scripts/test-mobile --ui --platform android  # UI на проектном AVD
```

UI-тесты используют `flet.testing` и подменяют API/аудио только в тестах
(`tests/fakes.py`); боевой код не содержит mock-режима. Обычный `pytest`
исключает UI-тесты маркером `ui`.

## Сборка и установка APK

```bash
scripts/build-apk                   # preflight --heavy, debug APK, arm64-v8a
scripts/emulator start              # проектный AVD aiinterview-p0
scripts/install-apk                 # только emulator-5556
```

Артефакты: `experiments/p6/artifacts/apk/` (APK, SHA-256, badging, manifest,
`apk-meta.json`), логи — `experiments/p6/artifacts/logs/`. Release-подпись не
выполняется.

## Безопасность

- Access/refresh-токены хранятся только в `flet-secure-storage` (Android Keystore),
  не в SharedPreferences. Пароль не хранится.
- `android:allowBackup=false` и `fullBackupContent=false`; backup приложения
  отключён. `usesCleartextTraffic=false`.
- Черновики текста и локальные пути аудио лежат в приватном каталоге приложения;
  запись атомарная, файлы 0600. Аудио удаляется после подтверждённой загрузки,
  отказа или по возрасту (24 ч). Логи не содержат токенов, паролей, транскриптов
  и аудио.
- Refresh-ротация single-flight; при неудаче токены очищаются и требуется вход.

## Основные сценарии

- Вход/регистрация, согласие на обработку данных (текст → GigaChat, аудио остаётся
  на Mac), настройка сессии, текстовый и голосовой ответ, редактирование
  транскрипта, уточнение в собеседовании, результат тренировки сразу, скрытая
  оценка собеседования до завершения, итог/partial, история, статистика, профиль.
- Idempotency-Key на пользовательское действие; сетевые повторы, 429 и 5xx
  используют тот же ключ; 4xx кроме 429 не ретраятся.
- Polling интервью каждые 2 с с backoff до 15 с; ошибки не теряют ответ.
- При старте восстанавливается сессия (`GET /me` → refresh → `/interviews/active`).

## Ограничения

- Физический телефон и release-подпись не входят в P6 (P8/P9).
- Headless AVD может записывать тишину: файл/поток/разрешения проверяются, но
  качество человеческой речи на эмуляторе не доказывается.
- `adb backup`/`bmgr` на API 35 может быть недоступен; проверка manifest и
  uninstall/install выполняется отдельно.
