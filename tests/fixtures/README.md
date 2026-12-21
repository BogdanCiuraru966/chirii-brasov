# Pagini salvate pentru teste

Pune aici pagini reale, câte două pentru fiecare site:

- `<site>_lista.html`: pagina de rezultate (URL-ul din `config.json`)
- `<site>_anunt.html`: pagina unui anunț oarecare de pe acel site

`<site>` e numele sursei din config: `storia`, `imoradar24`, `romimo`, `publi24`,
`rentola`, `blitz`, `ascendent`, `titania`, `estimob`, `decent`.

## Cum le salvezi

1. În Chrome, deschide `view-source:` urmat de URL, de exemplu
   `view-source:https://www.storia.ro/ro/rezultate/inchiriere/apartament/brasov/brasov/tractorul`.
2. Apasă Ctrl+S și salvează cu numele de mai sus.

Așa obții HTML-ul trimis de server, adică exact ce primește și scriptul. Pagina
salvată normal (fără `view-source:`) conține modificările făcute de JavaScript și poate
induce în eroare.

## Ce se întâmplă cu ele

- `python -m pytest` rulează automat `test_lista_reala` și `test_anunt_real` pentru
  fiecare fișier găsit aici.
- `python -m chirii --verifica tests/fixtures` arată ce extrage fiecare parser.
- `python -m chirii --offline tests/fixtures --dry-run` rulează tot lanțul pe ele.

Paginile pot conține numere de telefon din anunțuri. Dacă repo-ul e public, nu le
comite; ține-le doar local.
