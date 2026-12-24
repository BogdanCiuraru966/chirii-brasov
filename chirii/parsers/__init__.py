"""Registrul parserelor: numele sursei din config.json -> clasa parserului."""
from __future__ import annotations

from .ascendent import AscendentParser
from .base import HtmlParser, ParseResult
from .blitz import BlitzParser
from .decent import DecentParser
from .estimob import EstimobParser
from .imobiliare import ImobiliareParser
from .imoradar24 import Imoradar24Parser
from .lajumate import LajumateParser
from .olx import OlxParser
from .publi24 import Publi24Parser
from .rentola import RentolaParser
from .romimo import RomimoParser
from .storia import StoriaParser
from .titania import TitaniaParser

PARSERS: dict[str, type[HtmlParser]] = {
    cls.SITE: cls
    for cls in (
        StoriaParser, Imoradar24Parser, RomimoParser, Publi24Parser, RentolaParser,
        BlitzParser, AscendentParser, TitaniaParser, EstimobParser, DecentParser,
        OlxParser, LajumateParser, ImobiliareParser,
    )
}


DOMAINS: dict[str, str] = {
    "storia.ro": "storia", "imoradar24.ro": "imoradar24", "romimo.ro": "romimo", "publi24.ro": "publi24",
    "rentola.ro": "rentola", "blitz.ro": "blitz", "ascendent.ro": "ascendent", "titania.group": "titania",
    "estimob.ro": "estimob", "decent.ro": "decent", "olx.ro": "olx", "lajumate.ro": "lajumate",
    "imobiliare.ro": "imobiliare",
}


def site_for_url(url: str, default: str) -> str:
    """Un anunț găsit pe Imoradar24 poate duce pe storia.ro: detaliile le citește parserul Storia."""
    from urllib.parse import urlsplit

    host = urlsplit(url).netloc.lower().split(":")[0]
    for dom, site in DOMAINS.items():
        if host == dom or host.endswith("." + dom):
            return site
    return default


def get_parser(site: str, curs_eur_ron: float = 5.0) -> HtmlParser:
    """Parserul dedicat sau, pentru o sursă nouă adăugată doar în config, cel generic."""
    cls = PARSERS.get(site)
    if cls is None:
        parser = HtmlParser(curs_eur_ron)
        parser.SITE = site
        return parser
    return cls(curs_eur_ron)


__all__ = ["DOMAINS", "PARSERS", "HtmlParser", "ParseResult", "get_parser", "site_for_url"]
