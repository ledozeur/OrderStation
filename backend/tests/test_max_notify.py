import logging

import httpx
import pytest

from app.config import get_settings
from app.services import max_notify


@pytest.fixture(autouse=True)
def _clear_settings_cache() -> None:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_notify_skips_when_env_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_BOT_TOKEN", "")
    monkeypatch.setenv("MAX_CHAT_ID", "")

    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"ok": True})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        sent = await max_notify.notify("Тестовое сообщение", client=client)

    assert sent is False
    assert len(calls) == 0


@pytest.mark.asyncio
async def test_notify_sends_single_request_when_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MAX_BOT_TOKEN", "secret-max-token")
    monkeypatch.setenv("MAX_CHAT_ID", "123456789")

    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"message": {"body": {"mid": "m-1"}}})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        sent = await max_notify.notify("Заказ ORD-2026-00001 подтверждён", client=client)

    assert sent is True
    assert len(calls) == 1
    req = calls[0]
    assert req.method == "POST"
    assert req.url.params["chat_id"] == "123456789"
    assert req.headers["Authorization"] == "secret-max-token"
    assert b"ORD-2026-00001" in req.content


@pytest.mark.asyncio
async def test_notify_logs_and_swallows_network_error(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("MAX_BOT_TOKEN", "secret-max-token")
    monkeypatch.setenv("MAX_CHAT_ID", "123456789")

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    transport = httpx.MockTransport(handler)
    with caplog.at_level(logging.WARNING):
        async with httpx.AsyncClient(transport=transport) as client:
            sent = await max_notify.notify("Проверка сбоя сети", client=client)

    assert sent is False
    assert any("Не удалось отправить сообщение в MAX" in rec.message for rec in caplog.records)
