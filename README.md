<p align="center">
  <img src="static/icons/icon-192x192.png" alt="ExpenseFlow Logo" width="72" height="72" style="border-radius: 16px;">
</p>

<h1 align="center">ExpenseFlow</h1>

<p align="center">
  <strong>Full-stack personal expense tracker and multi-format bank statement importer built with Flask, SQLAlchemy, and Alembic.</strong><br>
  Exact integer-paise math · SQLite &amp; PostgreSQL 16 parity · Hardened CSV/Excel/PDF import · Budgeting &amp; analytics · Installable PWA
</p>

<p align="center">
  <a href="https://github.com/M3hul-raj/expense-flow/actions/workflows/ci.yml">
    <img src="https://github.com/M3hul-raj/expense-flow/actions/workflows/ci.yml/badge.svg" alt="CI Status">
  </a>
</p>

<p align="center">
  <a href="https://m3hulraj.pythonanywhere.com"><strong>Live Demo</strong></a> &nbsp;·&nbsp;
  <a href="#features"><strong>Features</strong></a> &nbsp;·&nbsp;
  <a href="#screenshots"><strong>Screenshots</strong></a> &nbsp;·&nbsp;
  <a href="#tech-stack"><strong>Tech Stack</strong></a> &nbsp;·&nbsp;
  <a href="#setup"><strong>Setup</strong></a> &nbsp;·&nbsp;
  <a href="#known-limitations"><strong>Known Limitations</strong></a> &nbsp;·&nbsp;
  <a href="DEVELOPER_GUIDE.md"><strong>Developer Guide</strong></a>
</p>

<p align="center">
  <img src="static/screenshots/dashboard.png" width="840" alt="ExpenseFlow dark-mode dashboard showing summary cards, monthly budget progress bar, Spending by Category donut chart, and 6-month Monthly Spending Trend chart">
</p>

---

## Overview

ExpenseFlow is an expenses-only personal finance web app designed around accurate money handling and reliable bank statement imports. Monetary amounts are parsed with Python `Decimal` (`ROUND_HALF_UP`) and stored as 64-bit `BigInteger` paise, backed by versioned Alembic migrations tested against both SQLite and PostgreSQL 16.

To avoid manual entry, uploaded `.csv`, `.xlsx`, `.xls`, and digital `.pdf` statements are parsed strictly in memory inside a timeout-bounded worker process, checked against running balances, deduplicated with occurrence-aware SHA-256 fingerprints, and committed atomically after user review. For architecture notes, see [DEVELOPER_GUIDE.md](DEVELOPER_GUIDE.md).

---

## Features

### Multi-Format Bank Statement Import (`/imports`)
- **In-memory hardened parsing** — Supports `.csv`, `.xlsx`, `.xls`, and digital text `.pdf` statements (with optional password unlock in server RAM via `msoffcrypto-tool` and `pdfplumber`). Enforces `2 MB` file size, `2,000` row, `25` PDF page, `10 MB` `.xlsx` zip-decompression (`64` entries), `defusedxml` safe XML (`openpyxl.DEFUSEDXML`), and per-page PDF complexity caps inside an isolated `15s` timeout-bounded child process.
- **Format detection & presets** — `Auto-Detect` covering tested **SBI / YONO SBI** (`.xlsx`, `.csv`) and **Union Bank / Union Ease** (digital `.pdf`) formats, plus presets (`Indian Bank Standard`, `Indian Bank Alt`, `Signed Amount`) and `Custom Column Mapping`. Includes a downloadable synthetic fixture at [`static/samples/synthetic_indian_bank_statement.csv`](static/samples/synthetic_indian_bank_statement.csv).
- **Reconciliation & deduplication** — Verifies running balances (`Prev Balance + Credit - Debit == Balance`), uses occurrence-aware SHA-256 fingerprints so identical same-day transactions are preserved while re-uploads stay idempotent, flags likely duplicates of manual entries (`±1` day, exact paise), skips credits explicitly, and reports invalid rows with reasons.
- **Deterministic keyword rules** — User-scoped longest-match `"Always apply"` rules map narrations to categories (falling back to `Uncategorised`); no ML or external APIs.
- **Atomic lifecycle & retention** — Single-transaction Confirm, Undo, Discard, and `"Delete All My Imported Data"` controls guarded by conditional status transitions, plus `24h` staged-batch TTL cleanup (lazy purge on upload and [`scripts/cleanup_staged_imports.py`](scripts/cleanup_staged_imports.py)).

### Expense Management & Budgeting
- **CRUD with server-side validation** — Add, edit, and delete expenses with quick-add presets, category/payment-method whitelists, `Decimal` paise parsing, and future-date blocking.
- **Transactions view (`/view`)** — Client-side search, sorting, pagination, and simultaneous filtering by category, month, payment method, date range, and amount range, plus a random savings tip.
- **Monthly & recurring budgets** — Set a budget for any month/year or save a recurring default (`DEFAULT_BUDGET_PAISE` = `₹2,000.00` when unset), with progress bars on Dashboard and Add Expense.
- **Dismissible budget alerts** — Warning banner at `90%+` usage and danger banner at `100%+` on the dashboard, persisted per browser session via `sessionStorage`.

### Analytics & Exports
- **Dashboard overview** — Summary cards (`Total Spent`, `This Month`, elapsed-days `Daily Average` using `max(1, today.day)`, `Top Category`), category donut chart, and 6-month spending trend line chart.
- **Analytics view (`/analytics`)** — Month selector, KPI cards (Daily Average here divides by total days in the selected month), month-over-month comparison banner, category breakdown chart and bars, 6-month Budget vs Actual grouped bar chart, daily spending bar chart, payment method breakdown, top 5 expenses table, and a **monthly spending calendar heatmap** scaled to the peak day.
- **PDF export (`/export/pdf`)** — In-memory ReportLab Platypus report with header banner, summary stats (`REMAINING` / `OVER BUDGET`), category breakdown table, paginated expense list (falls back to latest 50 all-time expenses when the selected month is empty), ASCII `Rs.` prefix for Base14 Helvetica compatibility, page numbers, and `Cache-Control: no-store`.
- **CSV export** — Formula-injection-safe (CWE-1236) client-side filtered CSV export in the Transactions toolbar, plus a direct server-side `/export/csv` download endpoint (not linked in the UI toolbar; sets `Cache-Control: no-store`).

### Auth, UI & PWA
- **Session authentication** — Registration, login, and logout using Werkzeug `scrypt` password hashing (`check_password_hash` remains backward-compatible with legacy `pbkdf2` hashes) and case-insensitive `lower(username)` / `lower(email)` uniqueness.
- **Profile management** — Update display name, username, email, password (with current-password re-authentication for email/password changes), and pick from 40 bundled avatars (16 raster PNGs + 24 SVGs).
- **Dark & light themes** — CSS variable theming respecting OS `prefers-color-scheme`, manual toggle, cross-tab `storage` sync, and BFCache `pageshow` sync; responsive Bootstrap 5.3 layout; auto-dismissing 4-second flash alerts; custom `404` and `500` pages.
- **Progressive Web App** — Installable manifest and Service Worker ([`static/sw.js`](static/sw.js), cache `expenseflow-v7`) using cache-first for static assets and `/offline`, and network-only for HTML pages so authenticated pages are never cached.

### Security, Database & Infrastructure
- **Application factory & blueprints** — `create_app()` supports `production`, `development`, and `testing` modes across 6 blueprints (`auth`, `expenses`, `budget`, `analytics`, `imports`, `main`).
- **CSRF & rate limiting** — Flask-WTF CSRF tokens on all POST forms; Flask-Limiter enforces `5` POST attempts / `15 min` per IP on `/login` and `10` uploads / `15 min` per authenticated user on `/imports` POST with styled `429` responses.
- **Dual-database migrations** — Alembic revisions (`0001_baseline`–`0008_multiformat_balance`) with SQLite batch mode, `CHECK`/`NOT NULL`/`ON DELETE CASCADE` constraints, per-connection SQLite `PRAGMA foreign_keys=ON`, composite `(user_id, date, id)` index with half-open `DATE` ranges, and `commit_session()` rollback hygiene.
- **Environment config & logging** — Fail-fast `EXPENSEFLOW_SECRET_KEY` (`32+` chars, non-default) in `production`; timestamped logs to `expenseflow.log` and stderr without logging passwords, emails, or narrations.
- **CI/CD** — GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs `pytest tests/ -v` across Python `3.10–3.13` (SQLite) and PostgreSQL 16 on every branch push and pull request to `main`.

---

## Screenshots

### Statement Import Staging Review
<p align="center">
  <img src="static/screenshots/import_review.png" width="840" alt="ExpenseFlow statement import staging review screen showing Running Balance Verified badge, deterministic keyword rules, manual duplicate warning, invalid row reason, and skipped credits">
</p>

### Additional Views

<details>
<summary><b>1. Dashboard — Light Mode</b></summary>
<img src="static/screenshots/dashboard_light.png" alt="ExpenseFlow light-mode dashboard with summary cards, monthly budget bar, category donut chart, and 6-month trend line">
</details>

<details>
<summary><b>2. Analytics &amp; Monthly Calendar Heatmap</b></summary>
<img src="static/screenshots/analytics.png" alt="ExpenseFlow Spending Analytics view for November 2026 with KPI cards, MoM trend banner, Category Breakdown, Budget vs Actual chart, Daily Spending bars, Payment Methods, Top 5 Expenses, and Spending Calendar heatmap">
</details>

<details>
<summary><b>3. Transactions &amp; Filters</b></summary>
<img src="static/screenshots/transactions.png" alt="ExpenseFlow Transactions page showing search and multi-filter controls, savings tip, PDF/CSV/Print actions, 15-row paginated table, and Filtered Total">
</details>

<details>
<summary><b>4. Add Expense</b></summary>
<img src="static/screenshots/add_expense.png" alt="ExpenseFlow Add New Expense page with Quick Add presets, validated form inputs, and live Budget Status sidebar">
</details>

<details>
<summary><b>5. Landing Page</b></summary>
<img src="static/screenshots/landing.png" alt="ExpenseFlow dark-mode landing page featuring hero preview cards, feature highlights, 3-step onboarding flow, and MIT License footer">
</details>

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| **Backend** | Python 3.10–3.13, Flask 3.1, Flask-SQLAlchemy, Gunicorn |
| **Database & Migrations** | SQLite & PostgreSQL 16 (`psycopg` v3), Alembic |
| **Statement Parsing** | `csv` (stdlib), `openpyxl`, `xlrd`, `pdfplumber`, `msoffcrypto-tool`, `cryptography`, `defusedxml` |
| **Security & Auth** | Flask-WTF (CSRF), Flask-Limiter, Werkzeug (`scrypt` password hashing) |
| **Dependencies** | `uv` universal lockfiles (`requirements*.in` / `requirements*.lock`), synced `requirements*.txt` |
| **Testing & CI** | `pytest`, GitHub Actions (Python 3.10–3.13 SQLite + PostgreSQL 16), stdlib HTTP smoke test |
| **Containers** | Docker & Docker Compose (`web` Gunicorn + `db` PostgreSQL 16) |
| **Frontend** | HTML5, CSS3, vanilla JavaScript, Jinja2, Bootstrap 5.3, Font Awesome 6.4, Chart.js 4.4, Inter (Google Fonts) |
| **PDF & Dates** | ReportLab (Platypus), `python-dateutil` (`relativedelta`) |
| **PWA** | Service Worker (`sw.js`), Web App Manifest |
| **Deployment** | PythonAnywhere (WSGI + [`deploy/pa_deploy.sh`](deploy/pa_deploy.sh)) |

---

## Known Limitations

- **In-memory rate limiting** — Flask-Limiter uses `storage_uri='memory://'` ([`extensions.py`](extensions.py)), so counters reset on restart and are tracked per worker process when running Gunicorn with `--workers 2`. Swap in a shared backend (e.g., Redis) for multi-worker or multi-instance enforcement.
- **`GET /logout`** — Signing out uses a `GET` link rather than a CSRF-protected `POST` form.
- **Client-side filtering & Python-side aggregation** — `/dashboard`, `/view`, and `/analytics` load a user's expenses into Python memory, and `/view` filters/paginates in the browser. Suitable for personal-ledger volumes, not large multi-tenant datasets.
- **Expenses only** — Credits/deposits in uploaded bank statements are detected and shown as skipped during review rather than tracked as income.
- **Subprocess parser boundary** — `parse_statement_file_isolated()` enforces a hard `15s` wall-clock timeout and releases parser memory when the child exits, but is not an OS sandbox (no cgroups/seccomp).

---

<h2 id="setup">Local Setup</h2>

### Prerequisites
- Python **3.10–3.13** (matches the CI matrix)

### Installation

```bash
# Clone the repository
git clone https://github.com/M3hul-raj/expense-flow.git
cd expense-flow

# Create and activate virtual environment
python -m venv venv

# Windows
.\venv\Scripts\activate

# macOS / Linux
source venv/bin/activate

# Install locked dependencies (add -r requirements-postgres.lock for PostgreSQL)
pip install -r requirements.lock

# Initialize / migrate the SQLite schema (creates instance/expenses.db)
alembic upgrade head

# Run the automated test suite
# (218 tests collected: 216 passed, 2 skipped on SQLite without PostgreSQL/psycopg)
pytest tests/ -v

# Run the development server (defaults EXPENSEFLOW_ENV to 'development' on 127.0.0.1:5000)
python app.py
```

Or run the Docker Compose stack (Flask/Gunicorn + PostgreSQL 16):

```bash
cp .env.example .env  # set local POSTGRES_* values
docker compose up --build -d
```

Open **http://127.0.0.1:5000/** in your browser.

### Environment Variables & App Modes

| Variable | Purpose | Requirement & Default |
|----------|---------|-----------------------|
| `EXPENSEFLOW_ENV` | Runtime mode: `production`, `development`, or `testing` | `create_app()` (and lazy `app` WSGI/Gunicorn entrypoint) defaults to `production`; `python app.py` defaults to `development` |
| `EXPENSEFLOW_SECRET_KEY` | Flask session signing key | **Required in `production`** (minimum 32 characters after stripping whitespace, non-default). `development` mode uses a built-in fallback |
| `EXPENSEFLOW_DATABASE_URI` | Optional SQLAlchemy database URI | Optional; defaults to `sqlite:///expenses.db` (`postgres://` and `postgresql://` normalize to `postgresql+psycopg://`) |
| `EXPENSEFLOW_TEST_DATABASE_URI` | Optional pytest database URI | Used by `pytest`; defaults to `sqlite:///:memory:` when unset |

Generate a production secret key with:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

---

## Deployment (PythonAnywhere)

1. Create an account at [PythonAnywhere](https://www.pythonanywhere.com/) and open a **Bash Console**:
   ```bash
   git clone https://github.com/M3hul-raj/expense-flow.git ExpenseFlow
   cd ExpenseFlow
   mkvirtualenv --python=/usr/bin/python3.10 myvenv
   pip install -r requirements.lock
   export EXPENSEFLOW_DATABASE_URI="sqlite:///$PWD/instance/expenses.db"
   alembic upgrade head
   ```
   - Repeat deploys on an existing DB: `bash deploy/pa_deploy.sh --upgrade-to <REVISION>` (add `--skip-tests` on CPU-constrained consoles after CI passes).
   - Optional daily scheduled task for `24h` unconfirmed batch cleanup: `cd ~/ExpenseFlow && python scripts/cleanup_staged_imports.py`
2. Generate a production secret key (`python -c "import secrets; print(secrets.token_hex(32))"`).
3. In the **Web** tab, add a manual Python 3.10 web app, enable **Force HTTPS** (production sets `SESSION_COOKIE_SECURE = True`), set **Source code** to `/home/YOUR_USERNAME/ExpenseFlow`, and set **Virtualenv** to `myvenv`.
4. Edit the **WSGI configuration file** (set environment variables *before* importing `app`):
   ```python
   import sys, os
   path = '/home/YOUR_USERNAME/ExpenseFlow'
   if path not in sys.path:
       sys.path.append(path)
   os.chdir(path)
   os.environ['EXPENSEFLOW_ENV'] = 'production'
   os.environ['EXPENSEFLOW_SECRET_KEY'] = 'paste-your-generated-key-here'
   from app import app as application
   ```
5. Click **Reload**.

---

## Project Structure

```text
expense-flow/
├── .github/workflows/ci.yml       # GitHub Actions CI (Python 3.10–3.13 SQLite + PostgreSQL 16)
├── .dockerignore
├── .env.example                   # Sample environment variables for Docker Compose / local dev
├── .gitattributes                 # Enforces LF line endings on *.sh scripts
├── .gitignore
├── DEVELOPER_GUIDE.md             # Architecture & operations guide
├── Dockerfile                     # Non-root Gunicorn container image
├── LICENSE                        # MIT License
├── README.md
├── alembic.ini                    # Alembic configuration
├── alembic/
│   ├── env.py                     # Alembic environment (batch mode on SQLite)
│   └── versions/                  # Schema migrations (0001_baseline .. 0008_multiformat_balance)
├── app.py                         # Application factory (create_app) & lazy WSGI entrypoint
├── compose.yaml                   # Docker Compose (Gunicorn web + PostgreSQL 16)
├── extensions.py                  # Flask extension instances (CSRFProtect, Limiter)
├── models.py                      # SQLAlchemy models (User, Expense, Budget, ImportBatch, ImportRow, CategoryRule)
├── statement_import.py            # Multi-format parser (CSV/Excel/PDF), auto-detect, balance check, dedupe & rules
├── utils.py                       # Shared helpers, Decimal/paise utilities, CSV sanitization, commit_session
├── requirements*.in / .lock / .txt # Direct specs, uv universal lockfiles, and synced requirements*.txt
├── blueprints/
│   ├── auth.py                    # /, /register, /login, /logout, /dashboard, /edit_profile
│   ├── expenses.py                # /add, /view, /edit/<id>, /delete/<id>, /export/csv
│   ├── budget.py                  # /set_budget
│   ├── analytics.py               # /analytics, /export/pdf
│   ├── imports.py                 # /imports upload, staging review, rules, confirm, undo, discard, purge-all
│   └── main.py                    # /sw.js, /manifest.json, /offline
├── deploy/
│   └── pa_deploy.sh               # PythonAnywhere backup + migration deploy helper
├── scripts/
│   ├── cleanup_staged_imports.py  # Purges unconfirmed staged batches older than 24h TTL
│   ├── smoke_test.py              # Stdlib end-to-end HTTP smoke test
│   └── verify_migration.py        # Pre/post migration audit & paise-conservation check
├── tests/                         # pytest suite (functional, migrations, audit, regressions, statement import)
├── static/
│   ├── main.css                   # Theme tokens & component styles (light/dark)
│   ├── avatars.css                # Profile avatar styles (40 classes)
│   ├── sw.js                      # Service worker (PWA caching)
│   ├── manifest.json              # PWA web app manifest
│   ├── avatars/                   # 16 PNGs (256×256) + 24 SVGs
│   ├── icons/                     # 192×192 and 512×512 PWA icons
│   ├── samples/                   # Synthetic Indian bank CSV sample fixture
│   └── screenshots/               # App screenshots used in README
└── templates/                     # Jinja2 templates (base, landing, auth, dashboard, analytics, CRUD, import, errors)
```

---

## License

Licensed under the [MIT License](LICENSE).
