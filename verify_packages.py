#!/usr/bin/env python3
"""
verify_packages.py — checks that the Python libraries installed for the bank scripts
are byte-for-byte identical to the official releases on PyPI.

For each library:
  1. Finds the installed version and its platform tag.
  2. Asks PyPI for that release's official files and their SHA-256 fingerprints.
  3. Downloads the matching file and checks it against PyPI's fingerprint.
  4. Fingerprints every file installed on this Mac and compares it with the official one.

Uses only Python's built-in modules (not requests), so a tampered library can't
influence its own check. Read-only: it changes nothing on your Mac.

Run:  python3 verify_packages.py
"""
import base64
import csv
import hashlib
import importlib.metadata as md
import io
import json
import ssl
import sys
import urllib.request
import zipfile

PACKAGES = ["requests", "PyJWT", "cryptography", "cffi", "pycparser", "certifi",
            "charset-normalizer", "idna", "urllib3", "typing_extensions"]

# Files pip creates or rewrites itself during install, so they can't match the download.
PIP_MADE = ("INSTALLER", "REQUESTED", "direct_url.json", "RECORD")


def ssl_context():
    ctx = ssl.create_default_context()
    try:
        urllib.request.urlopen("https://pypi.org/simple/", context=ctx, timeout=30).close()
        return ctx
    except ssl.SSLError:
        # Apple's Python sometimes lacks a CA list; fall back to the one bundled with pip itself.
        from pip._vendor import certifi
        return ssl.create_default_context(cafile=certifi.where())


CTX = ssl_context()


def get(url):
    with urllib.request.urlopen(url, context=CTX, timeout=120) as r:
        return r.read()


def record_hash(data):
    return "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()


def expand_tags(filename):
    """'pkg-1.0-cp39-abi3-macosx_10_9_universal2.whl' -> set of 'py-abi-plat' tags."""
    parts = filename[:-4].split("-")
    py, abi, plat = parts[-3], parts[-2], parts[-1]
    return {f"{p}-{a}-{q}" for p in py.split(".") for a in abi.split(".") for q in plat.split(".")}


def check(name):
    try:
        dist = md.distribution(name)
    except md.PackageNotFoundError:
        return f"{name:20} not installed (skipped)", True
    version = dist.version
    tags = {line.split(":", 1)[1].strip()
            for line in (dist.read_text("WHEEL") or "").splitlines() if line.startswith("Tag:")}

    release = json.loads(get(f"https://pypi.org/pypi/{name}/{version}/json"))
    wheels = [f for f in release["urls"] if f["filename"].endswith(".whl")
              and expand_tags(f["filename"]) & tags]
    if not wheels:
        return f"{name:20} {version:12} ✗ no official PyPI file matches this install", False
    wheel = wheels[0]

    data = get(wheel["url"])
    if hashlib.sha256(data).hexdigest() != wheel["digests"]["sha256"]:
        return f"{name:20} {version:12} ✗ download didn't match PyPI's fingerprint", False

    official = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for row in csv.reader(io.StringIO(z.read(next(n for n in z.namelist()
                                                     if n.endswith(".dist-info/RECORD"))).decode())):
            if len(row) >= 2 and row[1] and ".data/" not in row[0] \
                    and not row[0].endswith(PIP_MADE):
                official[row[0]] = row[1]

    bad, missing = [], []
    for path, expected in official.items():
        try:
            if record_hash(dist.locate_file(path).read_bytes()) != expected:
                bad.append(path)
        except FileNotFoundError:
            missing.append(path)

    installed = {row[0] for row in csv.reader(io.StringIO(dist.read_text("RECORD") or "")) if row}
    extra = [p for p in installed - set(official)
             if not p.endswith((".pyc",) + PIP_MADE) and "__pycache__" not in p
             and not p.startswith("../")]

    if bad or missing or extra:
        detail = "; ".join(filter(None, [
            f"{len(bad)} changed: {bad[:3]}" if bad else "",
            f"{len(missing)} missing: {missing[:3]}" if missing else "",
            f"{len(extra)} unexpected: {extra[:3]}" if extra else ""]))
        return f"{name:20} {version:12} ✗ {detail}", False
    return f"{name:20} {version:12} ✓ {len(official)} files match the official release", True


def main():
    print(f"Python {sys.version.split()[0]} · {ssl.OPENSSL_VERSION}\n")
    ok = True
    for name in PACKAGES:
        try:
            line, good = check(name)
        except Exception as e:
            line, good = f"{name:20} ? couldn't check: {e}", False
        print(line)
        ok &= good
    print("\nAll installed files match the official releases." if ok
          else "\nSomething didn't match. Don't run the bank scripts until we've looked at it.")


if __name__ == "__main__":
    main()
