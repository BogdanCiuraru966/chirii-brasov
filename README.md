# Chirii Brasov - alerte Telegram

## Setup
1. Telegram: @BotFather -> /newbot -> copiezi TOKEN. Scrii botului ceva, apoi deschizi
   https://api.telegram.org/bot<TOKEN>/getUpdates si iei chat id.
2. GitHub: repo public nou, incarci toate fisierele (inclusiv .github/workflows/chirii.yml).
3. Settings > Secrets and variables > Actions > New secret:
   TG_TOKEN, TG_CHAT_ID, (optional) ANTHROPIC_API_KEY
4. Actions > chirii > Run workflow. Verifici Telegram.

## Pret ajustabil
Editezi config.json: price_alert_max (tinta) si price_negotiable_max (plafon negociere).
Tipuri: "2-camere", "garsoniera", "studio". Zone: "avantgarden", "tractorul".

## Surse
Lista "surse" din config.json. Adaugi/stergi linii fara sa atingi codul.

## Nu trimite mesaje automat
Scriptul doar propune mesajul; il trimiti tu.
