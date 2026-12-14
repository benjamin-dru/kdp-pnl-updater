#!/usr/bin/env python3
"""
link_bank.py — run ONCE at setup, and again whenever the bank consent expires
(at most every 180 days).

What it does:
  1. Asks Enable Banking to start a bank login for your app.
  2. Opens the bank's login page in your browser. You log in and approve.
  3. The bank sends you to https://localhost/?code=...  (the page "can't connect" — expected).
     You copy that address and paste it back here.
  4. Swaps the one-time code for access, shows your accounts, and saves the chosen
     account's UID and the consent expiry date into config.json for fetch_transactions.py.

It never changes your application ID or output folder: those stay as set in config.json.

Lives in:  ~/.enablebanking/   (next to private.key, config.json and fetch_transactions.py)
Needs:     pip3 install requests pyjwt cryptography
"""
import datetime as dt
import json
import os
import time
import uuid
import webbrowser
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import jwt        # PyJWT: builds and signs the JSON Web Token
import requests   # makes the HTTPS requests

HERE = Path.home() / ".enablebanking"
CONFIG_PATH = HERE / "config.json"
API = "https://api.enablebanking.com"

# Defaults, used only when config.json doesn't say otherwise.
DEFAULT_BANK = {"psu_type": "personal"}  # name and country come from config.json
DEFAULT_REDIRECT = "https://localhost/"          # must match the app's redirect URL exactly
DEFAULT_OUTPUT = str(Path.home() / "PNL Bank Exports")  # outside Desktop: not blocked by macOS


def load_config():
    if not CONFIG_PATH.exists():
        raise SystemExit(
            f"No {CONFIG_PATH} yet. Copy config.example.json there, "
            "fill in your application_id, then run this again."
        )
    config = json.loads(CONFIG_PATH.read_text())
    if not config.get("application_id") or config["application_id"].startswith("your-"):
        raise SystemExit("Set application_id in config.json first (from the Enable Banking control panel).")
    return config


def auth_headers(app_id):
    """Sign a 1-hour token with private.key — the 'sealed letter' Enable Banking checks."""
    private_key = (HERE / "private.key").read_text()
    now = int(time.time())
    token = jwt.encode(
        {"iss": "enablebanking.com", "aud": "api.enablebanking.com",
         "iat": now, "exp": now + 3600},
        private_key,
        algorithm="RS256",
        headers={"kid": app_id},
    )
    return {"Authorization": f"Bearer {token}"}


def main():
    config = load_config()
    app_id = config["application_id"]
    bank = {**DEFAULT_BANK, **config.get("bank", {})}
    if not bank.get("name") or not bank.get("country") or bank["name"].startswith("Your"):
        raise SystemExit('Set "bank" in config.json: the bank\'s name as Enable Banking lists it, '
                         'and its two-letter country code.')
    redirect = config.get("redirect_url", DEFAULT_REDIRECT)

    # 1. How long can consent last at this bank? Ask Enable Banking; fall back to 90 days.
    r = requests.get(f"{API}/aspsps", headers=auth_headers(app_id),
                     params={"country": bank["country"]}, timeout=60)
    r.raise_for_status()
    max_seconds = 90 * 24 * 3600
    for b in r.json().get("aspsps", []):
        if b.get("name") == bank["name"] and b.get("maximum_consent_validity"):
            max_seconds = int(b["maximum_consent_validity"])
    valid_until = (dt.datetime.now(dt.timezone.utc)
                   + dt.timedelta(seconds=max_seconds) - dt.timedelta(minutes=5))

    # 2. Start the bank login. 'state' is a random tag we check on the way back,
    #    so a code that didn't come from this login is rejected.
    state = str(uuid.uuid4())
    r = requests.post(f"{API}/auth", headers=auth_headers(app_id), timeout=60, json={
        "access": {"valid_until": valid_until.isoformat()},
        "aspsp": {"name": bank["name"], "country": bank["country"]},
        "state": state,
        "redirect_url": redirect,
        "psu_type": bank["psu_type"],
    })
    r.raise_for_status()
    login_url = r.json()["url"]

    print("\nOpening your bank's login page in your browser.")
    print("If it doesn't open, copy this link into your browser:\n")
    print(login_url, "\n")
    webbrowser.open(login_url)

    print("After you approve, the browser lands on a 'can't connect' page.")
    print("That's expected. Copy the FULL address from the address bar and paste it here.\n")
    back = input("Paste the address: ").strip()

    # 3. Pull the one-time code out of that address and check the state tag.
    query = parse_qs(urlparse(back).query)
    if query.get("state", [None])[0] != state:
        raise SystemExit("That address doesn't match this login. Run the script again.")
    if "code" not in query:
        raise SystemExit(f"No code in that address. The bank returned: {query}")

    # 4. Swap the code for a session. This is the step that gives the script access.
    r = requests.post(f"{API}/sessions", headers=auth_headers(app_id),
                      json={"code": query["code"][0]}, timeout=60)
    r.raise_for_status()
    session = r.json()
    accounts = session.get("accounts", [])
    if not accounts:
        raise SystemExit("No accounts returned. Check you ticked one during login, "
                         "and that it's linked to the app in the Enable Banking control panel.")

    # 5. Show the accounts (last 4 digits only) and pick one.
    print("\nAccounts found:")
    for i, acc in enumerate(accounts, 1):
        iban = (acc.get("account_id") or {}).get("iban") or ""
        print(f"  {i}. {acc.get('name') or acc.get('product') or 'Account'}"
              f"  ...{iban[-4:]}  {acc.get('currency', '')}")
    choice = 1
    if len(accounts) > 1:
        choice = int(input("\nWhich number is your business account? "))
    account = accounts[choice - 1]

    # 6. Update config.json: new account UID and expiry; everything else kept as it was.
    config.setdefault("output_folder", DEFAULT_OUTPUT)
    Path(config["output_folder"]).mkdir(mode=0o700, parents=True, exist_ok=True)   # folder only you can open
    config["account_uid"] = account["uid"]
    config["consent_valid_until"] = ((session.get("access") or {}).get("valid_until")
                                     or valid_until.isoformat())
    CONFIG_PATH.write_text(json.dumps(config, indent=2))
    os.chmod(CONFIG_PATH, 0o600)   # readable only by you, like private.key

    print(f"\nSaved {CONFIG_PATH}")
    print(f"Output folder: {config['output_folder']}")
    print(f"Consent lasts until {config['consent_valid_until'][:10]} — "
          "run this script again before then.")


if __name__ == "__main__":
    main()
