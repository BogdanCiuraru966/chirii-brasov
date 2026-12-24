"""Descărcare prin browser, pentru rularea locală pe Mac (python -m chirii --local).

Pentru OLX, Lajumate și Imobiliare.ro, care refuză cererile automate venite de pe
serverele GitHub. Principii:
- browser real, vizibil, cu profil propriu (cookie-urile rămân în .browser-profile/);
- nu ascundem că e automatizat: fără „stealth”, fără User-Agent schimbat, fără proxy;
- o verificare (captcha / „Just a moment…”) NU o rezolvă scriptul: te anunță și așteaptă
  să o rezolvi tu în fereastră; dacă nu o rezolvi în timpul stabilit, sare peste site;
- pauze de 6–12 secunde între pagini de pe același site.
"""
from __future__ import annotations

import logging
import random
import subprocess
import sys
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from .config import LocalCfg
from .http import Blocked, FetchError, looks_like_challenge

log = logging.getLogger(__name__)


def mac_notify(title: str, message: str) -> None:
    """Notificare macOS; pe alte sisteme doar scrie în terminal."""
    print(f"\n>>> {title}: {message}\n", flush=True)
    if sys.platform == "darwin":
        msg = message.replace('"', "'")
        subprocess.run(["osascript", "-e", f'display notification "{msg}" with title "{title}" sound name "Glass"'],
                       check=False, capture_output=True)


class BrowserFetcher:
    def __init__(self, cfg: LocalCfg, page: Any = None, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic, notify: Callable[[str, str], None] = mac_notify,
                 rng: random.Random | None = None):
        self.cfg = cfg
        self._sleep = sleep
        self._clock = clock
        self._notify = notify
        self._rng = rng or random.Random()
        self._last: dict[str, float] = {}
        self._count: dict[str, int] = {}
        self._blocked: dict[str, str] = {}
        self._pw = None
        self._ctx = None
        self.page = page if page is not None else self._launch()

    def _launch(self) -> Any:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as e:
            raise SystemExit("Lipsește Playwright. Rulează întâi: bash local/instaleaza.sh") from e
        self._pw = sync_playwright().start()
        kwargs: dict[str, Any] = {"headless": False, "locale": "ro-RO", "viewport": {"width": 1280, "height": 900}}
        if self.cfg.canal:
            kwargs["channel"] = self.cfg.canal
        self._ctx = self._pw.chromium.launch_persistent_context(self.cfg.profil_browser, **kwargs)
        return self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()

    def close(self) -> None:
        try:
            if self._ctx is not None:
                self._ctx.close()
            if self._pw is not None:
                self._pw.stop()
        except Exception:  # la închidere nu mai contează
            pass

    def stats(self) -> dict[str, int]:
        return dict(self._count)

    def blocked_hosts(self) -> dict[str, str]:
        return dict(self._blocked)

    def _wait_turn(self, host: str) -> None:
        last = self._last.get(host)
        if last is not None:
            target = self._rng.uniform(self.cfg.pauza_min, self.cfg.pauza_max)
            elapsed = self._clock() - last
            if elapsed < target:
                self._sleep(target - elapsed)

    def _content(self) -> str:
        # Derulăm puțin, ca anunțurile încărcate „la scroll” să apară în pagină.
        for _ in range(4):
            try:
                self.page.mouse.wheel(0, 2500)
            except Exception:
                break
            self.page.wait_for_timeout(400)
        return self.page.content()

    def get(self, url: str, site: str, kind: str = "lista") -> str:
        host = urlsplit(url).netloc.lower()
        if host in self._blocked:
            raise Blocked("site oprit în rularea asta", self._blocked[host])
        self._wait_turn(host)
        self._count[host] = self._count.get(host, 0) + 1
        try:
            resp = self.page.goto(url, wait_until="domcontentloaded", timeout=45000)
            self.page.wait_for_timeout(1500 + self._rng.randint(0, 1500))
            status = resp.status if resp is not None else 200
            html = self._content()
        except Exception as e:
            raise FetchError("browserul n-a putut deschide pagina", str(e)[:150]) from e
        finally:
            self._last[host] = self._clock()

        if status == 404:
            raise FetchError("HTTP 404 (URL schimbat?)", url)
        if looks_like_challenge(status, html):
            html = self._wait_for_human(host, url)
        return html

    def _wait_for_human(self, host: str, url: str) -> str:
        """Așteaptă să rezolvi tu verificarea în fereastra browserului."""
        limit = self.cfg.asteptare_verificare_minute * 60
        self._notify("Chirii: verificare în browser",
                     f"{host} cere o verificare. Rezolv-o în fereastra deschisă (aștept {limit / 60:.0f} min).")
        start = self._clock()
        while self._clock() - start < limit:
            self._sleep(5)
            try:
                html = self.page.content()
            except Exception:
                continue
            if not looks_like_challenge(200, html):
                log.info("%s: verificarea a fost rezolvată, continui", host)
                if urlsplit(self.page.url).netloc.lower() == host and self.page.url.split("#")[0] != url:
                    self.page.goto(url, wait_until="domcontentloaded", timeout=45000)
                    self.page.wait_for_timeout(1500)
                return self._content()
        motiv = "verificare nerezolvată în browser"
        self._blocked[host] = motiv
        raise Blocked(motiv, url)
