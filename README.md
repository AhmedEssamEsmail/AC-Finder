# AC-Finder

Telegram bot that tracks air-conditioner prices on Amazon.eg and alerts you when they drop.

## How it works

- `.github/workflows/main.yml` runs `check.py` every time it is triggered (an external cron at cron-job.org fires `workflow_dispatch` every ~5 minutes).
- Each run checks **one** search query from `config.json`, rotating through them — earlier queries in the list are checked more often (priority order), using browser impersonation (`curl_cffi`) to scrape Amazon.eg search results.
- Every matching product (ASIN) is tracked in `seen.json`; prices are appended to `history.csv`.
- You get a Telegram "Price Update" message when a product is first seen, or when its price drops by at least `min_drop_pct`% **and** `min_drop_egp` EGP below the reference price.
- State files (`config.json`, `seen.json`, `state.json`, `history.csv`) are committed back to the repo after each run, so history survives between runs.

## Setup

Repository secrets (Settings → Secrets → Actions):

- `TG_TOKEN` — Telegram bot token from [@BotFather](https://t.me/BotFather)
- `TG_CHAT` — your Telegram chat ID

## Telegram commands

```
/add keyword | max price | must-contain | exclude1,exclude2
/list
/remove N
/setprice N price
/pause N
/resume N
/mindrop PCT EGP
/history ASIN
```

Example: `/add تكييف 2.25 | 28000 | 2.25 | مستعمل,قطع غيار`

- Price alerts only fire when **both** the percent and EGP thresholds are met (change with `/mindrop`).
- `/history B0XXXXXXXX` shows the last 10 recorded prices for a product (times in UTC).
