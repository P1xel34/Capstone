# Changelog

## [0.2.0] — 2026-11-27

- Разделены liveness `/health` и readiness `/ready` с проверкой PostgreSQL и HTTP 503 при отказе БД.
- Добавлены JSON-логи HTTP-запросов без тел, query string и секретных заголовков.
- Добавлены Prometheus Counter и Histogram на `/metrics`.
- В Docker Compose добавлены Prometheus, Grafana и Alertmanager.
- Добавлен Alertmanager webhook `/alerts/webhook` и правила для высокой нагрузки и недоступности приложения.
- Добавлены provisioning источника данных и RED-дашборд Grafana.
- Добавлен k6-сценарий для контролируемой нагрузки и проверки алертинга.

## [0.1.0] — 2026-10-30

- Гостевая книга на FastAPI с PostgreSQL и постоянным volume.
- Сборка и запуск через Docker Compose.
- Ruff и pytest в GitHub Actions.
- Публикация latest при push в main после успешного check.
- Публикация версионного образа по git-тегу vX.Y.Z после успешного check.
