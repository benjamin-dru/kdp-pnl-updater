#!/usr/bin/env python3
"""
fetch_transactions.py — pulls last month's bank transactions via Enable Banking
and saves them as a CSV in the output folder set in config.json.

Lives in:  ~/.enablebanking/   (next to private.key and config.json)
Run by:    launchd, on the 1st of each month
Needs:     pip3 install requests pyjwt cryptography
"""
import csv, json, os, time, datetime as dt
from pathlib import Path

import jwt        # PyJWT: builds and signs the JSON Web Token
import requests   # makes the HTTPS requests

HERE = Path.home() / ".enablebanking"
CONFIG = json.loads((HERE / "config.json").read_text())
# config.json lives next to this script and is never committed.
# See config.example.json for its shape. link_bank.py fills in account_uid.
API = "https://api.enablebanking.com"


# 1. Build the JWT (JSON Web Token) and sign it with the private key
def make_jwt() -> str:
    private_key = (HERE / "private.key").read_text()
    now = int(time.time())
    return jwt.encode(
        {"iss": "enablebanking.com", "aud": "api.enablebanking.com",
         "iat": now, "exp": now + 3600},           # valid for 1 hour
        private_key,
        algorithm="RS256",                          # SHA-256 hash, RSA signature
        headers={"kid": CONFIG["application_id"]},  # "this is app X"
    )


# 2. Work out last month's date range
def last_month():
    first_this_month = dt.date.today().replace(day=1)
    last_day = first_this_month - dt.timedelta(days=1)
    return last_day.replace(day=1), last_day


# 3. GET the transactions from Enable Banking (which asks the bank via PSD2)
def fetch_transactions(date_from, date_to):
    headers = {"Authorization": f"Bearer {make_jwt()}"}
    url = f"{API}/accounts/{CONFIG['account_uid']}/transactions"
    params = {"date_from": date_from.isoformat(), "date_to": date_to.isoformat()}
    results = []
    while True:  # results can come in pages
        r = requests.get(url, headers=headers, params=params, timeout=60)
        r.raise_for_status()   # stops here if consent expired, key wrong, etc.
        data = r.json()        # <- the JSON reply from Enable Banking
        results += data.get("transactions", [])
        if not data.get("continuation_key"):
            return results
        params["continuation_key"] = data["continuation_key"]


# 4. Convert JSON -> CSV rows
# Text in these fields comes from whoever sent or received the payment, so treat it
# as untrusted. A cell starting with = + - @ (or a tab / carriage return) can run as a
# formula when the CSV is opened in Excel ("CSV injection"). A leading apostrophe makes
# the spreadsheet show it as plain text instead.
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def safe_text(value):
    value = value or ""
    return "'" + value if value.startswith(FORMULA_START) else value


def to_rows(transactions):
    for t in transactions:
        amount = float(t["transaction_amount"]["amount"])
        if t.get("credit_debit_indicator") == "DBIT":
            amount = -amount                         # money out = negative
            other_party = t.get("creditor")          # money out: who you paid
        else:
            other_party = t.get("debtor")            # money in: who paid you
        yield {
            "date":        t.get("booking_date") or t.get("value_date"),
            "amount":      f"{amount:.2f}",
            "currency":    safe_text(t["transaction_amount"]["currency"]),
            "counterparty": safe_text((other_party or {}).get("name", "")),
            "description": safe_text(" ".join(t.get("remittance_information") or [])),
            "id":          safe_text(t.get("entry_reference") or t.get("transaction_id", "")),
        }


def main():
    os.umask(0o077)   # anything this script creates is readable only by you
    date_from, date_to = last_month()
    rows = list(to_rows(fetch_transactions(date_from, date_to)))

    out = Path(CONFIG["output_folder"]) / f"transactions_{date_from:%Y-%m}.csv"
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["date", "amount", "currency",
                                          "counterparty", "description", "id"])
        w.writeheader()
        w.writerows(rows)
    os.chmod(out, 0o600)   # also re-lock a file that existed before this fix
    print(f"{dt.datetime.now():%Y-%m-%d %H:%M} saved {len(rows)} transactions to {out}")


if __name__ == "__main__":
    main()
