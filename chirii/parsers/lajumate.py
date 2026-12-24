"""Lajumate.ro: rulat doar local, în browser (python -m chirii --local).

Linkurile au forma https://lajumate.ro/ad/<slug>-17113504 (verificat pe 24.12.2026).
Căutarea cu ?q= părea să nu filtreze, de aceea config-ul citește tot Brașovul și
stabilește zona din text.
"""
from __future__ import annotations

import re

from .base import HtmlParser


class LajumateParser(HtmlParser):
    SITE = "lajumate"
    AD_HREF = re.compile(r"lajumate\.ro/ad/[^?#]+-\d+")
    CARD_SELECTOR = None
    DETAIL_SELECTOR = "[class*=description], [itemprop=description]"
    ALLOW_EXTERNAL = False
    VERIFICAT = False
