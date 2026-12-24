"""Imobiliare.ro: rulat doar local, în browser (python -m chirii --local).

Structura n-a putut fi verificată (site-ul blochează citirea automată), deci se folosesc
JSON-LD și detecția automată a cardurilor din pagina deja afișată de browser.
"""
from __future__ import annotations

from .base import HtmlParser


class ImobiliareParser(HtmlParser):
    SITE = "imobiliare"
    AD_HREF = None
    CARD_SELECTOR = None
    DETAIL_SELECTOR = "[class*=description], [data-testid*=description], [itemprop=description]"
    ALLOW_EXTERNAL = False
    VERIFICAT = False
