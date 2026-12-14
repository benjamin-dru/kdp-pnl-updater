# book-pnl-updater

A small, security-first pipeline that downloads my business bank transactions every month and saves them as CSV for my self-publishing P&L dashboard.

It uses [Enable Banking](https://enablebanking.com), an EU-regulated open-banking provider, to read transactions through the bank's official PSD2 API. Access is read-only, consent-based and limited to one account.

## How it works

```
launchd (1st of the month, 09:00)
   └─ fetch_transactions.py
        ├─ signs a 1-hour JWT with a private RSA key that never leaves the Mac
        ├─ GET /accounts/{uid}/transactions  →  Enable Banking  →  bank (PSD2)
        └─ JSON → CSV  →  ~/PNL Bank Exports/transactions_YYYY-MM.csv
```

| File | Purpose |
|---|---|
| `fetch_transactions.py` | Monthly: downloads last month's transactions and writes a CSV (date, amount, currency, counterparty, description, id). Money out is negative. |
| `link_bank.py` | Every 180 days at most: runs the bank login and consent, then saves the account UID and expiry date to `config.json`. |
| `com.example.fetch-transactions.plist` | macOS launchd schedule for the monthly run. |
| `config.example.json` | Shape of the real `config.json`, which is never committed. |
| `verify_packages.py` | Checks the installed Python libraries are byte-for-byte identical to the official PyPI releases. |

## Security design

- **Read-only.** The app only has Account Information access: it can read transactions and balances, never move money.
- **Two separate checks.** The script proves itself to Enable Banking by signing each request with a private key. The account owner proves themselves to the bank by logging in and approving consent. Both are needed.
- **Key stays local.** The RSA key pair was generated on the Mac with OpenSSL. Only the public certificate was uploaded. `private.key`, `config.json` and every CSV are readable only by their owner (`chmod 600`), and the output folder is `700`.
- **Allow list.** The app runs in Enable Banking's restricted mode, so it can only reach accounts the owner linked in the control panel.
- **Login code stays local.** The redirect URL is `https://localhost/`, so the one-time authorisation code never reaches a third-party server. A random `state` value rejects codes from any other login.
- **Untrusted text is neutralised.** Payee names and payment references are written by whoever sends the money, so any cell starting with `=`, `+`, `-` or `@` is prefixed with an apostrophe. This blocks CSV (formula) injection when the file is opened in Excel.
- **Verified dependencies.** `verify_packages.py` downloads each library's official release from PyPI, confirms it against PyPI's SHA-256 fingerprint, then compares every installed file with it and flags any extras. It uses only Python's standard library, so a tampered package can't vouch for itself.
- **Data stays off the cloud.** CSVs are written outside the iCloud-synced Desktop.
- **Nothing sensitive in Git.** `.gitignore` blocks keys, config, CSVs, spreadsheets and logs.

## Setup (macOS)

1. **Install libraries:** `pip3 install requests pyjwt cryptography`, then check them with `python3 verify_packages.py`. Every line should show ✓.
2. **Generate a key pair** in `~/.enablebanking`:
   ```
   mkdir -p ~/.enablebanking && cd ~/.enablebanking
   openssl req -x509 -newkey rsa:4096 -nodes -keyout private.key -out public.crt -days 730 -subj "/CN=PNL Updater"
   chmod 600 private.key
   ```
3. **Register a Production application** at Enable Banking: choose "Generate outside the browser", paste `public.crt`, and set the redirect URL to `https://localhost/`. Then use **Activate by linking accounts** to link your own account (restricted mode).
4. **Create the config** and lock it before adding anything to it:
   ```
   cp config.example.json ~/.enablebanking/config.json
   chmod 600 ~/.enablebanking/config.json
   ```
   Then fill in your application ID, output folder and bank.
5. **Copy the scripts** into `~/.enablebanking/` and run `python3 ~/.enablebanking/link_bank.py`. Log in, approve, then paste the localhost address back into Terminal.
6. **Test:** `python3 ~/.enablebanking/fetch_transactions.py`
7. **Schedule:** edit `com.example.fetch-transactions.plist` (see the notes inside), copy it to `~/Library/LaunchAgents/`, then `launchctl load` it. Test in the background with `launchctl start com.example.fetch-transactions` and read `~/.enablebanking/fetch_transactions.log`.

## Troubleshooting

| Log shows | Cause | Fix |
|---|---|---|
| HTTP error such as 401 or 403 | Consent expired, or key doesn't match the app | Run `link_bank.py` again |
| `Operation not permitted` | Output folder is on the Desktop or in Documents, which macOS blocks for scheduled jobs | Use a folder outside them |
| `No such file or directory` | Output folder renamed or moved | Update `output_folder` in `config.json` |
| No CSV, empty log | Mac was shut down at run time (sleep is fine) | Run `fetch_transactions.py` by hand |

## Roadmap

- Replace the LLM step that updates the P&L spreadsheet with a Python importer (deduplicate, append-only, reconcile totals).
- **Categorise transactions locally.** A rules file handles known payees (royalties, ad spend, subscriptions). Only unfamiliar transactions go to a small open-weight model running on the Mac (Mistral's Ministral 3 3B via Ollama), which picks a category from a fixed list and returns JSON. Low-confidence answers are flagged for review. Transaction data never leaves the machine.
- **Build a dashboard.** Generate a monthly dashboard in Python from the clean data: revenue vs costs, spend by category and month-on-month trends, as a self-contained HTML page. Optionally, the local model writes a short commentary on the month.
- Alert on failed runs (macOS notification or email).
- Fallback transaction IDs (hash of date, amount, counterparty and description) for reliable deduplication.
- Overlap each month's fetch by a few days to catch late-posting transactions.
- Use `Decimal` for money; move off Apple's built-in Python 3.9.
