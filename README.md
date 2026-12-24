# Chirii Brașov: alerte pe Telegram

Caută apartamente de închiriat în Avantgarden (cu prioritate pentru Avantgarden 3) și
Tractorul și îți trimite pe Telegram anunțurile potrivite. Rulează în două locuri:

| Unde | Ce citește | Când |
|---|---|---|
| **GitHub Actions** | Storia (tot Brașovul + zonele), Romimo (tot Brașovul + zonele), Imoradar24, Rentola, Blitz, Ascendent, Titania, Estimob | automat, dimineața după 7:00 |
| **Mac-ul tău**, în browser | OLX, Lajumate, Imobiliare.ro (blochează cererile venite de pe serverele GitHub) | când pornești tu sau programat zilnic |

Scriptul nu scrie și nu trimite mesaje către proprietari.

## Ce face o rulare

1. **Parcurge toate paginile** de rezultate ale fiecărei surse, urmând linkul „Următoarea”,
   până nu mai apar anunțuri noi (cel mult `pagini` pe sursă).
2. Sursele „auto” citesc **tot Brașovul**; zona se stabilește din text (cuvintele din
   `cuvinte_zona`). Anunțurile care arată clar altă zonă (Astra, Răcădău…, lista
   `zone_alte`) sunt eliminate fără să mai fie deschise.
3. Filtrează după preț, tip și cuvinte excluse, apoi **deschide pagina fiecărui candidat**:
   verifică prețul, zona, parcarea, proprietar/agenție. Nu mai există limită de câte anunțuri
   pe zi: limita e doar timpul (`max_durata_minute`). Paginile deja citite rămân în cache.
4. Grupează același apartament de pe mai multe site-uri și îl trimite o singură dată.
5. Trimite alertele, apoi un rezumat: câte anunțuri și pagini a citit pe fiecare sursă,
   câte sunt noi, ce a respins și de ce, ce surse au avut probleme.
6. Ține minte prețurile și te anunță când un anunț se ieftinește.

**Prima rulare** după actualizare citește tot ce e publicat acum, deci poate dura 20–40 de
minute pe GitHub. Rulările următoare citesc tot listele, dar deschid doar anunțurile noi, așa că
durează câteva minute.

**Minute GitHub:** un repo privat are 2000 de minute gratuite pe lună. O rulare zilnică de
5–15 minute înseamnă aproximativ 150–450 de minute pe lună.

## Etichete în Telegram

| Etichetă | Când |
|---|---|
| `[OK]` | preț ≤ `price_alert_max` (430) |
| `[NEGOCIABIL]` | preț ≤ `price_negotiable_max` (500) |
| `[SCĂDERE PREȚ] 480 → 450` | un anunț deja trimis s-a ieftinit (confirmat pe pagina anunțului) |
| `[MAI IEFTIN PE ALT SITE]` | același apartament a apărut mai ieftin pe alt portal |

Fiecare alertă arată de unde vine prețul („verificat pe pagina anunțului” sau „NEVERIFICAT”)
și data publicării, când site-ul o oferă. Rezumatul de pe Mac are titlul „Rezumat (Mac, browser)”.

## Instalare pe GitHub

1. Repo privat (Settings → General → Danger Zone → Change visibility).
2. Secrete (Settings → Secrets and variables → Actions): `TG_TOKEN`, `TG_CHAT_ID`, opțional `ANTHROPIC_API_KEY`.
3. Actions → chirii → Run workflow (cu `dry_run` pentru test).

## Instalare pe Mac (OLX, Lajumate, Imobiliare.ro)

Ai nevoie de o copie a repo-ului pe Mac, ca scriptul să poată citi ce a trimis rularea de pe
GitHub și să urce ce a găsit el.

1. **Copia repo-ului.** Cel mai simplu e cu GitHub Desktop (https://desktop.github.com):
   File → Clone repository → alegi repo-ul. Sau din Terminal:
   `git clone https://github.com/UTILIZATOR/REPO.git` (la parolă îți ceri un token din
   GitHub → Settings → Developer settings, ori folosești `gh auth login`).
2. **Instalare**, din Terminal, în folderul repo-ului:
   ```bash
   bash local/instaleaza.sh
   open -e .env        # pui TG_TOKEN și TG_CHAT_ID, aceleași ca în GitHub Secrets
   ```
   Scriptul cere Python 3.10 sau mai nou. Dacă nu-l ai, îl instalezi de pe python.org.
3. **Prima rulare:** `bash local/ruleaza.sh`
   Se deschide o fereastră de browser care trece prin pagini singură; o poți lăsa în fundal.
   Dacă un site cere o verificare (captcha), primești o notificare pe Mac și scriptul așteaptă
   până la 10 minute să o rezolvi tu în fereastră. Scriptul nu rezolvă verificările singur. La
   prima rulare apar și bannerele de cookie-uri; le accepți o dată, iar browserul le ține
   minte (în `.browser-profile/`, care rămâne doar pe Mac).
4. **Rulare zilnică automată (opțional):** `bash local/programeaza.sh` (implicit la 08:30;
   `bash local/programeaza.sh 9 15` pentru 09:15; `bash local/programeaza.sh stop` ca s-o
   oprești). Dacă Mac-ul doarme la ora aceea, rularea pornește când îl trezești. Mac-ul trebuie
   să fie deschis și logat, pentru că browserul e vizibil.

`local/ruleaza.sh` face `git pull` înainte, ca să știe ce a trimis deja GitHub, și urcă la final
`state_local.json`. Fiecare rulare își scrie propriul fișier de stare (`state.json` pe GitHub,
`state_local.json` pe Mac) și îl citește pe al celeilalte, deci nu primești același anunț de
două ori și nu apar conflicte git. Jurnalele sunt în `local/logs/`.

**Despre termenii site-urilor:** OLX și Imobiliare.ro interzic în termenii lor accesul
automat, iar runner-ul local nu verifică `robots.txt`. E o unealtă pentru uz personal, la
frecvență mică (o rulare pe zi, cu pauze de 6–12 secunde între pagini), cu un browser real care
nu se ascunde și nu ocolește verificările. Decizia de a o folosi îți aparține.

## Configurare (`config.json`)

| Cheie | Ce face |
|---|---|
| `price_alert_max`, `price_negotiable_max`, `price_min` | pragurile de preț în EUR |
| `tipuri` | `2-camere`, `garsoniera`, `studio` (sau `3-camere`) |
| `zone`, `cuvinte_zona` | zonele căutate și cuvintele care le recunosc (inclusiv complexe: Top City, Grandis, Kasper…) |
| `zone_alte` | zone care nu te interesează; un anunț care le pomenește fără o zonă de-a ta e eliminat |
| `bonus_cuvinte` | puncte în plus pentru Avantgarden 3 |
| `cuvinte_excludere` | regim hotelier, cazare, „oferta rezervată”, cameră în apartament… |
| `necesita_parcare` | respinge doar anunțurile care spun clar că nu au parcare |
| `ora_locala`, `fus_orar` | ora României după care rulează căutarea zilnică pe GitHub |
| `http` | pauze (3–6 s), `max_durata_minute` (80), `robots.txt`, domenii pe care GitHub nu le accesează |
| `local` | runner-ul de pe Mac: pauze (6–12 s), timp de așteptare pentru verificări, `canal: "chrome"` ca să folosească Google Chrome-ul instalat |
| `surse` | `zona`: o zonă sau `auto` (tot orașul); `unde`: `github` sau `local`; `pagini`: maximum de pagini; `filtru_cuvinte`; `activ` |
| `ai_activ`, `mesaj_propus` | AI pentru notă (opțional); ciornă de mesaj (oprită) |

## Testare

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest -q                                   # toate testele, fără rețea
python -m chirii --dry-run --doar storia              # rulare reală, fără Telegram
python -m chirii --local --dry-run --doar olx         # pe Mac: doar OLX, fără Telegram
python -m chirii --verifica tests/fixtures            # ce extrag parserele din pagini salvate
```

## Parsere

Câte un fișier pe site în `chirii/parsers/`. Ordinea strategiilor: date structurate
(Storia `__NEXT_DATA__`, OLX `__PRERENDERED_STATE__`), JSON-LD, apoi carduri HTML
(`AD_HREF` + containerul cu preț). Dacă `AD_HREF` nu mai găsește nimic, parserul folosește
detecția automată și te avertizează în rezumat. Formatul linkurilor e verificat pe site-urile
reale pentru Blitz, Titania, Estimob, Imoradar24, Lajumate și OLX. Când un site ajunge la
0 anunțuri, pagina se salvează în artefactul `debug-html` al rulării de pe GitHub.

## Structura

```
chirii/
  main.py        orchestrare și linia de comandă (--local pentru Mac)
  config.py      încărcarea și validarea config.json
  http.py        descărcare politicoasă pe GitHub: robots.txt, pauze, oprire la captcha
  browser.py     descărcare prin browser pe Mac; verificările le rezolvi tu
  parsers/       câte un parser pe site + baza comună (inclusiv „pagina următoare”)
  extract.py     preț (cu context), camere, mp, etaj, parcare, proprietar/agenție, date
  scoring.py     filtre, zone, scor 0-100
  dedup.py       același apartament pe mai multe site-uri
  state.py       state.json / state_local.json: istoric de prețuri, ce s-a trimis
  report.py      alertele și rezumatul
local/           instaleaza.sh, ruleaza.sh, programeaza.sh, env.exemplu
tests/           pytest
```
