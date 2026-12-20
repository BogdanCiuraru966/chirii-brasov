import os, re, json, requests
from bs4 import BeautifulSoup

BASE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8"))
SEEN_PATH = os.path.join(BASE, "seen.json")
TG_TOKEN = os.environ.get("TG_TOKEN")
TG_CHAT = os.environ.get("TG_CHAT_ID")
AI_KEY = os.environ.get("ANTHROPIC_API_KEY")

ALERT_MAX = int(os.environ.get("PRICE_ALERT_MAX") or CFG["price_alert_max"])
NEGO_MAX = int(os.environ.get("PRICE_NEGOTIABLE_MAX") or CFG["price_negotiable_max"])
PRICE_MIN = CFG.get("price_min", 150)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "ro-RO,ro;q=0.9,en;q=0.5",
}

def tg(text):
    if not TG_TOKEN or not TG_CHAT:
        print(text); return
    for i in range(0, len(text), 3900):
        requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
                      data={"chat_id": TG_CHAT, "text": text[i:i+3900],
                            "disable_web_page_preview": "false"}, timeout=20)

def get(url):
    r = requests.get(url, headers=HEADERS, timeout=25)
    r.raise_for_status()
    return r.text

def to_price(s):
    m = re.search(r"(\d{2,3}(?:[\.\s]\d{3})?)\s*(?:€|EUR|eur|euro|Euro)", s)
    return int(re.sub(r"\D", "", m.group(1))) if m else None

def parse_next_data(html, base):
    out = []
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        return out
    try:
        data = json.loads(m.group(1))
    except Exception:
        return out
    def walk(o):
        if isinstance(o, dict):
            slug = o.get("slug")
            tp = o.get("totalPrice") or o.get("rentPrice")
            price = tp.get("value") if isinstance(tp, dict) else None
            if slug and price:
                out.append({"url": f"{base}/ro/oferta/{slug}", "price": int(price),
                            "text": " ".join(str(o.get(k, "")) for k in ("title", "locationLabel", "estate"))})
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(data)
    return out

def parse_html(html, base):
    out = []
    soup = BeautifulSoup(html, "html.parser")
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith("#") or href.startswith("javascript"):
            continue
        if href.startswith("/"):
            href = base + href
        if not href.startswith("http"):
            continue
        card = a
        for _ in range(4):
            if card.parent is not None:
                card = card.parent
        txt = card.get_text(" ", strip=True)[:800]
        p = to_price(txt)
        if p and len(a.get_text(strip=True)) > 8:
            out.append({"url": href.split("#")[0], "price": p, "text": txt})
    return out

def classify(text):
    t = text.lower()
    if "garsonier" in t: return "garsoniera"
    if "studio" in t: return "studio"
    if re.search(r"\b2\s*camere|două camere|doua camere|2 cam\b", t): return "2-camere"
    return "necunoscut"

def seller_type(text):
    t = text.lower()
    if re.search(r"comision\s*0|fara comision|fără comision|proprietar", t):
        return "PROPRIETAR/fara comision"
    if re.search(r"comision|agentie|agenție|imobiliar|exclusivitate", t):
        return "AGENTIE (comision ~50% + TVA)"
    return "necunoscut"

def collect():
    results, errors = {}, []
    for s in CFG["surse"]:
        if s["zona"] not in CFG["zone"]:
            continue
        url = s["url"]
        try:
            html = get(url)
            base = re.match(r"https?://[^/]+", url).group(0)
            items = parse_next_data(html, base) or parse_html(html, base)
            if not items:
                errors.append(f"{s['nume']}/{s['zona']}: 0 anunturi (blocat sau structura schimbata)")
            for it in items:
                it["site"], it["zona"] = s["nume"], s["zona"]
                results.setdefault(it["url"], it)
        except Exception as e:
            errors.append(f"{s['nume']}/{s['zona']}: {str(e)[:120]}")
    return list(results.values()), errors

def detail(url):
    try:
        soup = BeautifulSoup(get(url), "html.parser")
        for s in soup(["script", "style", "nav", "footer"]):
            s.decompose()
        return soup.get_text(" ", strip=True)[:6000]
    except Exception:
        return ""

def ai_eval(item, text, seller):
    if not (CFG["ai_activ"] and AI_KEY):
        return None
    p = CFG["profil"]
    prompt = f"""Evaluezi un anunt de inchiriere din Brasov pentru {p['nume']} ({p['meserie']}; {p['detalii']}).
Vrea: apartament curat si ingrijit, lumina, liniste, parcare, o camera separata pentru birou (de aceea prefera 2 camere).
Anunt (pret {item['price']} EUR, zona {item['zona']}, vanzator: {seller}):
{text[:3500]}

Raspunde DOAR cu JSON valid: {{"scor":1-10,"motive":"max 2 propozitii in romana","mesaj":"mesaj scurt (3-5 propozitii) in romana, natural, ca de la un om, fara emoji, fara formule rigide sau clisee. Include 1 detaliu concret din anunt. Spune ca ofera: {p['oferta']}. Daca pretul depaseste {ALERT_MAX} EUR, propune politicos {ALERT_MAX} EUR in schimbul acestor avantaje, fara sa insiste. Semneaza {p['nume']}."}}"""
    try:
        r = requests.post("https://api.anthropic.com/v1/messages",
            headers={"x-api-key": AI_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": "claude-3-5-haiku-latest", "max_tokens": 700,
                  "messages": [{"role": "user", "content": prompt}]}, timeout=45)
        txt = r.json()["content"][0]["text"]
        return json.loads(re.search(r"\{.*\}", txt, re.S).group(0))
    except Exception as e:
        print("AI eroare:", e)
        return None

def basic_message(item):
    p = CFG["profil"]
    return (f"Bună ziua, am văzut anunțul pentru apartament și sunt interesat. Sunt {p['meserie']}, {p['detalii']}. "
            f"Pot oferi {p['oferta']}. Se poate la {ALERT_MAX} euro? Putem stabili o vizionare. Mulțumesc, {p['nume']}.")

def main():
    seen = set(json.load(open(SEEN_PATH)))
    items, errors = collect()
    sent = 0
    for it in items:
        if it["url"] in seen or not (PRICE_MIN <= it["price"] <= NEGO_MAX):
            continue
        tip = classify(it["text"])
        if tip != "necunoscut" and tip not in CFG["tipuri"]:
            continue
        d = detail(it["url"])
        full = (it["text"] + " " + d).lower()
        kw = CFG["cuvinte_zona"].get(it["zona"], [])
        if kw and it["site"] in ("storia", "rentola", "lajumate", "imobiliare", "publi24", "olx", "decent") \
                and not any(k in full for k in kw):
            seen.add(it["url"]); continue
        if CFG["necesita_parcare"] and d and "parcar" not in full:
            seen.add(it["url"]); continue
        seller = seller_type(full)
        ev = ai_eval(it, it["text"] + " " + d, seller)
        if ev and ev.get("scor", 0) < CFG["ai_scor_minim"]:
            seen.add(it["url"]); continue
        tag = "OK" if it["price"] <= ALERT_MAX else "NEGOCIABIL"
        msg = f"[{tag}] {it['price']} EUR | {it['site']} | {it['zona']} | {tip}\n{seller}\n{it['url']}"
        if ev:
            msg += f"\nScor: {ev.get('scor')}/10 - {ev.get('motive','')}\n\nMesaj propus:\n{ev.get('mesaj','')}"
        else:
            msg += f"\n\nMesaj propus:\n{basic_message(it)}"
        tg(msg)
        seen.add(it["url"]); sent += 1
    if errors:
        tg("Probleme surse:\n" + "\n".join(errors))
    tg(f"Rulare terminata: {sent} anunturi noi, {len(items)} analizate.") if os.environ.get("TG_SUMMARY") else None
    json.dump(sorted(seen), open(SEEN_PATH, "w"), indent=1)

if __name__ == "__main__":
    main()
