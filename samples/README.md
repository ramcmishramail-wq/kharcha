# Sample statements

Invented files for trying the import screen. The names, references and amounts are made up.

| File | Import into | What it shows |
| --- | --- | --- |
| `savings-debit-credit.csv` | a bank account | Separate debit and credit columns, account details above the table, a summary below it |
| `savings-tab-newest-first.tsv` | a bank account | Tab-separated, month names in dates, newest row first, a narration wrapped on to a second line |
| `savings-overlap.csv` | the same account as the first file | Repeats some of its rows, so only the new ones are added |
| `savings-after-a-gap.csv` | the same account as the first file | Starts a month after it ends, so the app asks about the month between |
| `card-cr-suffix.csv` | a card account | One amount column where only refunds and payments are marked `Cr` |
| `messy.csv` | a bank account | A bad date, a missing amount and a balance that does not add up |

These hold the same nine transactions as `savings-debit-credit.csv`. Import any of them after it and
nothing new is found.

| File | What it shows |
| --- | --- |
| `savings.xlsx` | An Excel workbook that opens with a cover sheet |
| `savings-old.xls` | The older Excel format |
| `savings-web-page.xls` | A web page with an Excel name, which is what several banks really send |
| `savings-ruled.pdf` | A PDF with lines around every cell |
| `savings-locked.pdf` | A PDF with no lines at all, locked with the password `sample1234` |
