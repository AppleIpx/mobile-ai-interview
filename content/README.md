# Production-каталог вопросов P3

Версионированный каталог для backend: 4 специализации, 44 связи
специализация/тема, 132 комбинации специализация/тема/уровень и 396 вопросов
(по 3 на комбинацию, 132/132/132 junior/middle/senior).

```
content/
  catalog.yaml                 # специализации, технологии, темы и связи
  questions/<specialization>/<topic>.yaml
```

Источник — подготовленный и проверенный набор `development/experiments/p3-content/`.
Содержательные поля, источники, `verification` и `reviewer_evidence`
перенесены без изменения текстов. Все 396 вопросов имеют
`verification.status: verified`; `unverified` не активируются импортом.

Импорт и проверка:

```bash
docker compose -f docker-compose.local.yml exec backend python manage.py seed_catalog              # идемпотентный импорт в PostgreSQL
docker compose -f docker-compose.local.yml exec backend python manage.py seed_catalog --check      # только проверка, без записи
docker compose run --rm backend python manage.py validate_catalog
```

`version` вопроса — номер ревизии. Изменение содержания без повышения версии
или понижение версии отклоняется; неизменный повторный импорт не создаёт
новых ревизий. Идентичность вопроса стабильна: UUID детерминированно
выводится из `question_id`, поэтому повторный seed не плодит дубли.

Каталог монтируется в backend-контейнер read-only в `/content`
(`CATALOG_CONTENT_ROOT`). На хосте путь по умолчанию — `<repo>/content`.
