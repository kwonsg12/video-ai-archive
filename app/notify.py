"""텔레그램 알림. 토큰/챗ID는 사용 시점에 환경변수에서 읽는다(지연)."""
import os

import httpx
from dotenv import load_dotenv

# notify 가 단독 임포트되어도 .env 가 보장되도록(멱등). config 미임포트 경로 대비.
load_dotenv()


def send_telegram(text: str) -> bool:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return False
    try:
        resp = httpx.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"},
            timeout=15,
        )
        return resp.status_code == 200
    except Exception:
        return False
