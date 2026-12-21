"""Trimitere pe Telegram (HTML), cu împărțire pe bucăți și respectarea limitelor."""
from __future__ import annotations

import html
import logging
import time

import requests

log = logging.getLogger(__name__)

LIMIT = 4000  # Telegram acceptă 4096 caractere; păstrăm o margine


def esc(text: object) -> str:
    return html.escape(str(text), quote=False)


def chunks(text: str, limit: int = LIMIT) -> list[str]:
    """Taie la granița de rând, ca să nu rupem tag-urile HTML."""
    out: list[str] = []
    cur = ""
    for line in text.split("\n"):
        while len(line) > limit:
            if cur:
                out.append(cur)
                cur = ""
            out.append(line[:limit])
            line = line[limit:]
        candidate = f"{cur}\n{line}" if cur else line
        if len(candidate) > limit:
            out.append(cur)
            cur = line
        else:
            cur = candidate
    if cur:
        out.append(cur)
    return out


class Telegram:
    def __init__(self, token: str | None, chat_id: str | None, dry_run: bool = False,
                 session: requests.Session | None = None, sleep=time.sleep):
        self.token = token
        self.chat_id = chat_id
        self.dry_run = dry_run or not (token and chat_id)
        self.session = session or requests.Session()
        self._sleep = sleep
        self.trimise = 0
        self.erori = 0
        self.log: list[str] = []  # pentru teste și --dry-run

    def send(self, text: str, preview: bool = False) -> bool:
        ok = True
        for part in chunks(text):
            ok = self._send_one(part, preview) and ok
        return ok

    def _send_one(self, text: str, preview: bool) -> bool:
        self.log.append(text)
        if self.dry_run:
            print("----- TELEGRAM (dry-run) -----\n" + text + "\n")
            return True
        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        data = {
            "chat_id": self.chat_id, "text": text, "parse_mode": "HTML",
            "link_preview_options": '{"is_disabled": %s}' % ("false" if preview else "true"),
        }
        for attempt in (1, 2, 3):
            try:
                r = self.session.post(url, data=dict(data), timeout=20)
            except requests.RequestException as e:
                log.warning("Telegram: eroare rețea (%s), încercarea %d", e, attempt)
                self._sleep(3 * attempt)
                continue
            if r.status_code == 429:
                wait = float((r.json().get("parameters") or {}).get("retry_after", 5))
                self._sleep(min(wait, 60))
                continue
            if r.status_code == 400 and "parse" in r.text.lower():
                # HTML invalid: trimitem textul simplu decât să pierdem alerta
                log.warning("Telegram a refuzat HTML-ul; retrimit ca text simplu")
                data.pop("parse_mode", None)
                continue
            if r.ok:
                self.trimise += 1
                self._sleep(0.5)  # sub limita de ~1 mesaj/secundă pe chat
                return True
            log.error("Telegram HTTP %d: %s", r.status_code, r.text[:200])
            break
        self.erori += 1
        return False
