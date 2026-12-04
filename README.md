# drop-bot

Controlla ogni 10 minuti i capi e le marche in `config.json` e ti scrive su Telegram quando:

- 🔥 un capo in lista **torna disponibile** nella tua taglia
- 💸 il suo **prezzo scende**, o 🎯 va sotto il tuo `prezzo_max`
- 🆕 una marca pubblica **prodotti nuovi** disponibili in M o L
- 🏷️ un prodotto va **in sconto** (e 🚨 quando partono i **saldi** su tutto il sito)

Marche già configurate: **Scuffers, Nude Project, Cold Culture, 8RB4, 5MC2, Eme Studios** (novità e saldi su tutto il sito). Capi singoli: link di qualsiasi negozio Shopify, di **Eme Studios** (`emestudios.com/it/it/product/...`) e di **Zara** (link della pagina prodotto). Zara potrebbe bloccare i server di GitHub: in quel caso ricevi un ⚠️.

## Aggiungere capi o marche
Modifica `config.json` direttamente su GitHub (icona della matita):

```json
{ "url": "https://scuffers.com/products/NOME-PRODOTTO", "taglie": ["M", "L"], "prezzo_max": 60 }
```
- `taglie`: se lo togli valgono quelle generali (`"taglie": ["M", "L"]` in cima al file)
- `prezzo_max`: `null` se non ti interessa

Per una marca Shopify: `{ "nome": "...", "sito": "https://..." }` (funziona se `https://sito/products.json` mostra del testo con "products").

## Segreti necessari
Settings → Secrets and variables → Actions: `TELEGRAM_TOKEN` (token di BotFather) e `TELEGRAM_CHAT_ID`. Facoltativo: `CERVELLO_KEY` per copiare gli avvisi nella dashboard Cervello (chiave nell'email "Cervello – chiave per i bot").

## Note
- GitHub a volte ritarda i controlli programmati di 5-15 minuti. Per precisione al minuto, fai chiamare il workflow da cron-job.org (`workflow_dispatch`).
- Se un sito non risponde per 6 controlli di fila ricevi un ⚠️ e poi il bot riprova da solo.
