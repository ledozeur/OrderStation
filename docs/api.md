# OrderStation API: примеры curl

Все примеры идут по одному сквозному сценарию: **логин → заказ → шаблон BOM → подтверждение → закупка → отчёты**.
Интерактивная документация (Swagger): http://127.0.0.1:8000/docs

- Базовый URL: `http://127.0.0.1:8000/api/v1`
- Формат данных: JSON (кроме логина: там form-data)
- Авторизация: заголовок `Authorization: Bearer <token>`

> **Windows / PowerShell.** В PowerShell `curl` это алиас на `Invoke-WebRequest`. Используйте `curl.exe`
> и экранируйте кавычки в JSON, либо запускайте примеры в Git Bash / WSL.

## Подготовка

```bash
cd backend
alembic upgrade head
python scripts/create_admin_user.py     # admin@example.com / admin (manager)
python scripts/seed_demo_data.py        # заказчик «АвиаТех», 20 деталей, 2 BOM, procurement@example.com / procurement
uvicorn app.main:app --reload
```

Переменные, которые используются ниже:

```bash
BASE=http://127.0.0.1:8000/api/v1
```

Весь сценарий одной командой: `python scripts/demo_walkthrough.py`
(или `--base-url http://127.0.0.1:8000` для уже запущенного сервера).

---

## 1. Логин

`POST /auth/login`: **form-data**, не JSON. Поле `username` содержит email.

```bash
curl -s -X POST "$BASE/auth/login" \
  -d "username=admin@example.com&password=admin"
```

Ответ:

```json
{ "access_token": "eyJhbGciOi...", "token_type": "bearer" }
```

Сохраните токен (с `jq`):

```bash
TOKEN=$(curl -s -X POST "$BASE/auth/login" \
  -d "username=admin@example.com&password=admin" | jq -r .access_token)
```

Проверка: `curl -s "$BASE/auth/me" -H "Authorization: Bearer $TOKEN"`

Роли: `manager` (заказчики, заказы, справочники), `procurement` (закупка по позициям), `viewer` (только чтение).

---

## 2. Заказ: создание, подтверждение, отмена

Сначала найдите ID заказчика из seed (или создайте нового: `POST /customers` с `{"name": "..."}`):

```bash
curl -s "$BASE/customers?q=АвиаТех" -H "Authorization: Bearer $TOKEN"
```

Создайте заказ (только `manager`). Номер и статус `draft` назначает сервер.

```bash
curl -s -X POST "$BASE/orders" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "customer_id": "<CUSTOMER_ID>",
    "deadline_date": "2026-12-31",
    "description": "Партия из 10 разведчиков"
  }'
```

Ответ (сокращённо):

```json
{
  "id": "<ORDER_ID>",
  "number": "ORD-2026-00001",
  "status": "draft",
  "order_type": "custom",
  "template_id": null,
  "deadline_date": "2026-12-31"
}
```

Ошибки: `404`: заказчик не найден, `422`: неверный UUID или дата.

Список заказов: `GET /orders?status=draft&customer_id=<ID>&overdue=true&limit=50&offset=0`

Подтверждение заказа (только `manager`; делается **после** добавления позиций, см. раздел 3):

```bash
curl -s -X POST "$BASE/orders/<ORDER_ID>/confirm" \
  -H "Authorization: Bearer $TOKEN"
```

- `draft → confirmed`, проставляется `confirmed_at`.
- В заказе должна быть хотя бы одна позиция, иначе `422`.
- Заказ не в `draft` (в том числе повторный confirm): `409`. Нет заказа: `404`.

Отмена заказа (только `manager`):

```bash
curl -s -X POST "$BASE/orders/<ORDER_ID>/cancel" \
  -H "Authorization: Bearer $TOKEN"
```

- Разрешена из `draft`, `confirmed`, `in_procurement`.
- Из `completed` и `cancelled`: `409`. Нет заказа: `404`.
- Позиции заказа при отмене не меняются.

---

## 3. Применение шаблона BOM (apply-template)

Найдите шаблон из seed:

```bash
curl -s "$BASE/bom-templates?q=BOM-SCOUT" -H "Authorization: Bearer $TOKEN"
```

Примените его к заказу (только `manager`, только заказ в статусе `draft`):

```bash
curl -s -X POST "$BASE/orders/<ORDER_ID>/apply-template" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"template_id": "<TEMPLATE_ID>"}'
```

Ответ: заказ с `order_type: "standard"`, `template_id` и массивом `lines` (`source: "template"`,
`procurement_status: "not_ordered"`).

Правила:
- Повторный apply **заменяет** строки `source=template`; строки `manual` не трогаются.
- `409`, если шаблон неактивен, заказ не в `draft` или по строкам шаблона уже начата закупка.
- `404`: нет заказа или шаблона.

Посмотреть позиции вместе с артикулом и названием детали (нужны `line_id` для следующего шага):

```bash
curl -s "$BASE/orders/<ORDER_ID>/lines" -H "Authorization: Bearer $TOKEN"
```

После этого подтвердите заказ:

### Ручные позиции (нетиповой заказ)

Если типового BOM нет, менеджер добавляет позиции сам. Все три метода только для роли
`manager` и только для заказа в статусе `draft`.

Добавить позицию (`part_id` и `quantity` обязательны, `note` нет):

```bash
curl -s -X POST "$BASE/orders/<ORDER_ID>/lines" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"part_id": "<PART_ID>", "quantity": 2, "note": "Срочно"}'
```

Ответ `201`: те же поля, что у `GET /orders/{id}/lines` (`source: "manual"`,
`procurement_status: "not_ordered"`, `part_sku`, `part_name`). Одну запчасть можно
добавить второй строкой.

Изменить количество и/или примечание (меняются только переданные поля,
`"note": null` очищает примечание; работает и для `manual`, и для `template`):

```bash
curl -s -X PATCH "$BASE/orders/<ORDER_ID>/lines/<LINE_ID>" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"quantity": 5, "note": null}'
```

Удалить позицию (`204`, тела нет):

```bash
curl -s -X DELETE "$BASE/orders/<ORDER_ID>/lines/<LINE_ID>" \
  -H "Authorization: Bearer $TOKEN"
```

Ошибки:
- `401`: нет токена. `403`: роль не `manager`.
- `404`: «Заказ не найден», «Позиция не найдена» (в том числе `line_id` другого заказа),
  «Запчасть не найдена».
- `409`: заказ не в `draft`, либо запчасть неактивна («Нельзя добавить неактивную запчасть»).
- `422`: `quantity` не больше нуля или `null`, неверный UUID.

---

## 4. Закупка: PATCH статуса позиции

Закупку ведут `procurement` и `manager`. Закупка возможна только для заказа в статусе
`confirmed` или `in_procurement`, иначе `409`. Поэтому сначала подтвердите заказ
(раздел 2).

Логин закупщика:

```bash
PTOKEN=$(curl -s -X POST "$BASE/auth/login" \
  -d "username=procurement@example.com&password=procurement" | jq -r .access_token)
```

Перевод позиции в `ordered`:

```bash
curl -s -X PATCH "$BASE/orders/<ORDER_ID>/lines/<LINE_ID>/procurement" \
  -H "Authorization: Bearer $PTOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "procurement_status": "ordered",
    "supplier_name": "ООО ДронСнаб",
    "expected_delivery_date": "2026-12-20",
    "note": "Срочная поставка"
  }'
```

Допустимые переходы:

```
not_ordered → ordered | cancelled
ordered     → in_transit | cancelled
in_transit  → received | cancelled
received, cancelled: конечные
```

- Первый переход любой позиции в `ordered` переводит заказ `confirmed` → `in_procurement`.
- Когда все позиции `received` или `cancelled`, заказ становится `completed`.
- `ordered_at` проставляется автоматически; при `received` без даты `actual_delivery_date` = сегодня.
- `expected_delivery_date` не может быть раньше даты заказа (`ordered_at`), иначе `422`.
- Недопустимый переход: `409`. `viewer`: `403`.

Массовое обновление (до 50 позиций, всё или ничего):

```bash
curl -s -X PATCH "$BASE/orders/<ORDER_ID>/lines/procurement-bulk" \
  -H "Authorization: Bearer $PTOKEN" \
  -H "Content-Type: application/json" \
  -d '[
    {"line_id": "<LINE_ID_1>", "procurement_status": "ordered", "supplier_name": "Поставщик"},
    {"line_id": "<LINE_ID_2>", "procurement_status": "ordered", "note": "Срочно"}
  ]'
```

---

## 5. Отчёт по срокам (deadlines)

Открытые заказы (не `completed`/`cancelled`) со сроком выполнения, сначала самые ранние сроки.

```bash
# просроченные (срок раньше сегодняшнего дня)
curl -s "$BASE/reports/deadlines?overdue=true" -H "Authorization: Bearer $TOKEN"

# срок в ближайшие 7 дней (включая сегодня и день +7)
curl -s "$BASE/reports/deadlines?due_in_days=7" -H "Authorization: Bearer $TOKEN"

# оба условия: просроченные ИЛИ срок в ближайшие 7 дней
curl -s "$BASE/reports/deadlines?overdue=true&due_in_days=7" -H "Authorization: Bearer $TOKEN"
```

Без параметров возвращаются все открытые заказы со сроком. Заказы без `deadline_date` в отчёт не попадают.
`due_in_days`: целое от 0 до 3650.

Быстрый фильтр просрочки прямо в реестре: `GET /orders?overdue=true`.

---

## 6. Сводка закупки по заказу (procurement-summary)

```bash
curl -s "$BASE/reports/orders/<ORDER_ID>/procurement-summary" \
  -H "Authorization: Bearer $TOKEN"
```

Ответ:

```json
{
  "order_id": "<ORDER_ID>",
  "total_lines": 10,
  "by_status": {
    "not_ordered": 2,
    "ordered": 5,
    "in_transit": 0,
    "received": 3,
    "cancelled": 0
  },
  "percent_received": 30.0
}
```

- В `by_status` всегда присутствуют все статусы (нулевые тоже).
- `percent_received`: доля `received` от **всех** позиций, включая `cancelled`; округление до 0.1.
- Заказ без позиций: `total_lines: 0`, `percent_received: 0.0`. Нет заказа: `404`.

---

## Дополнительно

Импорт запчастей из CSV (UTF-8, колонки `sku,name,unit,category`; `manager`). Дубли `sku` пропускаются:

```bash
curl -s -X POST "$BASE/parts/import" \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@parts.csv;type=text/csv"
```

Ответ: `{"created": 2, "skipped": 1, "errors": []}`.

## Коды ошибок

| Код | Когда |
|-----|-------|
| `401` | нет токена, токен просрочен или неверен |
| `403` | роль не подходит (например, `viewer` пытается изменить данные) |
| `404` | заказ, заказчик, шаблон, деталь или позиция не найдены |
| `409` | конфликт: заказ не в `draft` (apply-template, confirm, PATCH), недопустимая отмена или переход закупки, дубль `sku`/`code`, неактивный шаблон |
| `422` | неверный формат данных: UUID, дата, пустое `name`, `limit` вне диапазона; confirm заказа без позиций |

Тело ошибки: `{"detail": "Текст причины"}`.