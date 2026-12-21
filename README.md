# Chirii Brașov: alerte pe Telegram

Caută zilnic apartamente de închiriat în Avantgarden (cu prioritate pentru Avantgarden 3)
și Tractorul și îți trimite pe Telegram anunțurile potrivite. Scriptul nu scrie și nu
trimite mesaje către proprietari; opțional (`"mesaj_propus": true`) poate atașa o ciornă
în alertă, pe care o trimiți tu.

## Ce face, pe scurt

1. Descarcă o pagină de rezultate pentru fiecare sursă din `config.json`, cu pauze între
   cereri, cu un User-Agent care spune ce e scriptul și cu respectarea `robots.txt`.
2. Extrage anunțurile cu un parser dedicat fiecărui site (`chirii/parsers/`).
3. Filtrează după preț, tip, cuvinte excluse, zonă și parcare. Deschide pagina anunțului
   doar pentru candidații care trec de primele filtre, în limita `max_detalii_per_site`.
4. Detectează proprietar sau agenție și comisionul, din datele site-ului, apoi din text.
5. Grupează același apartament postat pe mai multe site-uri și îl trimite o singură dată,
   cu toate linkurile.
6. Opțional, cere AI-ului o notă 1-10, o verificare a prețului și semnalele de alarmă.
7. Trimite alertele, apoi un rezumat: câte anunțuri au fost analizate, câte sunt noi și ce
   surse au avut probleme.
8. Ține minte prețul fiecărui anunț în `state.json` și te anunță când scade.

## Cum e verificat prețul

Prețul din pagina de rezultate poate fi greșit. Uneori e citit din textul cardului, alteori
dintr-un câmp care nu e chiria (la Storia, `rentPrice` e o sumă lunară separată, nu chiria).
De aceea:

- la Storia se folosește doar `totalPrice`;
- din text se ia suma etichetată „preț” sau „chirie”; sumele de lângă garanție, comision,
  întreținere, avans, „de la”, „/mp” sau „/zi” sunt ignorate;
- pentru fiecare candidat se deschide pagina anunțului, iar **prețul de acolo îl înlocuiește pe
  cel din listă**. Filtrele de preț se aplică după această corectare;
- o scădere de preț se anunță doar după ce e confirmată pe pagina anunțului (sau din datele
  structurate ale site-ului);
- alerta arată de unde vine prețul: „verificat pe pagina anunțului (lista arăta 380 EUR)”,
  „din datele site-ului” sau „NEVERIFICAT: confirmă pe site” (de exemplu pentru anunțurile
  de pe Imobiliare.ro găsite prin Imoradar24);
- rezumatul arată câte prețuri au fost corectate pe fiecare site. Un număr mare înseamnă că
  parserul site-ului citește greșit lista și trebuie reparat.

## De ce pot apărea anunțuri vechi mai târziu

- **Prima rulare** citește până la `max_detalii_prima_rulare` (25) pagini de anunț pe site, ca
  anunțurile deja publicate să vină din prima. În zilele următoare limita e
  `max_detalii_per_site` (8). Ce nu încape se amână, iar rezumatul spune câte și de ce.
- **Ordinea pe site**: dacă se citește doar prima pagină în ordinea implicită (cu anunțurile
  promovate primele), anunțurile vechi intră și ies din ea de la o zi la alta. La Storia,
  scriptul cere acum cele mai noi primele (`by=LATEST`), doar până la plafonul de preț
  (`priceMax`) și citește `pagini` pagini (2). Ce ai pus deja în URL-ul din config are prioritate.
- Fiecare alertă arată **data publicării**, când site-ul o oferă, iar rezumatul spune câte
  dintre anunțurile noi sunt mai vechi de 3 zile.

Etichete în Telegram:

| Etichetă | Când |
|---|---|
| `[OK]` | preț ≤ `price_alert_max` (430) |
| `[NEGOCIABIL]` | preț ≤ `price_negotiable_max` (500); mesajul propune politicos 430 |
| `[SCĂDERE PREȚ] 480 → 450` | un anunț deja trimis s-a ieftinit |
| `[MAI IEFTIN PE ALT SITE]` | același apartament a apărut mai ieftin pe alt portal |

## Instalare

1. **Telegram**: scrie lui @BotFather `/newbot` și copiază tokenul. Trimite-i botului un mesaj,
   apoi deschide `https://api.telegram.org/bot<TOKEN>/getUpdates` și ia `chat.id`.
2. **Repo**: încarcă toate fișierele, inclusiv folderul `.github/`. Fă repo-ul privat
   (Settings → General → Danger Zone → Change visibility), pentru că `state.json` conține
   istoricul anunțurilor, iar `config.json` profilul tău.
3. **Secrete** (Settings → Secrets and variables → Actions → New repository secret):
   `TG_TOKEN`, `TG_CHAT_ID` și, opțional, `ANTHROPIC_API_KEY`.
4. **Test**: Actions → chirii → Run workflow, cu „dry_run” bifat. Rezultatul apare în logul
   jobului. Rulează apoi fără „dry_run” și verifică Telegramul.

### Dacă vii de la versiunea veche

- Șterge `chirii.py`; codul e acum în folderul `chirii/`.
- Păstrează `seen.json` până la prima rulare. Linkurile din el sunt preluate în `state.json`,
  deci nu primești din nou anunțurile vechi. După aceea îl poți șterge.
- Workflow-ul rulează acum `python -m chirii`.

## Configurare (`config.json`)

| Cheie | Ce face |
|---|---|
| `price_alert_max`, `price_negotiable_max`, `price_min` | pragurile de preț în EUR; le poți scădea după Anul Nou |
| `tipuri` | `2-camere`, `garsoniera`, `studio` (sau `3-camere`) |
| `zone`, `cuvinte_zona` | zonele căutate și cuvintele care confirmă zona în text |
| `bonus_cuvinte` | puncte în plus pentru Avantgarden 3 (`avantgarden 3`, `ag3`…) |
| `cuvinte_excludere` | respinge anunțurile cu „regim hotelier”, „cazare”, … |
| `necesita_parcare` | respinge doar anunțurile care spun clar că nu au parcare; cele care nu pomenesc parcarea ajung la tine marcate „de întrebat” |
| `mesaj_propus` | `false` (implicit): alertele nu conțin mesaj pentru proprietar; `true`: adaugă o ciornă (AI sau șablon) |
| `profil` | despre tine; folosit de AI la notare și, dacă `mesaj_propus` e `true`, în ciornă |
| `ora_locala`, `fus_orar` | ora României după care rulează căutarea zilnică |
| `scadere_pret` | o scădere contează de la `min_eur` și `min_procent` în sus |
| `dedup` | toleranțele pentru „același apartament” |
| `ai_activ`, `ai_scor_minim`, `ai.model` | evaluarea AI; fără cheie API se folosesc doar regulile |
| `http` | pauze, limite de cereri pe site, pagini de anunț pe zi (`max_detalii_per_site`, `max_detalii_prima_rulare`), `robots.txt`, domenii fără cereri |
| `surse` | lista de URL-uri; `filtru_cuvinte: true` când URL-ul nu garantează zona; `pagini` = câte pagini de rezultate (doar unde parserul știe paginarea, acum Storia); `activ: false` dezactivează sursa |
| `tip_sursa` | site-uri care sunt mereu agenții |
| `max_alerte_pe_rulare` | restul anunțurilor se trimit a doua zi |

Pentru un test rapid poți suprascrie prețurile cu variabilele de mediu `PRICE_ALERT_MAX` și
`PRICE_NEGOTIABLE_MAX`.

Schimbările în `config.json` sunt verificate de workflow-ul `teste`. Dacă greșești ceva
(de exemplu o virgulă), primești email de la GitHub, iar rularea zilnică îți scrie pe
Telegram ce nu e în regulă.

## Site-uri cu protecție anti-bot

Imobiliare.ro, OLX, Lajumate și Home 4 You sunt dezactivate și trecute în
`http.domenii_fara_cereri`. Scriptul nu trimite **nicio** cerere spre ele, nici pentru
detaliile unui anunț găsit prin Imoradar24. Anunțurile lor ajung la tine prin Imoradar24,
care e agregator; detaliile se iau atunci doar din cardul de pe Imoradar24.

Dacă un site cere o verificare (captcha, „Just a moment…”, HTTP 403/429), scriptul nu mai
trimite cereri spre el în rularea respectivă și îți spune asta în rezumat. Nu încearcă să
ocolească verificarea.

## Ora și întârzierile GitHub

Cron-ul GitHub e în UTC și poate întârzia sau sări rulări. Workflow-ul pornește la 04:07,
05:07 și 06:07 UTC. Scriptul verifică ora României (`fus_orar`) și rulează la prima pornire
de după `ora_locala` (7:00), o singură dată pe zi. Nu trebuie să schimbi nimic vara.
Pornirile manuale (Run workflow) rulează mereu.

## Testare

### Local

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest -q                           # toate testele, fără rețea
python -m chirii --verifica tests/fixtures    # ce extrage fiecare parser din paginile salvate
python -m chirii --offline tests/fixtures --dry-run   # tot lanțul, pe paginile salvate
python -m chirii --dry-run --doar storia      # o rulare reală, doar Storia, fără Telegram
```

`--dry-run` afișează mesajele în terminal și nu salvează `state.json`. Pentru o rulare reală
pe Telegram, setează `TG_TOKEN` și `TG_CHAT_ID` și pornește fără `--dry-run`. Adaugă
`--force` dacă vrei să rulezi înainte de 7:00 sau a doua oară în aceeași zi.

### Pe GitHub

Actions → chirii → Run workflow. Opțiunile disponibile sunt `dry_run`, `doar` (de exemplu
`storia,imoradar24`) și `fara_ai`.

## Parsere

Fiecare site are un fișier în `chirii/parsers/`. Parserul încearcă, în ordine:

1. date structurate (Storia: `__NEXT_DATA__`);
2. JSON-LD (schema.org);
3. carduri HTML: linkurile care se potrivesc cu `AD_HREF`, plus containerul cu preț din jur;
4. dacă `AD_HREF` nu mai găsește nimic, detecția fără regex, cu un avertisment în rezumat.

Doar parserul Storia e scris după o structură cunoscută. Pentru celelalte site-uri,
`AD_HREF` și `DETAIL_SELECTOR` sunt marcate „neverificat” până există pagini reale în
`tests/fixtures/` (vezi README-ul de acolo). Când un site își schimbă structura și ajunge
la 0 anunțuri, pagina se salvează în artefactul `debug-html` al rulării (Actions → rularea
respectivă → Artifacts). O pui în `tests/fixtures/`, corectezi selectorul și rulezi testele.

O sursă nouă fără parser dedicat merge direct din `config.json`, cu parserul generic.

## Structura

```
chirii/
  main.py        orchestrare și linia de comandă
  config.py      încărcarea și validarea config.json
  http.py        descărcare politicoasă: robots.txt, buget, pauze, oprire la captcha
  parsers/       câte un parser pe site + baza comună
  extract.py     preț, camere, mp, etaj, parcare, proprietar/agenție
  scoring.py     filtre și scor 0-100
  dedup.py       același apartament pe mai multe site-uri
  ai.py          evaluare și mesaj prin API-ul Anthropic
  messages.py    mesaje-șablon și verificarea mesajelor
  state.py       state.json: istoric de prețuri, ce s-a trimis
  report.py      textul alertelor și al rezumatului
  telegram.py    trimiterea pe Telegram
tests/           pytest; fixtures/ pentru paginile reale
```
