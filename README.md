# OrderStation

Backend (REST API) для учёта заказов БПЛА: заказчики → заказ → список запчастей (типовой BOM или вручную) → статусы закупки → контроль сроков.

Интерфейс: [http://127.0.0.1:5173](http://127.0.0.1:5173). Swagger: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

**Стек:** Python 3.12+, FastAPI, SQLAlchemy 2 (async), Alembic, Pydantic v2, PostgreSQL или SQLite, pytest, ruff, GitHub Actions.

---

## Возможности

- Реестр заказчиков (поиск по названию, сортировка, пагинация)
- Справочник запчастей: soft delete, импорт из CSV
- Типовые спецификации (BOM): позиции, предпросмотр потребности на N изделий
- Заказы с номером `ORD-YYYY-NNNNN`: черновик → подтверждение → закупка → завершение, отмена
- `apply-template`: автозаполнение позиций заказа из BOM
- Ручные позиции для нетиповых заказов: добавление, правка количества и примечания, удаление (только в `draft`)
- Закупка по позициям: матрица статусов `not_ordered → ordered → in_transit → received`, массовое обновление до  50 позиций
- Авто-статусы заказа: первая позиция в `ordered` переводит заказ в `in_procurement`, все позиции `received`/`cancelled` переводят в `completed`
- Отчёты: просроченные заказы и ближайшие сроки, сводка закупки по заказу
- JWT-авторизация, роли `manager` / `procurement` / `viewer`

Примеры запросов: [docs/api.md](docs/api.md).

---

## Быстрый старт

### SQLite (без Docker)

```powershell
cd backend
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
copy ..\.env.example ..\.env
alembic upgrade head
python scripts/create_admin_user.py
python scripts/seed_demo_data.py
uvicorn app.main:app --reload
```

Откройте `/docs` → **Authorize** → username = `admin@example.com`, password = `admin` (поле username принимает email).

### Как запускать Frontend

Нужен Node.js. API из шага выше уже должен работать. В **другом** окне, из корня репозитория:

```powershell
cd frontend
npm install
npm run dev
```

`npm install` выполняется один раз (и ещё раз, если появились новые пакеты). Откройте [http://127.0.0.1:5173](http://127.0.0.1:5173). Страница сама ходит в API на `http://127.0.0.1:8000`. На экране входа две кнопки: «Менеджер» (`admin@example.com` / `admin`) и «Закупка» (`procurement@example.com` / `procurement`).

Чтобы открывать интерфейс с того же сервера, без второго процесса:

```powershell
cd frontend
npm install
npm run build
```

Перезапустите API, если он уже был запущен, и откройте [http://127.0.0.1:8000](http://127.0.0.1:8000). Короткая страница сценария по-прежнему на [/present](http://127.0.0.1:8000/present).

`frontend/node_modules` и `frontend/dist` в git не входят. На другом компьютере после копирования или `git clone` снова выполните `npm install`. Для открытия через API ещё раз выполните `npm run build`.

### PostgreSQL (Docker)

Из **корня** репозитория поднимите базу:

```powershell
docker compose up -d db
```

В `.env` укажите адрес базы:

```
DATABASE_URL=postgresql+psycopg://orderstation:orderstation@localhost:5432/orderstation
```

Дальше те же шаги, что для SQLite:

```powershell
cd backend
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
alembic upgrade head
python scripts/create_admin_user.py
python scripts/seed_demo_data.py
uvicorn app.main:app --reload
```

Остановить базу: `docker compose down` (данные сохраняются в томе `orderstation_pg`; `docker compose down -v` удалит и их).

> Тесты всегда идут на SQLite в памяти и от `DATABASE_URL` не зависят.

### Демо-пользователи

| Роль | Логин | Пароль | Откуда |
|------|-------|--------|--------|
| `manager` | `admin@example.com` | `admin` | `create_admin_user.py` |
| `procurement` | `procurement@example.com` | `procurement` | `seed_demo_data.py` |

`seed_demo_data.py` идемпотентен: создаёт заказчика «АвиаТех», 20 запчастей и 2 BOM («БПЛА-Разведчик v1», «БПЛА-Грузовой v1»), повторный запуск ничего не дублирует.

---

## Тесты и проверки

```powershell
cd backend
ruff check .
ruff format --check .
pytest -q
```

CI (GitHub Actions) делает то же самое на каждый push и pull request.

Покрытие (нужен `pip install pytest-cov`):

```powershell
pytest --cov=app --cov-report=term-missing
```

### Сквозная e2e-демонстрация

Автономный прогон всего сценария (логин → каталог и BOM → заказ → apply-template → подтверждение → закупка → отчёты):

```powershell
cd backend
python scripts/demo_walkthrough.py
```

Без аргументов скрипт работает через ASGI-транспорт и отдельный сервер не нужен (использует базу из `DATABASE_URL`). Для проверки уже запущенного сервера (после миграций, `create_admin_user.py` и `seed_demo_data.py`):

```powershell
python scripts/demo_walkthrough.py --base-url http://127.0.0.1:8000
```

---

## Роли пользователей в API

Это то, кто логинится в Swagger (поле `role` у `User`):

| Роль | Что может |
|------|-----------|
| `manager` | Всё: заказчики, запчасти, BOM, заказы (создание, правка, подтверждение, отмена, apply-template), а также закупка по позициям |
| `procurement` | Менять статусы и данные закупки по позициям; читать всё остальное |
| `viewer` | Только чтение; любые изменения → `403` |

Запросы без токена получают `401`.

---

## Основные эндпоинты

Префикс `/api/v1`. Полное описание и параметры смотрите в Swagger.

| Модуль | Эндпоинты |
|--------|-----------|
| auth | `POST /auth/login`, `GET /auth/me` |
| customers | `GET/POST /customers`, `GET/PATCH/DELETE /customers/{id}` |
| parts | `GET/POST /parts`, `POST /parts/import`, `GET/PATCH/DELETE /parts/{id}` |
| bom-templates | `GET/POST /bom-templates`, `GET/PATCH/DELETE /bom-templates/{id}`, `POST /{id}/items`, `PATCH/DELETE /{id}/items/{item_id}`, `GET /{id}/preview` |
| orders | `GET/POST /orders`, `GET/PATCH /orders/{id}`, `POST /{id}/confirm`, `POST /{id}/cancel`, `POST /{id}/apply-template` |
| order lines | `GET /orders/{id}/lines`, `POST /orders/{id}/lines`, `PATCH/DELETE /orders/{id}/lines/{line_id}`, `PATCH /orders/{id}/lines/{line_id}/procurement`, `PATCH /orders/{id}/lines/procurement-bulk` |
| reports | `GET /reports/deadlines`, `GET /reports/orders/{id}/procurement-summary` |

Служебный `GET /health` отдаёт `{"status": "ok"}`.

### Жизненный цикл заказа

```
draft ──confirm──▶ confirmed ──первая позиция ordered──▶ in_procurement ──все received/cancelled──▶ completed
  │                    │                                      │
  └────────────────────┴────────────cancel────────────────────┘──▶ cancelled
```

- Редактировать заказ и применять шаблон можно только в `draft`.
- Подтвердить можно заказ хотя бы с одной позицией.
- Закупка ведётся только для заказов в `confirmed` и `in_procurement`.

---

## Ограничения MVP

- Удаление заказчика, у которого есть заказы, не обработано отдельно.
- UI, интеграция с 1С, мобильные клиенты, полноценный audit trail вне scope (см. [docs/TZ.md](docs/TZ.md), раздел 10).

---

## Кто что делает (практика)

Это **не** роли в программе, а **разделение задач** между практикантами. Задачи по неделям лежат в GitHub Issues (см. [docs/GITHUB_ISSUES.md](docs/GITHUB_ISSUES.md)).

| | **Кирилл** | **Андрей** |
|---|------------|------------|
| **Домен** | Заказчики, заказы, сроки, отчёты | Запчасти, шаблоны BOM, закупка позиций |
| **API** (`backend/app/api/`) | `customers.py`, `orders.py`, `reports.py` | `parts.py`, `bom_templates.py`, `procurement.py` |
| **Сервисы** (`backend/app/services/`) | `order_service`, `reporting_service` | `catalog_service`, `bom_service`, `procurement_service` |
| **Тесты** | `test_customers`, `test_orders`, `test_order_apply_template`, `test_reports` | `test_parts`, `test_bom`, `test_procurement` |
| **Скрипты** | | `seed_demo_data.py`, `demo_walkthrough.py` |

**Совместно:** онбординг, согласование полей `OrderLine`, переход заказа в `in_procurement`, финальная приёмка MVP.

**Чужие файлы не правим** без issue и договорённости. `auth.py` и общий каркас менять только с наставником.

**Git:** ветки `feature/KIR-...` / `feature/AND-...`, один issue — один PR, ревью у второго практиканта и наставника. Перед PR: `ruff check .`, `ruff format .`, `pytest`.

---

## Документация

| Файл | Для кого | Содержание |
|------|----------|------------|
| [docs/TZ.md](docs/TZ.md) | все | ТЗ MVP, критерии приёмки, план по неделям |
| [docs/api.md](docs/api.md) | все | Примеры curl по сквозному сценарию |
| [docs/onboarding.md](docs/onboarding.md) | Кирилл, Андрей | Первый день, git-процесс, карта файлов |
| [docs/GITHUB_ISSUES.md](docs/GITHUB_ISSUES.md) | все | Полный бэклог issues |
| [docs/issues-starter-10.md](docs/issues-starter-10.md) | наставник | Десять стартовых issues |
| [docs/issues-week-3.md](docs/issues-week-3.md) | наставник | Issues третьей недели |
| [docs/MENTOR.md](docs/MENTOR.md) | наставник | Как проверять PR без погружения в Python |
| [docs/kickoff-message.md](docs/kickoff-message.md) | наставник | Текст сообщения для старта практики |

### Issues через GitHub CLI

```powershell
winget install GitHub.cli   # если gh ещё нет
gh auth login
cd OrderStation
.\scripts\create-github-issues.ps1 -DryRun       # что будет создано
.\scripts\create-github-issues.ps1 -SetupOnly    # только labels и milestones
.\scripts\create-github-issues.ps1 -Week w3      # только неделя 3
.\scripts\create-github-issues.ps1 -Week all     # весь манифест
```

Issues с тем же **title** пропускаются, для дубликатов добавьте `-Force`. Манифест: `scripts/github-issues.manifest.json`, тексты: `scripts/issue-bodies/`.

---

## Структура каталогов

```
OrderStation/
├── backend/
│   ├── app/
│   │   ├── api/        # HTTP-роуты
│   │   ├── services/   # бизнес-логика
│   │   ├── models/     # таблицы БД
│   │   ├── schemas/    # Pydantic-схемы
│   │   └── utils/      # нумератор заказов, безопасность
│   ├── alembic/        # миграции
│   ├── scripts/        # create_admin_user, seed_demo_data, demo_walkthrough
│   └── tests/
├── docs/               # ТЗ, issues, онбординг
├── scripts/            # создание issues на GitHub
├── docker-compose.yml  # только PostgreSQL
└── .github/workflows/ci.yml
```
