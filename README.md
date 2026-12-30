# Kharcha

[![CI](https://github.com/ramcmishramail-wq/kharcha/actions/workflows/ci.yml/badge.svg)](https://github.com/ramcmishramail-wq/kharcha/actions/workflows/ci.yml)

Kharcha (खर्चा, "expenses") is a personal expense tracker that runs on your own computer. It reads
the statements your bank lets you download, sorts each payment into a category, and shows where the
money went and where it is heading. Nothing is sent anywhere.

![Overview of a month: the total spent, a running comparison with last month, and spending by category](docs/overview.png)

All the figures in these pictures are invented.

## What it does

- **Reads statements as they are.** It finds the table inside a CSV or tab-separated file, whichever
  way the bank names its columns, writes its dates or marks its credits. Rows it cannot read are
  listed with the reason.
- **Checks its own reading.** If the statement has a balance column, every balance is compared with
  the one before it. A missing or misread row shows up as a line number before anything is saved.
- **Skips what it already has.** Overlapping statements are safe to import, and two identical coffees
  on one day are still two coffees. Any import can be undone.
- **Sorts by rule, then by example.** Your rules decide first. For the rest, a small classifier learns
  from the categories you have set, and stays silent when it recognises nothing.
- **Does not count card bills twice.** A payment that leaves the bank and arrives on the card is
  matched and left out of spending.
- **Budgets** with optional carry-over, and a projection for the month that does not mistake rent paid
  on the 1st for a daily habit.
- **Looks ahead.** It finds regular payments, notices price rises, and carries your balance forward
  60 days.
- **Also:** split bills, savings goals, net worth, notes, bulk changes and CSV export.

| Import | Coming up |
| --- | --- |
| ![Import preview listing two unreadable rows and a balance that does not add up](docs/import.png) | ![Forecast of the balance over 60 days, above a table of regular payments](docs/coming-up.png) |

It works on a phone and in the dark too:

<img src="docs/budgets-phone.png" width="300" alt="Budgets on a phone in dark mode, with one category over its limit">

## Try it

With Docker:

```sh
docker build -t kharcha .
docker run -p 127.0.0.1:8000:8000 -v kharcha:/data kharcha
```

Or with Python 3.12+ and Node 22+:

```sh
git clone https://github.com/ramcmishramail-wq/kharcha && cd kharcha
(cd frontend && npm ci && npm run build)
python -m venv .venv && . .venv/bin/activate
pip install -e .
kharcha demo --db demo.db     # fourteen months of invented statements
kharcha serve --db demo.db    # http://localhost:8000
```

Leave out `--db` to use your own data, kept in `~/.local/share/kharcha/kharcha.db`. The files in
[`samples/`](samples) are there for trying the import screen. To copy your data somewhere safe, run
`kharcha backup copy.db`, even while the app is open.

## How it works

```
statement.csv ─▶ statements/  find the table, dates and amounts; check the balances
                     │
                 importer     drop rows already stored, remember the rest
                     │
                 categorise   rules, then the classifier
                     │
                 transfers    pair opposite amounts across accounts
                     │
                  SQLite ─▶ reports, budgets, recurring, wealth ─▶ JSON API ─▶ React
```

The backend is FastAPI, SQLAlchemy and Alembic over SQLite. The frontend is React and TypeScript, with
charts drawn as plain SVG. The API is documented at `/api/docs` while the app is running.

Some decisions worth knowing about:

**Money is an integer number of paise,** from the parser to the browser. No float ever holds an amount
that gets added up.

**The date format is chosen once per file.** `03/04/2026` alone is ambiguous, but one `25/04/2026`
elsewhere settles it. If nothing does, the day is taken to come first and the preview says so.

**A transaction is identified by its content and its occurrence.** Statements rarely carry a usable id,
so the identity is a hash of the date, amount, narration and "the second one like this". This is what
makes re-importing safe.

**The classifier is naive Bayes over the words in the narration.** Bank codes, reference numbers and
payment addresses are removed first. It trains only on categories set by you or your rules, never on
its own guesses, so one mistake cannot spread. Below 80% confidence it leaves the row for you.

**The projection for a budget is what you have spent plus what the same stretch of the last three months
cost.** Scaling the spend so far by the days remaining would turn one rent payment into thirty.

**Reports read postings, not transactions.** A posting is a transaction, or one part of a split one, so
no report needs to know that splits exist.

## Limits

- It reads CSV and tab-separated files, not PDF or Excel. Save those as CSV first.
- The layouts are modelled on common Indian bank formats, and tested on made-up files rather than real
  statements. If yours is not read correctly, the preview should make that plain before you save.
- There is no login. The server listens on your own computer only, and refuses requests that come
  from other websites. The Docker command above keeps it that way. Do not put it on a public address.
- One currency, the rupee.
- If a statement begins partway through a day that has two identical payments, the second one can be
  mistaken for the first and skipped. Whole-day statements do not have this problem.
- The forecast is an average carried forward. It knows nothing about plans you have not made yet.

## Development

```sh
pip install -e ".[dev,e2e]"
kharcha serve --db dev.db        # terminal 1
cd frontend && npm run dev       # terminal 2, reloads as you edit
```

| Check | Command |
| --- | --- |
| Backend tests | `pytest` |
| Types and style | `mypy`, `ruff check backend e2e` |
| Frontend tests | `npm test` in `frontend/` |
| Browser tests | `playwright install chromium`, then `pytest e2e` |

The browser tests start a real server and go through whole tasks, such as importing a statement and
undoing it. They also run [axe](https://github.com/dequelabs/axe-core) accessibility checks on every
page, wide and narrow, light and dark.

After changing `models.py`, add a migration to `backend/kharcha/migrations/versions`. A test fails if
the two disagree.

## Licence

[MIT](LICENSE)
