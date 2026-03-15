import logging
import requests
from config import TELEGRAM_TOKEN, TELEGRAM_CHAT_ID

logger = logging.getLogger(__name__)

BASE_URL = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"


def send_alert_sync(message: str, chart_png: bytes | None = None):
    """通过 HTTP 直接发送 Telegram 消息，避免 asyncio 冲突。"""
    try:
        if chart_png:
            resp = requests.post(
                f"{BASE_URL}/sendPhoto",
                data={"chat_id": TELEGRAM_CHAT_ID, "caption": message},
                files={"photo": ("chart.png", chart_png, "image/png")},
                timeout=30,
            )
        else:
            resp = requests.post(
                f"{BASE_URL}/sendMessage",
                data={"chat_id": TELEGRAM_CHAT_ID, "text": message},
                timeout=30,
            )
        resp.raise_for_status()
        logger.info("Telegram 消息已发送")
    except Exception as e:
        logger.error(f"Telegram 发送失败: {e}")
