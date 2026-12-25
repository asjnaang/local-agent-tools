# ledger.py: a small double-entry ledger

Command line: `python3 ledger.py FILE COMMAND [ARGS]`. FILE is a plain text journal. Python standard library only.

## Journal format
- A transaction starts at column 0: `YYYY-MM-DD description`. The description may contain any characters.
- Postings follow, indented by one or more spaces or tabs: `account  amount`. At least two spaces or one tab separate the
  account from the amount; account names may contain single spaces, for example `assets:cash box`.
- Amounts are decimal numbers with at most 2 decimals, an optional leading `-`, and optional thousands commas: `-1,250.5`.
- One posting per transaction may leave out its amount; it then takes the amount that makes the transaction balance.
- Blank lines and lines whose first non-blank character is `;` are ignored. A ` ;` after an amount starts a comment.
- Transactions may appear in any order in the file.

## Errors
Any error prints one line `error: line N: MESSAGE` to stderr, nothing to stdout, and exits with 2. N is 1-based.
- Invalid date (for example 2026-02-30): the line of the transaction header.
- Bad amount: the posting's line.
- Transaction that does not sum to zero, has two or more missing amounts, or has fewer than two postings: the header's line.
- Posting before any transaction: the posting's line.
When there are several errors, report the one with the smallest line number.

## Commands
- `balance [PREFIX]`: one line per account, sorted by name: `ACCOUNT AMOUNT`, amounts always with 2 decimals and no commas.
  Accounts with a zero balance are left out. PREFIX keeps an account equal to PREFIX or below it (`assets` keeps
  `assets` and `assets:bank`, not `assetsold`).
- `balance --tree`: also every parent account, each showing the sum of itself and everything below it, sorted by name
  segment by segment, indented two spaces per level, showing only the last segment. Accounts whose total is zero are left out
  only when everything below them is zero as well. `--tree` can be combined with PREFIX.
- `register ACCOUNT [--from DATE] [--to DATE]`: the postings of exactly that account in date order (same date: file order),
  as `DATE DESCRIPTION AMOUNT RUNNING`. `--from` and `--to` are inclusive. RUNNING includes earlier postings before `--from`.
- `months ACCOUNT`: one line `YYYY-MM AMOUNT` for each month from the first to the last posting of the account and
  everything below it, with months without postings shown as 0.00.
- Negative zero is never printed. Money is never computed with floating point.
- An unknown command or missing argument prints a line starting with `usage:` to stderr and exits with 1.
