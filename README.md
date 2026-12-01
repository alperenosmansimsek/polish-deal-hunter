# Polish Deal Hunter

Scans ~230 Polish e-commerce sites against your filters (product, brand, gender, size, colour, price).
It **only sends products it has not sent before**. It runs on your own computer (3 times a day, `schedule`) and on GitHub Actions (3 times a day).
It is managed from Telegram with /new: the bot asks the questions, opens a separate topic in the group for each subscription, and GitHub Actions scans 3 times a day and posts the products to that topic.

## Installation

```powershell
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m playwright install chromium   # only needed if Google Chrome is not installed
```

## Usage

```powershell
# 1) Create a new bot (subscription): the same 6-question wizard as in Telegram
.venv\Scripts\python -m dealhunter new

#    or with a single command:
.venv\Scripts\python -m dealhunter add kurtka --brands "The North Face, Helly Hansen, Columbia" --genders "meskie, unisex" --sizes "M, L" --colors all --price 900

# 2) Scan now (use --dry-run first to see results without saving anything)
.venv\Scripts\python -m dealhunter run --dry-run
.venv\Scripts\python -m dealhunter run

# 3) Run continuously: every day at 08:00, 14:00, 20:00
.venv\Scripts\python -m dealhunter schedule --now
```

Other commands:

| Command | What it does |
|---|---|
| `list` | subscriptions and how many products each has sent |
| `pause ID` / `resume ID` / `delete ID` | pause / resume / delete a subscription |
| `reset-seen ID` | clear the "sent" history (everything is sent again) |
| `sites [--failed]` | which sites work, in which mode (http/browser), last error |
| `discover [--domain X] [--force]` | find each site's search URL automatically (done on its own during the first scan) |
| `test-site DOMAIN QUERY` | try a single site and show the products it returns |
| `browser-login DOMAIN` | opens a visible Chrome so you can pass the CAPTCHA once by hand; the cookies stay in the profile |

## How it works

1. **Site selection**: the sites in `dealhunter/sites.yaml` are split into categories (sport, fashion, electronics, home, beauty, books_hobby, kids, grocery, marketplace). The relevant groups are picked from the keyword. For example `kurtka` scans sport + fashion + marketplace. Single-brand stores (thenorthface.pl, columbiasportswear.pl…) are only scanned when that brand is requested.
2. **Search URL**: if `sites.yaml` has a `search:` entry, that is used. Otherwise it is discovered automatically (schema.org SearchAction, the site's search form, common patterns) and stored in the database. If a discovered URL fails 3 times in a row, it is searched for again.
3. **Fetching pages**:
   - First a request is made with `curl_cffi` using real Chrome's TLS/HTTP2 fingerprint. It is fast and gets through on most sites.
   - If that is blocked, or the products are loaded with JavaScript, the installed Google Chrome is opened through Playwright (persistent profile, off-screen window). Cloudflare/Turnstile checks are passed here.
   - The mode each site works in is remembered.
4. **Product extraction** (no site-specific code):
   - JSON-LD (schema.org Product/ItemList)
   - JSON state embedded in the page (Next.js/Nuxt/Redux)
   - A generic "product card" algorithm: price → repeating card under the same parent → title, link, image, old price
   - "Lowest price in the last 30 days" (Omnibus), shipping, instalment and "-100 zł" badges are filtered out.
5. **Filtering and normalisation** (`normalize.py`):
   - Product type matching (kurtka → kurtk*, parka, softshell…)
   - Brand aliases (TNF = The North Face)
   - Gender (męska/damska/unisex/dziecięca)
   - Colour (czarny/czarna/black/siyah → black)
   - Size (XXL=2XL, 43 ↔ 43 1/3)
   - Price range
   - If a product detail is unknown (no colour or gender given), the product is not filtered out.
6. **Size check**: if the listing page has no size information, the product page is opened and the in-stock sizes are read (JSON-LD variants or the size picker). The result is cached for 10 hours. If it cannot be verified, the product is sent with a "size could not be verified" note (turn this off with `SIZE_UNKNOWN_POLICY=skip`).
7. **No repeats**: every product that is sent is written to the `seen` table with its URL (tracking parameters stripped) and a site+title+price key. The same product is never sent again in a later scan. Optionally, with `NOTIFY_PRICE_DROPS=true`, a product that was already sent is sent again if it gets 10%+ cheaper.
8. **First scan**: a new subscription can find hundreds or even thousands of matches on its first scan. To avoid flooding Telegram, the best 40 are sent (size-verified first, then the biggest discount) and the rest are recorded as "seen". After that only newly listed items arrive.

## Settings

All of them can be changed with environment variables (`DEALHUNTER_<NAME>`, full list in `dealhunter/config.py`):

| Variable | Default | |
|---|---|---|
| `DEALHUNTER_RUN_TIMES` | `08:00,14:00,20:00` | scan times |
| `DEALHUNTER_HTTP_WORKERS` | `12` | sites in parallel |
| `DEALHUNTER_PER_DOMAIN_DELAY` | `1.5` | seconds between requests to the same site |
| `DEALHUNTER_BROWSER_ENABLED` | `true` | Chrome fallback |
| `DEALHUNTER_BROWSER_HEADLESS` | `false` | headless gets stuck on Cloudflare; the window opens off-screen |
| `DEALHUNTER_SIZE_UNKNOWN_POLICY` | `send` | `send` / `skip` |
| `DEALHUNTER_NOTIFY_PRICE_DROPS` | `false` | resend items that got cheaper |
| `DEALHUNTER_SEARCH_PER_BRAND` | `true` | a separate search for each brand ("kurtka columbia") |
| `DEALHUNTER_FIRST_RUN_MAX` | `40` | on a new subscription's first scan, send the best N products and count the rest as "seen" (`0` = send all) |
| `DEALHUNTER_MAX_DEALS_PER_RUN` | `60` | on later scans, send at most N messages at once; the rest arrive on the next scan |
| `DEALHUNTER_RETRY_DISCOVERY_DAYS` | `7` | a site whose search URL could not be found is not retried for N days (the `discover` command does not wait for this) |

### Adding a search URL to a site by hand

If automatic discovery cannot handle a site, add a `search:` line to `dealhunter/sites.yaml`. `{q}` is replaced by the search term. If the men's and women's listings are on separate pages, give them as a list:

```yaml
  - {domain: answear.com, cats: [fashion, sport], search: ["https://answear.com/k/on?q={q}", "https://answear.com/k/ona?q={q}"]}
  - {domain: zara.com/pl, cats: [fashion], brand: "Zara", search: "https://www.zara.com/pl/pl/search?searchTerm={q}", mode: browser}
```

`mode: browser` opens the site directly in Chrome. `enabled: false` turns the site off completely.

## Telegram + GitHub setup

This is how it is used:
1. In the **General** topic of the Telegram group you write `/new` to the bot.
2. The bot asks its questions one by one: product → brand → gender → size → colour → price → confirmation.
3. When you answer "yes", a **new topic (channel)** is opened in the group, for example `Kurtka | The North Face, Columbia | M, L | 900 PLN`, and "🎯 Filters saved!" is posted there.
4. The filters are saved to the GitHub repo as `subscriptions/*.json` and the first scan starts right away.
5. From then on GitHub Actions scans every site every day at 08:23, 14:23 and 20:23 (Warsaw, winter time). If GitHub skips a run, the Worker starts the scan itself ~1.5 hours later. Newly found products are posted to that topic with their links. The same product never arrives twice.

```
Telegram ──/new, answers──▶ Cloudflare Worker (chat bot, 24/7)
                                 │ opens a topic, writes subscriptions/*.json, triggers the scan
                                 ▼
                             GitHub repo ──▶ GitHub Actions (3 times a day + on demand)
                                                 │ scans the sites
Telegram topic ◀───── product messages ──────────┘
```

Commands inside a topic: `/tara` (scan now), `/filtre` (show filters), `/durdur` (pause), `/devam` (resume), `/sil` (delete). Commands that work anywhere: `/liste` (list), `/iptal` (cancel).

### 1) Telegram

1. @BotFather → `/newbot` → get the token. In the same place: `/setprivacy` → choose your bot → **Disable**. This is needed so the bot can read the answers in the group.
2. Turn on **Topics** in the group settings.
3. Add the bot to the group and make it an **admin** with the **Manage Topics** permission.

### 2) GitHub

1. Push this folder as a new **public** repo (`main` branch).
2. Repo → Settings → Secrets and variables → Actions → **New repository secret**: `TELEGRAM_BOT_TOKEN` = the bot token.
3. Repo → Settings → Actions → General → Workflow permissions: **Read and write permissions**.
4. Create a token for the Worker: GitHub → Settings → Developer settings → Fine-grained tokens. Select only this repo. Permissions: **Contents: Read and write**, **Actions: Read and write**.

### 3) Cloudflare Worker (free)

```powershell
cd worker
npm install
npx wrangler login
npx wrangler kv namespace create STATE        # put the printed id in place of KV_NAMESPACE_ID in wrangler.toml
# in wrangler.toml set GITHUB_REPO = "user/repo"
npx wrangler secret put BOT_TOKEN
npx wrangler secret put GITHUB_TOKEN          # the fine-grained token from step 2
npx wrangler secret put WEBHOOK_SECRET        # a long random string
npx wrangler deploy                           # prints the https://dealhunter-bot.<account>.workers.dev URL

$env:BOT_TOKEN="..."; $env:WEBHOOK_SECRET="..."; $env:WORKER_URL="https://dealhunter-bot.<account>.workers.dev"
node set-webhook.mjs                          # tells Telegram the Worker URL and sets up the command menu
```

Write `/new` in the group; if the bot answers, setup is done. To use the bot only in your own group, put the group id (`-100...`) in `ALLOWED_CHAT_IDS` in `wrangler.toml` and redeploy with `npx wrangler deploy`.

### Good to know

- **State storage**: the "sent" history is written as a single file (`dealhunter.db`) to the repo's `state` branch after every scan. Deleting that branch resets the history.
- **The repo is public**: subscription files and the `state` branch are visible to everyone. Tokens are not; they live in GitHub Secrets and Cloudflare.
- **60-day rule**: GitHub disables scheduled runs in public repos that get no commits for 60 days. The bot commits on every `/new`, `/durdur` or `/sil`. If you change nothing for a long time, you may need to click **Enable workflow** in the Actions tab.
- **GitHub server IPs**: some sites (especially bot-protected ones) block data-centre IPs more often than your home computer. You can see which sites worked in each run's logs (Actions → run → "Scan and send to Telegram").
- **Two scans at once**: they don't run in parallel, they queue. If many `/new` and `/tara` requests arrive in a short time, some on-demand scans may be merged. A skipped subscription runs on the next scheduled scan.
- The Worker's answer checks use `worker/src/vocab.json`. That file is generated from `normalize.py`. If you change the colour or gender vocabulary, run `python -m dealhunter export-vocab`.

### Wiring it up with your own code (optional)

If you don't want to use the Worker, the same pieces exist in Python: `dealhunter.wizard.Wizard` (question-and-answer flow) and `dealhunter.telegram.TelegramNotifier` (sending, `sub.chat_ref = "chat_id:topic_id"`).

## Running in the background on Windows

If you don't want to leave the `schedule` command open, you can add a one-off `run` command to Task Scheduler for 3 times of day:

```powershell
$bat = "$PWD\dealhunter.bat"
foreach ($t in "08:00","14:00","20:00") {
  schtasks /Create /SC DAILY /ST $t /TN "DealHunter $($t.Replace(':',''))" /TR "`"$bat`" run" /F
}
```

`dealhunter.bat` switches to its own folder and uses the Python inside the venv; every command works through it too, e.g. `dealhunter.bat run`, `dealhunter.bat list`.

## Tests

```powershell
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

Worker tests: `cd worker && npm test`
