# Гостевая книга — FastAPI + PostgreSQL + Observability

Учебный сервис гостевой книги. Помимо исходного API, проект собирает RED-метрики, пишет JSON-логи, проверяет готовность PostgreSQL и отправляет алерты через Prometheus и Alertmanager. Grafana автоматически подключает Prometheus и загружает дашборд.

## Что добавлено

- `GET /health` — liveness: быстрый ответ процесса без обращения к БД.
- `GET /ready` — readiness: выполняет `SELECT 1`; при недоступной PostgreSQL возвращает HTTP 503.
- JSON-логирование через `structlog` каждого HTTP-запроса: время, метод, путь, статус и длительность. Тела запросов, query string и заголовки авторизации не записываются.
- `GET /metrics` — Prometheus Counter `http_requests_total` и Histogram `http_request_duration_seconds`.
- Prometheus собирает метрики каждые 5 секунд и проверяет правила из `prometheus/alert_rules.yml`.
- Alertmanager отправляет уведомления на `/alerts/webhook` внутри Docker-сети; приложение пишет структурированное событие `alert_received`.
- Grafana автоматически подключает Prometheus и импортирует RED-дашборд (Rate, Duration p95, Errors).
- k6 создаёт постоянный контролируемый поток запросов; он должен активировать алерт `GuestbookHighRequestRate`.

## Запуск в Windows (PowerShell)

Нужен Docker Desktop с Linux containers и Docker Compose v2. Из корня проекта:

В архиве уже есть заполненный временными локальными паролями файл `.env`. При необходимости откройте его и замените значения `POSTGRES_PASSWORD` и `GRAFANA_ADMIN_PASSWORD` на собственные. Файл `.env` исключён из Git через `.gitignore`; не публикуйте его и не отправляйте в репозиторий. Шаблон без паролей находится в `.env.example`.

Запустите весь стек одной командой:

```powershell
docker compose up --build -d --wait
```

Откройте сервисы:

| Сервис | Адрес | Назначение |
|---|---|---|
| Guestbook API | http://localhost:8000/docs | Swagger UI |
| Liveness | http://localhost:8000/health | Проверка процесса |
| Readiness | http://localhost:8000/ready | Проверка PostgreSQL |
| Метрики | http://localhost:8000/metrics | Prometheus exposition |
| Prometheus | http://localhost:9090 | Targets, метрики и срабатывания правил |
| Grafana | http://localhost:3000 | RED-дашборд |
| Alertmanager | http://localhost:9093 | Состояния и группы алертов |

Логин и пароль Grafana задаются в `.env` (по умолчанию пользователь `admin`; обязательно задайте собственный пароль).

## Проверка приёмочного сценария

### 1. Убедиться, что приложение готово

```powershell
Invoke-RestMethod http://localhost:8000/health
Invoke-RestMethod http://localhost:8000/ready
```

Оба запроса должны вернуть HTTP 200, пока PostgreSQL работает.

### 2. Убедиться, что собираются RED-метрики

Откройте `http://localhost:9090/targets`: target `guestbook` должен быть в состоянии `UP`. В Grafana откройте дашборд **Guestbook — RED metrics**. В нём есть три панели: скорость запросов, p95 задержки и частота ответов 5xx.

### 3. Запустить контролируемую нагрузку

Из корня проекта:

```powershell
docker compose --profile testing run --rm k6
```

k6 в течение 45 секунд создаёт около 10 итераций в секунду (каждая итерация делает несколько HTTP-запросов). Правило `GuestbookHighRequestRate` должно перейти в `firing`. Проверьте:

- Prometheus → **Alerts**: правило `GuestbookHighRequestRate`;
- Alertmanager → http://localhost:9093: активное уведомление;
- логи API: событие `alert_received`.

Посмотреть логи приложения:

```powershell
docker compose logs --tail 100 app
```

Каждая строка прикладного лога — отдельный JSON-объект. В лог не попадают тела запросов, пароли, query string или заголовки авторизации.

### 4. Проверить отказ PostgreSQL

```powershell
docker compose stop db
```

`GET /health` продолжает возвращать HTTP 200, а `GET /ready` должен вернуть HTTP 503. После проверки восстановите базу:

```powershell
docker compose start db
docker compose up -d --wait
```

## API гостевой книги

Добавить сообщение:

```json
{"author":"Матвей","text":"Привет из Docker!"}
```

Отправьте его через `POST /messages` в Swagger. `GET /messages` возвращает сообщения от новых к старым. PostgreSQL хранит их в постоянном Docker volume `postgres_data`.

## Локальные проверки

Python 3.12 и uv. При первом `uv sync` зависимости разрешаются из `pyproject.toml`, после чего uv создаёт `uv.lock`; сохраните его в Git для фиксированных версий следующих сборок.

```powershell
uv sync --dev
uv run ruff check .
```

Для pytest нужна отдельная одноразовая PostgreSQL: тесты очищают таблицу `messages`. Не запускайте их на базе с нужными данными.

```powershell
docker run --name guestbook-test-db --rm -d -p 127.0.0.1:5433:5432 -e POSTGRES_USER=guestbook -e POSTGRES_PASSWORD=ci_test_password -e POSTGRES_DB=guestbook_test postgres:16
docker exec guestbook-test-db pg_isready -U guestbook -d guestbook_test
$env:DB_HOST = "localhost"
$env:DB_PORT = "5433"
$env:DB_USER = "guestbook"
$env:DB_PASSWORD = "ci_test_password"
$env:DB_NAME = "guestbook_test"
uv run pytest
docker stop guestbook-test-db
Remove-Item Env:DB_HOST, Env:DB_PORT, Env:DB_USER, Env:DB_PASSWORD, Env:DB_NAME
```

GitHub Actions выполняет Ruff и pytest на отдельной PostgreSQL при push и pull request. После успешной проверки push в `main` публикует образ в GHCR с тегом `latest`, а тег `vX.Y.Z` — версионный образ.

## Остановка

```powershell
docker compose down
```

Обычная остановка сохраняет данные БД в volume. Команда `docker compose down -v` удалит volume с сообщениями и данными Grafana/Prometheus/Alertmanager — используйте её только для полного сброса учебного стенда.

## Структура наблюдаемости

```text
app (/metrics) ──scrape──> Prometheus ──alerts──> Alertmanager
    │                          │                       │
    └── JSON stdout logs       └── datasource          └── POST /alerts/webhook
                               │                               │
                               v                               v
                            Grafana                       app JSON logs
                         (RED dashboard)

k6 ── HTTP load ──> app ──> GuestbookHighRequestRate alert
```
