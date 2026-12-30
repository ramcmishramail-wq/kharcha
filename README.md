# Kharcha

[![CI](https://github.com/ramcmishramail-wq/kharcha/actions/workflows/ci.yml/badge.svg)](https://github.com/ramcmishramail-wq/kharcha/actions/workflows/ci.yml)

Kharcha (खर्चा, "expenses") is a personal expense tracker that runs on your own computer. It reads
the statements your bank lets you download, sorts each payment into a category, and shows where the
money went and where it is heading. Nothing is sent anywhere.

![Overview of a month: the total spent, a running comparison with last month, and spending by category](docs/overview.png)

All the figures in these pictures are invented.

## What it does

- **Reads statements as they are.** CSV, Excel or PDF, including PDFs locked with a password. It
  finds the table inside, whichever way the bank names its columns, writes its dates or marks its
  credits. Rows it cannot read are listed with the reason.
- **Checks its own reading.** If the statement has a balance column, every balance is compared with
  the one before it. A missing or misread row is pointed out before anything is saved.
- **Notices what is missing.** Bank balances are followed from one statement to the next. A month you
  never imported shows up as a gap, and so does something you typed in that a statement brought in
  again.
- **Knows that a late statement is not an empty month.** Rent you have not imported yet is not called
  stopped. Whatever is not on record is estimated from the months before, and the app says so.
- **Needs correcting only once.** If a file has its dates or its direction the other way round, say so
  in the preview. The next file of the same kind is read the same way.
- **Skips what it already has.** Overlapping statements are safe to import, even if one is a PDF and the
  other a spreadsheet. Two identical coffees on one day are still two coffees. Any import can be
  undone.
- **Sorts by rule, then by example.** Your rules decide first. For the rest, a small classifier learns
  from the categories you have set, and stays silent when it recognises nothing.
- **Does not count card bills twice.** A payment that leaves the bank and arrives on the card is
  matched and left out of spending, even while one of the two statements is still to come.
- **Budgets** with optional carry-over, and a projection for the month that does not mistake rent paid
  on the 1st for a daily habit.
- **Looks ahead.** It finds regular payments, notices price rises, and carries your balance forward
  60 days.
- **Shows the whole year,** April to March, by category and month, next to the year before.
- **Also:** split bills, savings goals, net worth, notes, bulk changes and CSV export.

| Import | Coming up |
| --- | --- |
| ![Import preview listing two unreadable rows and a balance that does not add up](docs/import.png) | ![Forecast of the balance over 60 days, above a table of regular payments](docs/coming-up.png) |

![The financial year as a table: every category by month, with totals and the year before](docs/year.png)

It works on a phone and in the dark too:

<img src="docs/budgets-phone.png" width="300" alt="Budgets on a phone in dark mode, with one category over its limit">

## Try it

With Docker:

```sh
docker build -t kharcha .
docker run -p 127.0.0.1:8000:8000 -v kharcha:/data -e TZ=Asia/Kolkata kharcha
```

The time zone decides when "today" begins, so set your own.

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
a statement ─▶ statements/    find the table, dates and amounts; check the balances
(CSV, Excel, PDF)    │
                 importer     drop rows already stored, remember the rest
                     │
                 categorise   rules, then the classifier
                     │
                 transfers    pair opposite amounts across accounts
                     │
                  SQLite ─▶ reports, budgets, recurring, wealth, reconcile ─▶ JSON API ─▶ React
```

The backend is FastAPI, SQLAlchemy and Alembic over SQLite. The frontend is React and TypeScript, with
charts drawn as plain SVG. The API is documented at `/api/docs` while the app is running.

Some decisions worth knowing about:

**Money is an integer number of paise,** from the parser to the browser. No float ever holds an amount
that gets added up.

**The date format is chosen once per file.** `03/04/2026` alone is ambiguous, but one `25/04/2026`
elsewhere settles it. Failing that, the last file of the same kind does. If nothing settles it, the day
is taken to come first and the preview says so.

**A PDF has no rows or columns, only words at positions.** If the statement draws lines around its
cells, they are followed. If not, the header shows where the columns are, and each piece of text goes
to the one it lines up with. A line with no date or amount belongs to the nearer of its neighbours,
because some banks print the date halfway down a tall narration.

**Balances settle arguments.** Each row leads from one balance to another, so the rows of an account
form a path. Following it finds what is missing, whatever order the files were imported in. It also
shows which way the money went in a file that does not say, and tells a card's "amount owed" from an
ordinary balance.

**A transaction is identified by its content and its occurrence.** Statements rarely carry a usable id,
so the identity is a hash of the date, amount, narration and "the second one like this". This is what
makes re-importing safe. Many banks shorten the narration in one format and not in another. What the
hash does not find is therefore looked for again by date, amount and balance. Where no balance is
printed, the payee or some of the words have to agree.

**What is not on record yet is not the same as nothing.** Statements arrive weeks late, and each
account's on a day of its own, so every account has a last day on record. A payment that was due after
it has not stopped. Budget projections and the forecast fill in the days since. A month in progress is
compared with the same days of the last one, and only as far as every account is on record.

**The classifier is naive Bayes over the words in the narration.** Bank codes, reference numbers and
payment addresses are removed first. It trains only on categories set by you or your rules, never on
its own guesses, so one mistake cannot spread. Below 80% confidence it leaves the row for you.

**Matching a transfer takes evidence.** Equal amounts a few days apart are common, so the two sides
must also share a reference number or say something fitting, such as a card payment that arrives on a
card. If the other account is not on record up to that day yet, one side is enough, provided that it
speaks of paying a card or that the same payee was matched before.

**A rule matches from the start of a word.** Otherwise JIO would claim everything bought at AJIO, and
RENT would claim the bill from TORRENT POWER.

**The projection for a budget is what you have spent plus what the same stretch of the last three months
cost.** Scaling the spend so far by the days remaining would turn one rent payment into thirty.

**Reports read postings, not transactions.** A posting is a transaction, or one part of a split one, so
no report needs to know that splits exist.

## Limits

- The layouts are modelled on common Indian bank formats, and tested on made-up files rather than real
  statements. If yours is not read correctly, the preview should make that plain before you save.
- A scanned PDF is a picture, so there is no text in it to read. An Excel file locked with a password
  has to be saved without one first.
- Gaps between statements are looked for in bank accounts whose statements print a balance, and not in
  cards.
- If you never import a card's statements, its bills count as spending. Nothing else shows what the
  card was used for.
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
| Types and style | `mypy`, `ruff check` |
| Frontend tests | `npm test` in `frontend/` |
| Browser tests | `playwright install chromium`, then `pytest e2e` |

The backend tests include statements made up at random, and Excel and PDF files damaged on purpose, both
with [Hypothesis](https://hypothesis.readthedocs.io). They also add up every total a second time in
plain loops over random transactions, and check that a statement six weeks late leads to the same
answers as a fresh one when every month is alike. `python samples/make_samples.py` writes the Excel and
PDF samples again from the CSV one.

The browser tests start a real server and go through whole tasks, such as importing a statement and
undoing it. They also run [axe](https://github.com/dequelabs/axe-core) accessibility checks on every
page, wide and narrow, light and dark.

After changing `models.py`, add a migration to `backend/kharcha/migrations/versions`. A test fails if
the two disagree.

## Licence

[MIT](LICENSE)
