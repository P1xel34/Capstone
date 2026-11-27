import psycopg
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict

from config import Settings
from main import app


def test_index():
    response = TestClient(app).get("/")
    assert response.status_code == 200
    assert response.json() == {"message": "Добро пожаловать в гостевую книгу!"}


def test_health():
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready(client):
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_ready_returns_503_when_database_is_unavailable(client, monkeypatch):
    import main

    def unavailable_database():
        raise psycopg.OperationalError("database is unavailable")

    monkeypatch.setattr(main, "connect", unavailable_database)
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["detail"] == {
        "status": "not_ready",
        "database": "unavailable",
    }


def test_empty_messages(client):
    assert client.get("/messages").json() == []


def test_messages_saved_and_newest_first(client):
    messages = [
        {"author": "Матвей", "text": "Первое сообщение"},
        {"author": "O'Reilly", "text": "'); DROP TABLE messages; --"},
    ]
    for message in messages:
        response = client.post("/messages", json=message)
        assert response.status_code == 200
        assert response.json() == {"ok": True}
    assert client.get("/messages").json() == list(reversed(messages))


def test_missing_text_rejected(client):
    assert client.post("/messages", json={"author": "Матвей"}).status_code == 422
    assert client.get("/messages").json() == []


def test_metrics_expose_request_counter_and_latency_histogram(client):
    client.get("/")
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "http_requests_total" in response.text
    assert 'path="/"' in response.text
    assert "http_request_duration_seconds_bucket" in response.text
    assert "http_request_duration_seconds_count" in response.text


def test_alertmanager_webhook_is_received(client):
    payload = {
        "status": "firing",
        "alerts": [
            {
                "status": "firing",
                "labels": {
                    "alertname": "GuestbookHighRequestRate",
                    "severity": "warning",
                },
                "annotations": {"summary": "High request rate"},
            }
        ],
    }
    response = client.post("/alerts/webhook", json=payload)
    assert response.status_code == 200
    assert response.json() == {"received": 1}


def test_password_special_characters():
    password = "p@ss:/ word'\\end"
    settings = Settings(
        _env_file=None,
        db_host="localhost",
        db_port=5432,
        db_user="guestbook",
        db_password=password,
        db_name="guestbook_test",
    )
    assert conninfo_to_dict(settings.database_url)["password"] == password
