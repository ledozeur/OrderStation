import logging

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)

MAX_API_URL = "https://max.ru"


async def notify(text: str, *, client: httpx.AsyncClient | None = None) -> bool:
    """Отправляет текстовое уведомление в чат бота MAX.

    - Если `MAX_BOT_TOKEN` или `MAX_CHAT_ID` пустые, запрос не выполняется.
    - Любая сетевая ошибка или неуспешный HTTP-статус логируются и не пробрасываются наружу.
    """
    settings = get_settings()
    token = settings.max_bot_token.strip()
    chat_id = settings.max_chat_id.strip()

    if not token or not chat_id:
        return False

    headers = {"Authorization": token}
    params = {"chat_id": chat_id}
    payload = {"text": text}

    try:
        if client is not None:
            response = await client.post(MAX_API_URL, params=params, json=payload, headers=headers)
            response.raise_for_status()
        else:
            async with httpx.AsyncClient(timeout=10.0) as managed_client:
                response = await managed_client.post(
                    MAX_API_URL, params=params, json=payload, headers=headers
                )
                response.raise_for_status()
        return True
    except httpx.HTTPError as exc:
        logger.warning("Не удалось отправить сообщение в MAX: %s", exc)
        return False
    except Exception:
        logger.exception("Непредвиденная ошибка при отправке сообщения в MAX")
        return False
