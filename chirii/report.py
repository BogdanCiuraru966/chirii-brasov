"""Textul alertelor și al rezumatului zilnic (HTML pentru Telegram)."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from .models import Evaluare, Listing
from .telegram import esc

ROOMS_LABEL = {
    "garsoniera": "garsonieră", "studio": "studio", "2-camere": "2 camere",
    "3-camere": "3 camere", "4-camere": "4+ camere", "necunoscut": "camere ?",
}

MOTIVE_LABEL = {
    "pret": "preț", "tip": "tip", "zona": "zonă", "zona_neconfirmata": "zonă neconfirmată",
    "parcare": "fără parcare", "excludere": "cuvinte excluse", "scor": "scor mic",
    "ai_scor": "notă AI mică", "fara_pret": "fără preț", "alta_zona": "altă zonă (Astra, Răcădău…)",
    "disparut": "anunț șters",
}


@dataclass
class SourceStat:
    anunturi: int = 0
    pagini: int = 0
    strategie: str = ""
    eroare: str = ""
    avertismente: list[str] = field(default_factory=list)


@dataclass
class RunStats:
    zi: date
    surse: dict[str, SourceStat] = field(default_factory=dict)
    analizate: int = 0
    trimise_ok: int = 0
    trimise_nego: int = 0
    scaderi: int = 0
    mai_ieftin: int = 0
    duplicate: int = 0
    in_asteptare: int = 0
    respinse: Counter = field(default_factory=Counter)
    cereri: dict[str, int] = field(default_factory=dict)
    ai_apeluri: int = 0
    ai_erori: int = 0
    telegram_erori: int = 0
    curatate: int = 0
    amanate: Counter = field(default_factory=Counter)
    preturi_corectate: Counter = field(default_factory=Counter)
    noi_dar_vechi: int = 0
    prima_rulare: bool = False
    limita_detalii: int = 0
    unde: str = "github"


def seller_label(lst: Listing) -> str:
    sigur = "" if lst.vanzator_incredere == "mare" else " (probabil)"
    if lst.vanzator == "proprietar":
        return f"Proprietar{sigur}, fără comision"
    if lst.vanzator == "agentie":
        if lst.comision == "0":
            return f"Agenție{sigur}, comision 0"
        extra = "" if lst.comision == "da" else ", de confirmat"
        return f"Agenție{sigur}, comision ~50% dintr-o chirie + TVA{extra}"
    if lst.comision == "0":
        return "Vânzător neclar, dar scrie fără comision"
    return "Vânzător neclar: întreabă de comision"


def parking_label(lst: Listing) -> str:
    if lst.parcare == "da":
        det = lst.structurat.get("parcare_detaliu")
        return f"Parcare: da{' (' + det + ')' if det else ''}"
    if lst.parcare == "strada":
        return "Parcare: doar pe stradă, de întrebat"
    return "Parcare: nemenționată, de întrebat"


def price_label(lst: Listing) -> str:
    if lst.pret_sursa == "pagina":
        if lst.pret_lista and lst.pret_lista != lst.pret:
            return f"Preț verificat pe pagina anunțului (lista arăta {lst.pret_lista} EUR)"
        return "Preț verificat pe pagina anunțului"
    if lst.pret_sursa == "structurat":
        return "Preț din datele site-ului (neverificat pe pagină)"
    return "Preț citit din listă, NEVERIFICAT: confirmă pe site"


def date_label(lst: Listing, today: date | None) -> str:
    if not lst.publicat:
        return "Data publicării: necunoscută"
    d = date.fromisoformat(lst.publicat)
    if today is None:
        return f"Publicat: {d:%d.%m.%Y}"
    days = (today - d).days
    rel = "azi" if days <= 0 else "ieri" if days == 1 else f"acum {days} zile"
    return f"Publicat: {d:%d.%m.%Y} ({rel})"


def format_alert(lst: Listing, ev: Evaluare, kind: str = "nou", pret_vechi: int | None = None,
                 ai_probleme: str = "", today: date | None = None) -> str:
    if kind == "scadere":
        head = f"<b>[SCĂDERE PREȚ] {pret_vechi} → {lst.pret} EUR</b> ({ev.eticheta})"
    elif kind == "mai_ieftin":
        head = f"<b>[MAI IEFTIN PE ALT SITE] {pret_vechi} → {lst.pret} EUR</b> ({ev.eticheta})"
    else:
        head = f"<b>[{ev.eticheta}] {lst.pret} EUR</b>"

    specs = [ROOMS_LABEL.get(lst.camere, lst.camere)]
    if lst.suprafata:
        specs.append(f"{lst.suprafata:g} mp")
    if lst.etaj is not None:
        specs.append("parter" if lst.etaj == 0 else f"etaj {lst.etaj}")
    zona = ev.bonus_zona or lst.zona.title()

    lines = [
        f"{head} · {esc(' · '.join(specs))}",
        f"{esc(zona)} · {esc(lst.site)}",
        f"{esc(seller_label(lst))} · {esc(parking_label(lst))}",
        esc(f"{price_label(lst)} · {date_label(lst, today)}"),
    ]
    scor = f"Scor {ev.scor}/100"
    if ev.ai_scor is not None:
        scor += f" · AI {ev.ai_scor}/10"
        if ev.ai_motive:
            scor += f": {ev.ai_motive}"
    lines.append(esc(scor))
    if ev.motive:
        lines.append(esc("De reținut: " + "; ".join(ev.motive)))
    if ai_probleme:
        lines.append(f"<b>Atenție:</b> {esc(ai_probleme)}")
    if lst.titlu:
        lines.append(f"<i>{esc(lst.titlu[:150])}</i>")
    lines.append(esc(lst.url))
    if lst.surse_duplicat:
        other = "; ".join(f"{d['site']} ({d.get('pret', '?')} EUR) {d['url']}" for d in lst.surse_duplicat)
        lines.append(esc("Apare și pe: " + other))
    if ev.mesaj:
        lines.append("")
        lines.append(f"Mesaj propus ({'AI' if ev.mesaj_sursa == 'ai' else 'șablon'}), îl trimiți tu:")
        lines.append(f"<pre>{esc(ev.mesaj)}</pre>")
    return "\n".join(lines)


def format_summary(st: RunStats) -> str:
    total_cereri = sum(st.cereri.values())
    ok_surse = sum(1 for s in st.surse.values() if not s.eroare)
    lines = [
        f"<b>Rezumat {st.zi.strftime('%d.%m.%Y')}{' (Mac, browser)' if st.unde == 'local' else ''}</b>",
        f"Analizate: {st.analizate} anunțuri din {ok_surse}/{len(st.surse)} surse ({total_cereri} cereri HTTP)",
        f"Noi trimise: {st.trimise_ok + st.trimise_nego} (OK {st.trimise_ok}, NEGOCIABIL {st.trimise_nego})"
        f" · Scăderi de preț: {st.scaderi + st.mai_ieftin}",
        f"Duplicate între site-uri: {st.duplicate}",
    ]
    if st.prima_rulare:
        lines.insert(1, "Prima rulare: am parcurs toate paginile și toate anunțurile, inclusiv cele vechi.")
    if st.surse:
        per_site: dict[str, list[int]] = {}
        for k, src in st.surse.items():
            agg = per_site.setdefault(k.split("/")[0], [0, 0])
            agg[0] += src.anunturi
            agg[1] += src.pagini
        lines.append("Pe surse (anunțuri / pagini citite): " + esc(", ".join(
            f"{k} {a}/{p}" for k, (a, p) in sorted(per_site.items()))))
    if st.noi_dar_vechi:
        lines.append(f"Din cele noi, {st.noi_dar_vechi} sunt publicate de mai mult de 3 zile "
                     "(nu apăreau pe primele pagini sau abia acum au intrat în filtre).")
    if st.in_asteptare:
        expl = {
            "limita": f"limita de {st.limita_detalii} pagini de anunț pe site", "blocat": "site blocat",
            "eroare": "erori la descărcare", "max_alerte": "limita de alerte pe rulare",
            "telegram": "eroare Telegram", "fara_detalii": "descrierea nu s-a putut citi",
            "timp": "limita de timp a rulării",
        }
        parts = [f"{v} din cauza: {expl.get(k, k)}" for k, v in st.amanate.most_common()]
        lines.append(f"<b>Amânate pe rularea următoare: {st.in_asteptare}</b> ({esc('; '.join(parts))})")
    if st.preturi_corectate:
        parts = [f"{k} {v}" for k, v in st.preturi_corectate.most_common()]
        lines.append("Prețuri corectate după pagina anunțului: " + esc(", ".join(parts)))
    if st.respinse:
        parts = [f"{MOTIVE_LABEL.get(k, k)} {v}" for k, v in st.respinse.most_common()]
        lines.append("Respinse: " + ", ".join(parts))
    probleme = [(k, s) for k, s in sorted(st.surse.items()) if s.eroare or s.avertismente]
    if probleme:
        lines.append("<b>Surse cu probleme:</b>")
        for k, s in probleme:
            msg = s.eroare or "; ".join(s.avertismente)
            lines.append(f"- {esc(k)}: {esc(msg[:160])}")
    if st.ai_apeluri or st.ai_erori:
        lines.append(f"AI: {st.ai_apeluri} apeluri, {st.ai_erori} erori")
    if st.telegram_erori:
        lines.append(f"Telegram: {st.telegram_erori} mesaje netrimise")
    return "\n".join(lines)
