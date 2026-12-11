# AI Interview

Университетское Android-приложение для подготовки к техническим собеседованиям. Пользователь выбирает специальность, уровень и темы, отвечает текстом или голосом и получает оценку с объяснением. В тренировке результаты доступны по ходу сессии, в режиме собеседования — после завершения.

## Запуск на Mac

Нужны Docker с Compose и OpenSSL. Все команды ниже выполняются из корня проекта.

### Первый запуск

Подготовьте `.env`, конфигурацию Redis и TLS-сертификат:

```bash
cd /Users/redcollar/PycharmProjects/mobile-ai-interview
./scripts/setup
```

Если на Mac ещё есть контейнеры прежней версии проекта, один раз выполните `docker compose -f docker-compose.local.yml down --remove-orphans`. Команда освобождает занятый старым стеком порт и сохраняет тома. Запустите контейнеры в том же Docker-контексте, где хранится рабочая PostgreSQL. Для явного выбора OrbStack добавьте `--context orbstack` после `docker` во всех командах Compose.

### Запуск и управление

```bash
docker compose -f docker-compose.local.yml up -d --build
```

При запуске контейнера `backend` скрипт `/start` применяет миграции, заполняет пустой каталог и запускает Gunicorn. Когда HTTPS-проверка backend проходит, Compose запускает отдельный сервис `celery`. При стандартном порте готовность API можно проверить с Mac:

```bash
curl --fail --cacert .local/tls/ca.crt https://localhost:18766/health/ready
```

| Действие | Команда |
|---|---|
| Состояние контейнеров | `docker compose -f docker-compose.local.yml ps -a` |
| Журнал всего стека | `docker compose -f docker-compose.local.yml logs -f` |
| Журнал Celery | `docker compose -f docker-compose.local.yml logs -f celery` |
| Остановка с сохранением томов | `docker compose -f docker-compose.local.yml down` |

Для оценки ответов задайте `GIGACHAT_CREDENTIALS` в локальном `.env` перед запуском. Остальные параметры модели перечислены в `.env.example`. При изменении `content/` каталог в работающем проекте обновляется командой `docker compose -f docker-compose.local.yml exec backend python manage.py seed_catalog`.

## Faster Whisper

Для голосовых ответов нужны FFmpeg и `ffprobe`, локальная среда `experiments/p0/stt-venv/` и скачанная модель Faster Whisper. По умолчанию используется `medium`.

```bash
./scripts/stt start
./scripts/stt status
./scripts/stt stop
```

Перед голосовой сессией выполните `./scripts/stt status`. Проверка готовности API охватывает PostgreSQL, Redis и миграции. Текстовый сценарий работает без распознавания. Worker обращается к Faster Whisper через `host.docker.internal`. Журнал доступен через `tail -f .local/run/stt.log`.

## Телефон, TLS и APK

1. Установите APK и подключите телефон и Mac к одной сети.
2. В настройках приложения введите адрес из строки «Адрес для телефона», которую вывел `./scripts/setup`. Нажмите «Проверить», затем «Сохранить». Android-эмулятор при настройках по умолчанию использует `https://10.0.2.2:18766`.
3. При смене IP повторите `./scripts/setup` и `docker compose -f docker-compose.local.yml up -d --build`, затем сохраните новый адрес в приложении. Если обновился только сертификат и IP прежний, после `setup` достаточно выполнить `docker compose -f docker-compose.local.yml restart backend`. При сохранении локального CA установленный APK продолжит ему доверять.

Для сборки APK запустите `./scripts/build-apk`. Нужны Python 3.12, uv, Android SDK, JDK и Flutter. Скрипт использует локальные инструменты из `experiments/p0/`, включает публичный CA и проверяет идентификатор приложения, номер версии и подпись. По умолчанию результат сохраняется в `experiments/p6/artifacts/apk/`. Точный путь и SHA‑256 печатаются в конце. Для обновления используйте прежний ключ подписи и задайте `AIINTERVIEW_BUILD_NUMBER` выше установленного `versionCode`.


## Архитектура

```mermaid
flowchart LR
    Phone["Android · Flet"] -->|HTTPS · 18766| Django["Gunicorn · Django · DRF"]
    Django --> DB["PostgreSQL"]
    Django --> Redis["Redis · ограничение входа"]
    DB --> Maintenance["maintenance"]
    Maintenance --> Redis
    Redis --> Worker["Celery"]
    Worker --> DB
    Worker --> Whisper["Faster Whisper · macOS"]
    Worker --> GigaChat["GigaChat"]
```

Gunicorn принимает HTTPS напрямую на порту 18766. Backend ограничивает весь запрос 21 MiB и голосовой файл 20 MiB. Django обрабатывает запросы и хранит пользователей, каталог, интервью и состояние заданий в PostgreSQL. `maintenance` публикует зафиксированные задания в Redis, восстанавливает просроченные и очищает данные. Celery выполняет долгие операции отдельно от HTTP-запросов.

| Каталог | Назначение |
|---|---|
| `backend/config/` | Настройки Django и Celery, корневой URLconf |
| `backend/apps/accounts/services.py` | Регистрация, сессии, согласия и изменения профиля |
| `backend/apps/catalog/content/` | Схема YAML, загрузка, проверка вопросов и покрытия каталога |
| `backend/apps/interviews/services/` | Чтение и изменение интервью, ответы, загрузка аудио, блокировки и постановка заданий |
| `backend/apps/interviews/worker/` | Захват заданий, транскрипция, ошибки и восстановление |
| `backend/apps/evaluation/llm/pipeline/` | Стадии уточнения и оценки, вызовы модели и фиксация результата |
| `mobile/aiinterview/app.py` | Сборка состояния приложения и подключение событий страницы |
| `mobile/aiinterview/controllers/` | Сессия, навигация, каталог, интервью, ответы, запись, обработка, история и профиль |
| `mobile/aiinterview/api/`, `models/` | Общий HTTP-транспорт, ротация токенов и модели ответов сервера |
| `mobile/aiinterview/api/endpoints/` | HTTP-методы авторизации, профиля, интервью, ответов, каталога и статистики |
| `mobile/aiinterview/ui/` | Экраны Flet и переиспользуемые компоненты |
| `native_stt/` | Локальный HTTP-сервис, подготовка аудио и дочерний процесс Faster Whisper |
| `docker-compose.local.yml`, `backend/Dockerfile` | Локальный стек и общий Python-образ |
| `backend/docker/` | Точки запуска Django и Celery, проверки готовности |
| `content/`, `infra/`, `scripts/` | Исходный каталог, изолированный тестовый Compose, локальные инструменты |

| Django-приложение | Ответственность |
|---|---|
| `accounts` | Регистрация, сессии, токены, профиль и согласия |
| `catalog` | Версии вопросов, специальности, темы и импорт каталога |
| `interviews` | Интервью, ответы, голосовые файлы и фоновые задания |
| `evaluation` | Уточнения и оценка по критериям, интеграция с GigaChat |
| `analytics` | Статистика и рекомендации по завершённым интервью |
| `common` | Ошибки, идемпотентность, ограничение входа и очистка |
| `health` | Доступность приложения, зависимостей и схемы БД |

### API

Пути приложения имеют префикс `/api/v1`. Ресурс интервью зарегистрирован в DRF Router, а маршруты учётной записи, ответа и диагностики объявлены явно. Views проверяют входные параметры, вызывают сервисы и формируют HTTP-ответы. Транзакции и переходы состояний выполняются в сервисах. Форматы запросов и ответов описаны в [OpenAPI](docs/openapi.json).

| Маршруты | Для чего нужны |
|---|---|
| `/auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout` | Регистрация и сессия |
| `/me`, `/me/audio`, `/consents` | Профиль, удаление аудио и согласие |
| `/catalog?level=junior` | Специальности и темы для уровня |
| `/interviews`, `/interviews/active`, `/interviews/{id}` | Создание, текущее интервью, история и результат |
| `/items/{id}/answers`, `/answers/{id}` | Создание черновика или загрузка записи, чтение и правка текста |
| `/answers/{id}/submit`, `/answers/{id}/retry` | Отправка на оценку или повтор обработки |
| `/items/{id}/skip`, `/interviews/{id}/finish`, `/statistics` | Пропуск, завершение и статистика |
| `/health/live`, `/health/ready` | Диагностика вне префикса API |

### Путь ответа

**Текст.** Клиент сохраняет черновик. После подтверждения Django в одной транзакции сохраняет ответ и задание. `maintenance` публикует идентификатор задания в Redis. Celery передаёт текст и критерии в GigaChat и сохраняет уточняющий вопрос или оценку в PostgreSQL. Flet читает результат через API.

**Голос.** Клиент записывает аудио и загружает его по HTTPS. Django проверяет и сохраняет файл. Celery отправляет его в локальный Faster Whisper. Пользователь видит расшифровку, может исправить её и подтвердить отправку. Оценивание дальше идёт по тому же маршруту, что и у текста.
