"""Descărcare politicoasă: robots.txt, buget de cereri per site, pauze, oprire la verificări.

Principii (cerute explicit):
- User-Agent onest, care spune ce e scriptul; nu imităm un browser.
- Nu încercăm să trecem de captcha / challenge: dacă apare, oprim site-ul pentru
  rularea curentă și raportăm în rezumat.
- Un număr mic de cereri pe site pe zi (max_cereri_per_site), cu pauze aleatoare
  între cererile către același host.
"""
from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import requests

from .config import HttpCfg

log = logging.getLogger(__name__)


class FetchError(Exception):
    """Eroare la descărcare; `motiv` apare în rezumatul zilnic."""

    def __init__(self, motiv: str, detaliu: str = ""):
        super().__init__(f"{motiv}: {detaliu}" if detaliu else motiv)
        self.motiv = motiv
        self.detaliu = detaliu


class Blocked(FetchError):
    pass


class RobotsDisallowed(FetchError):
    pass


class BudgetExceeded(FetchError):
    pass


class DomainExcluded(FetchError):
    pass


def is_excluded(host: str, domains: tuple[str, ...]) -> bool:
    host = host.lower().split(":")[0]
    return any(host == d or host.endswith("." + d) for d in domains)


_CHALLENGE_MARKERS = (
    "captcha", "cf-challenge", "challenge-platform", "cf_chl_", "verify you are human",
    "verifica daca esti om", "verifică dacă ești om", "datadome", "px-captcha", "perimeterx",
    "attention required! | cloudflare", "just a moment...", "access denied", "request unsuccessful. incapsula",
)


def looks_like_challenge(status: int, body: str) -> bool:
    head = body[:20000].lower()
    if status in (403, 429):
        return True
    if status == 503 and any(m in head for m in _CHALLENGE_MARKERS):
        return True
    # Pagină 200 foarte scurtă care conține un marker = aproape sigur o verificare.
    return status == 200 and len(body) < 30000 and any(m in head for m in _CHALLENGE_MARKERS)


class Fetcher(Protocol):
    def get(self, url: str, site: str, kind: str = "lista") -> str: ...
    def stats(self) -> dict[str, int]: ...


class PoliteFetcher:
    def __init__(
        self,
        cfg: HttpCfg,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        rng: random.Random | None = None,
    ):
        self.cfg = cfg
        self.session = session or requests.Session()
        self.session.headers.update({
            "User-Agent": cfg.user_agent,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "ro-RO,ro;q=0.9,en;q=0.5",
        })
        self._sleep = sleep
        self._clock = clock
        self._rng = rng or random.Random()
        self._last: dict[str, float] = {}
        self._count: dict[str, int] = {}
        self._robots: dict[str, RobotFileParser | None] = {}
        self._blocked: dict[str, str] = {}

    # -- utilitare
    @staticmethod
    def host(url: str) -> str:
        return urlsplit(url).netloc.lower()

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

    def _raw_get(self, url: str) -> requests.Response:
        host = self.host(url)
        if self._count.get(host, 0) >= self.cfg.max_cereri_per_site:
            raise BudgetExceeded("buget de cereri atins", f"{self.cfg.max_cereri_per_site} cereri pe {host}")
        self._wait_turn(host)
        self._count[host] = self._count.get(host, 0) + 1
        try:
            return self.session.get(url, timeout=self.cfg.timeout, allow_redirects=True)
        finally:
            self._last[host] = self._clock()

    # -- robots.txt
    def _robots_for(self, url: str) -> RobotFileParser | None:
        parts = urlsplit(url)
        host = parts.netloc.lower()
        if host in self._robots:
            return self._robots[host]
        robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
        rp: RobotFileParser | None = RobotFileParser()
        try:
            r = self._raw_get(robots_url)
            if r.status_code >= 500:
                # RFC 9309: robots.txt inaccesibil din cauza serverului => presupunem interdicție.
                self._robots[host] = None
                raise RobotsDisallowed("robots.txt indisponibil", f"HTTP {r.status_code}")
            if r.status_code >= 400:
                rp.parse([])  # 4xx => fără restricții
            else:
                rp.parse(r.text.splitlines())
        except requests.RequestException as e:
            self._robots[host] = None
            raise RobotsDisallowed("robots.txt inaccesibil", str(e)[:120]) from e
        self._robots[host] = rp
        return rp

    def _check_robots(self, url: str) -> None:
        if not self.cfg.respecta_robots:
            return
        host = self.host(url)
        if host in self._robots and self._robots[host] is None:
            raise RobotsDisallowed("robots.txt indisponibil", host)
        rp = self._robots_for(url)
        if rp is not None and not rp.can_fetch(self.cfg.user_agent, url):
            raise RobotsDisallowed("robots.txt nu permite", urlsplit(url).path)

    # -- API public
    def get(self, url: str, site: str, kind: str = "lista") -> str:
        host = self.host(url)
        if is_excluded(host, self.cfg.domenii_fara_cereri):
            raise DomainExcluded("domeniu exclus din config (anti-bot)", host)
        if host in self._blocked:
            raise Blocked("site oprit în rularea asta", self._blocked[host])
        self._check_robots(url)

        last_exc: Exception | None = None
        for attempt in (1, 2):
            try:
                r = self._raw_get(url)
            except BudgetExceeded:
                raise
            except requests.RequestException as e:
                last_exc = e
                log.warning("%s: eroare rețea la %s (încercarea %d): %s", site, url, attempt, e)
                continue
            body = r.text or ""
            if looks_like_challenge(r.status_code, body):
                motiv = f"verificare anti-bot / acces refuzat (HTTP {r.status_code})"
                self._blocked[host] = motiv
                raise Blocked(motiv, url)
            if r.status_code in (500, 502, 504):
                last_exc = FetchError(f"HTTP {r.status_code}")
                log.warning("%s: HTTP %d la %s (încercarea %d)", site, r.status_code, url, attempt)
                continue
            if r.status_code == 404:
                raise FetchError("HTTP 404 (URL schimbat?)", url)
            if r.status_code >= 400:
                raise FetchError(f"HTTP {r.status_code}", url)
            return body
        raise FetchError("eșec după 2 încercări", str(last_exc)[:150])


class OfflineFetcher:
    """Citește pagini salvate: <dir>/<site>_lista.html și <dir>/<site>_anunt.html.

    Pentru teste și pentru `python -m chirii --offline DIR`. Orice anunț al unui site
    primește aceeași pagină de anunț salvată, suficient ca să verifici tot lanțul.
    """

    def __init__(self, directory: str | Path):
        self.dir = Path(directory)
        self._count: dict[str, int] = {}

    def stats(self) -> dict[str, int]:
        return dict(self._count)

    def blocked_hosts(self) -> dict[str, str]:
        return {}

    def get(self, url: str, site: str, kind: str = "lista") -> str:
        path = self.dir / f"{site}_{kind}.html"
        self._count[site] = self._count.get(site, 0) + 1
        if not path.exists():
            raise FetchError("fișier offline lipsă", str(path))
        return path.read_text(encoding="utf-8", errors="replace")
