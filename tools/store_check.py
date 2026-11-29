#!/usr/bin/env python3
"""Check whether an app is in the Microsoft Store, before packaging it here.

Searches the Microsoft Store source that WinGet and Intune's "Microsoft Store app (new)" use. For
each match it shows, from the listing's WinGet manifest, how it installs:
  - a Store package (MSIX), or the vendor's own installer (EXE or MSI; those IDs start with XP)
  - the install scope the manifest declares: per user, per machine, or not stated
  - the version and architectures

A Store app can save the packaging: Intune installs it as a "Microsoft Store app (new)" and keeps
it up to date. Package an app here instead when it isn't listed, when the listing isn't the
vendor's, or when it doesn't install the way you need, for example only per user, or not at the
version you must pin. Say which in the app's README.

No account or key needed. Usage:
    python3 tools/store_check.py "Python 3.15" [more names...]
"""
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

API = "https://storeedgefd.dsx.mp.microsoft.com/v9.0"
DETAILS = 5  # how many matches per search to look up in detail
SCOPES = {"user": "per user", "machine": "per machine"}


def call(path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f"{API}/{path}", data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response).get("Data")


def search(name):
    return call("manifestSearch", {"Query": {"KeyWord": name, "MatchType": "Substring"}}) or []


def how_it_installs(package_id):
    """'version 1.2: Store package, x64, per user; ...' from the listing's manifest."""
    manifest = call(f"packageManifests/{urllib.parse.quote(package_id)}?Market=US") or {}
    latest = (manifest.get("Versions") or [{}])[0]
    ways = []
    for installer in latest.get("Installers", []):
        kind = installer.get("InstallerType") or "unknown"
        kind = "Store package" if kind == "msstore" else f"vendor's {kind.upper()}"
        scope = SCOPES.get(installer.get("Scope"), "scope not stated")
        way = f"{kind}, {installer.get('Architecture') or 'any architecture'}, {scope}"
        if way not in ways:
            ways.append(way)
    version = latest.get("PackageVersion")
    return (f"version {version}: " if version and version.lower() != "unknown" else "") + "; ".join(ways or ["no installers listed"])


def main():
    names = sys.argv[1:]
    if not names:
        sys.exit(__doc__)
    try:
        for name in names:
            matches = search(name)
            if not matches:
                print(f'== "{name}": not in the Microsoft Store')
                continue
            print(f'== "{name}": {len(matches)} match{"es" if len(matches) != 1 else ""} in the Microsoft Store')
            for match in matches[:DETAILS]:
                print(f"  {match['PackageIdentifier']}  {match.get('PackageName')} ({match.get('Publisher')})")
                print(f"      {how_it_installs(match['PackageIdentifier'])}")
            if len(matches) > DETAILS:
                print(f"  ... and {len(matches) - DETAILS} more; search for a longer name to narrow it down")
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        sys.exit(f"Couldn't search the Microsoft Store: {e}")


if __name__ == "__main__":
    main()
