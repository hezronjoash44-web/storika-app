# Storika

Storika is a pay-to-read story platform for Tanzanian writers and readers. Readers
buy a story with mobile money, the story unlocks for the mobile number they paid
with, and there is no reader account to create. A separate back office lets the
team publish stories and reconcile payments.

Built with Flask, SQLite (PostgreSQL-ready) and vanilla CSS/JS.

---

## What is included

**Reader site**

- Catalogue with search and type filters (Single, Parts, Series).
- Story pages with synopsis, cover, free-episode rules and locked episode/part lists.
- Mobile money checkout (network + number only) with USSD push and live status polling.
- Three access models:
  - **Single** — one payment unlocks the whole story.
  - **Parts** — one payment unlocks every part (nothing is free).
  - **Series** — the first two episodes are free; one payment unlocks every
    remaining episode in every season.
- Access is tied to the phone number, remembered with a signed cookie.
- **My Stories** restores a library by entering the same number on any device.
- Reading progress per number and story, with a “Continue reading” link.
- “New” badge that expires automatically 7 days after publishing.
- Reader text size and light/dark mode, remembered on the device.
- Responsive layouts with dedicated mobile chrome (bottom navigation, bottom-sheet
  checkout, sticky buy bar) and a desktop layout.
- Copy protection on the reader: selection/copy/right-click are disabled, the
  text carries a faint phone-number watermark, and print output is blocked.
- PWA manifest and service worker that caches only public static assets.

**Admin back office**

- Username/password login with CSRF protection and rate limiting.
- Dashboard: collected revenue, buyers, pending payments, filtered by period and
  custom dates; income per story and recent payments.
- Story management: create/edit, cover upload, publish/unpublish, delete rules.
- Paste the whole story while adding it; parts/episodes can be split with a
  `---` line and named with `## Title` headings. The paste box grows to fit the
  whole text and has a full-screen editor with its own save buttons.
- Season and episode/part management with ordering, free-episode recalculation
  and a built-in text editor.
- Buyers & payments: search, filters, date range, CSV export, access status.
- Revenue by story: money collected per story with buyer counts, date filters
  and CSV export.
- Manual **Grant Access** with a required, logged note.
- “Check status” for a pending payment (queries the provider and applies the result).

---

## Quick start

Requires Python 3.11+.

```powershell
cd C:\Users\user\storika
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python seed.py
python app.py
```

Open <http://127.0.0.1:5000>.

The demo seed creates:

- 6 stories (one is a draft), covers and sample payments.
- A demo reader number: **0712 345 678** (already owns a few stories).
- An admin account: **admin** / **storika123**.

`python seed.py --reset` wipes the database and recreates the demo content. Never
run it against production.

Payments run through the built-in **mock provider** by default. It behaves like a
real USSD push, succeeds after a short delay, and treats numbers ending in `0000`
as declined, so the failure state can be tested end to end.

---

## Configuration

All settings come from environment variables. Defaults are for local development
only.

| Variable | Default | Purpose |
| --- | --- | --- |
| `SECRET_KEY` | `dev-only-secret-change-me` | Signs the reader cookie and admin session. **Set this in production.** |
| `DATABASE_URL` | `sqlite:///storika.db` | SQLAlchemy URL. `postgres://` is normalised to `postgresql://`. |
| `PAYMENT_PROVIDER` | `mock` | `mock` or `clickpesa`. |
| `MOCK_PAYMENT_DELAY` | `5` | Seconds before a mock payment succeeds. Use `0` in tests. |
| `MOCK_WEBHOOK_SECRET` | `mock-webhook-secret` | Checksum secret for mock webhooks. |
| `CLICKPESA_BASE_URL` | `https://api.clickpesa.com` | ClickPesa API base URL (use the sandbox URL for staging). |
| `CLICKPESA_CLIENT_ID` | empty | Merchant client ID. |
| `CLICKPESA_API_KEY` | empty | Merchant API key. |
| `CLICKPESA_CHECKSUM_SECRET` | empty | Checksum Security secret from the ClickPesa dashboard. Signs API request bodies and verifies webhook checksums. |
| `CLICKPESA_CHECKSUM_HEADER` | `X-ClickPesa-Checksum` | Legacy webhook header fallback for raw-body HMAC signatures. |
| `CLICKPESA_CURRENCY` | `TZS` | Payment currency. |
| `CLICKPESA_NETWORKS` | `M-Pesa,Mixx by Yas,Airtel Money,HaloPesa` | Networks shown in checkout, in order. |
| `CLICKPESA_STATUS_PATH` | `/third-parties/payments/{reference}` | Status endpoint path. |
| `CSRF_ENABLED` | `true` | Disable only in automated tests. |
| `AUTO_CREATE_DB` | `true` | Create tables on first request; turn off when using migrations. |
| `PAYMENT_EXPIRY_MINUTES` | `30` | Pending payments older than this are treated as expired. |
| `MAX_ACTIVE_PENDING_PAYMENTS` | `3` | Per-number limit on simultaneous pending payments. |
| `SALES_OPEN` | `true` | Set to `0` to close checkout and show a short “coming soon” notice instead of Buy buttons. |
| `SESSION_COOKIE_SECURE` | on when deployed | Send admin session cookies over HTTPS only. |
| `PORT` | `5000` | Port used by `python app.py`. |

PowerShell example:

```powershell
$env:SECRET_KEY = "a-long-random-string"
$env:PAYMENT_PROVIDER = "clickpesa"
$env:CLICKPESA_CLIENT_ID = "..."
$env:CLICKPESA_API_KEY = "..."
$env:CLICKPESA_CHECKSUM_SECRET = "..."
python app.py
```

---

## ClickPesa integration

The provider is isolated in `payments/clickpesa.py`. Everything else talks to
`payments/service.py`, so the mock and real provider share the same flow:

1. `POST /api/payments/start` creates a payment with a unique alphanumeric
   `orderReference` (for example `STK202612121920...`).
2. The provider authenticates, then sends a USSD push to the reader’s number.
3. The browser polls `GET /api/payments/<reference>`; the server refreshes the
   provider status (with caching/backoff) and returns `pending`, `successful`,
   `failed` or `expired`.
4. On success an `Access` row is written exactly once. Duplicate callbacks and
   repeated status polls are idempotent.
5. The webhook endpoint `POST /webhooks/clickpesa` verifies an HMAC-SHA256
   checksum of the raw body, then validates the order reference, amount and phone
   number before applying the outcome.

Configure the webhook URL in the ClickPesa dashboard as:

```
https://your-domain.example/webhooks/clickpesa
```

**Important:** the endpoint paths and payload key names in `payments/clickpesa.py`
are best-effort and deliberately tolerant (they accept several common key names).
Confirm them against your ClickPesa sandbox documentation and merchant dashboard
before going live. The checksum header and secret must match exactly.

Mixx by Yas (formerly Tigo Pesa) uses the ClickPesa network code `TIGO`; the
checkout shows its current name and logo, and old “Tigo Pesa” payment records are
displayed as Mixx by Yas in the admin.

---

## Tests

```powershell
python -m unittest discover -s tests -v
```

The suite covers the catalogue, draft hiding, locked-text gating, phone
normalisation, mock payment success, duplicate-payment protection, webhook
idempotency and amount validation, My Stories by number, reading progress,
admin authentication, story creation/publishing, manual grants and CSV export.
Tests use a temporary SQLite database, the mock provider and CSRF disabled.

---

## Deploying to Render (free plan)

Storika runs on Render as a Python web service. The hosted filesystem is
ephemeral, so the app uses Postgres and stores uploaded cover images in the
database. The repository ships everything Render needs: `render.yaml`,
`Procfile` and `requirements.txt` (Gunicorn).

1. **Create the database.** Use Neon or Supabase and copy the **pooled**
   connection string (`...?sslmode=require`). Keep the database in the same
   region as the service (`virginia` in `render.yaml`) to avoid slow pages.
2. **Create tables, the admin and optional demo stories** from this folder:
   ```powershell
   $env:DATABASE_URL = "postgresql://...?...sslmode=require"
   python tools/bootstrap_db.py --username admin --seed
   ```
   Use a password of at least 10 characters. Keep this value for `/admin/login`.
3. **Create the service.** In Render, **New → Blueprint**, connect the GitHub
   repository containing this project, and apply `render.yaml`. It creates a
   free web service named `storika` that builds with
   `pip install -r requirements.txt` and starts
   `gunicorn app:app --bind 0.0.0.0:$PORT`.
4. **Set environment variables** (Render → service → Environment):
   - `DATABASE_URL` — the pooled Postgres connection string
   - `SECRET_KEY` — output of `python -c "import secrets;print(secrets.token_hex(32))"`
   - `SALES_OPEN=0` while checkout is closed
   - For real sales later: `PAYMENT_PROVIDER=clickpesa` plus
     `CLICKPESA_CLIENT_ID`, `CLICKPESA_API_KEY`, `CLICKPESA_CHECKSUM_SECRET`
5. **Add the custom domain** (Render → service → Settings → Custom Domains):
   add `storika.co.tz`; Render also adds `www` and redirects it to the apex.
   At the DNS provider:
   - `A` record for `@` → `216.24.57.1`
   - `CNAME` record for `www` → `storika.onrender.com`
   - Remove any `AAAA` records for the domain.
   Then click **Verify** in Render. TLS is issued automatically.
6. **ClickPesa callback URL:** `https://storika.co.tz/webhooks/clickpesa`.

Notes:

- Free Render services spin down after ~15 minutes idle and take about a minute
  to wake. That is fine while `SALES_OPEN=0`, but ClickPesa webhook deliveries
  can time out on a sleeping instance. Move to the Starter plan ($7/month)
  before enabling real sales.
- Deploys are automatic: a push to `main` triggers a new build.
- `MOCK` payments are blocked on Render by default so a misconfigured deploy can
  never unlock paid stories for free. For a private demo only, set
  `ALLOW_MOCK_PAYMENTS=1` and `PAYMENT_PROVIDER=mock`.
- The site was previously served from Vercel Hobby; `vercel.json` and
  `.vercelignore` remain for reference but are not used on Render. Vercel Hobby
  does not allow commercial projects, which is why the site moved.

---

## Project layout

```
app.py                  App factory, filters, security headers, CLI commands
config.py               Environment-driven configuration
models.py               Story, Season, Unit, Payment, Access, ReadingProgress, Admin
utils.py                Phone handling, reader cookie, rate limits, access helpers
blueprints/public.py    Catalogue, story page, reader gate, My Stories, progress API
blueprints/payments.py  Payment start/status API and ClickPesa webhook
blueprints/admin.py     Admin login, dashboard, CRUD, buyers, CSV, manual grants
payments/               Provider abstraction, mock provider, ClickPesa provider
templates/              Public and admin Jinja templates
static/css/app.css      Full responsive design system
static/js/              Search/season tabs, checkout, reader preferences
seed.py                 Demo data and generated covers
tools/make_covers.py    Flat demo covers and PWA icons (Pillow)
tests/test_app.py       unittest suite
```

Useful CLI commands:

```powershell
flask --app app init-db
flask --app app create-admin
flask --app app seed-demo
```

`create-admin` prompts for a username and password and resets the password if the
account already exists.

---

## Production notes

- Set a strong `SECRET_KEY` and a real `DATABASE_URL` (PostgreSQL recommended).
- Run behind HTTPS. The app sets HSTS on secure requests and a strict CSP.
- Serve with a WSGI server, for example:
  - Linux: `gunicorn -w 3 -b 0.0.0.0:8000 app:app`
  - Windows: `waitress-serve --listen=0.0.0.0:8000 app:app`
- Put Nginx or another reverse proxy in front for TLS and static file caching.
- Cover images are stored in the database and served from `/covers/<file>`, so no
  persistent disk is needed. Covers bundled under `static/uploads/` are served
  as static files.
- Set `AUTO_CREATE_DB=false` if you manage schema changes with migrations.
- In the ClickPesa dashboard, set the application webhook for `PAYMENT RECEIVED`
  and `PAYMENT FAILED` to `https://storika.co.tz/webhooks/clickpesa`, turn on
  Checksum Security, and keep `CLICKPESA_CHECKSUM_SECRET` secret. Creating the API
  key requires ClickPesa KYC approval.
- Back up the database: payment and access records are the source of truth for
  reader libraries.
- Reader access is keyed to the phone number. If a reader changes number, an admin
  can grant access manually with a note; the log records who did it and why.
