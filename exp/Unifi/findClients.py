"""Find people's devices among the clients a UniFi gateway knows, to fill in manager/presence.json.

Searches the clients connected now and those seen before for each name, in the console name, hostname
and note. Short forms count too: "Jennie" also looks for Jenny, Jen and Jennifer. For anyone not found
it also lists recent devices that look like phones and match nobody, since many phones don't have
their owner's name. Only reads from the gateway, and doesn't change presence.json.

Uses the same environment variables as unifiStats.py (UNIFI_API_KEY, or UNIFI_USER and
UNIFI_PASSWD; UNIFI_HOST, UNIFI_SITE).

Usage:
  python3 findClients.py Simon Jennie Rosie Joe
  python3 findClients.py Simon --days 90     # how far back to look (default 365)
  python3 findClients.py Simon --all         # also list every client that matched nobody
"""
import argparse
import json
import re
import sys
import time

import requests

from clientPresence import ago, is_randomised, norm_mac
from unifiStats import BASE, HOST, SITE, UniFi

# Other forms of a name. The name itself is always searched for.
VARIANTS = {
    "simon": ["si"],
    "jennie": ["jenny", "jen", "jenni", "jennifer"],
    "rosie": ["rose", "rosy", "rosemary"],
    "joe": ["joseph", "joey", "jo"],
}
PHONE = re.compile(r"phone|galaxy|pixel|android|\bs\d\d\b|oneplus|xiaomi|redmi|huawei|honor|oppo|motorola|"
                   r"moto|nokia|nothing|fairphone|sm-[a-z]\d", re.I)
PHONE_DAYS = 30


def label(c):
    return c.get("name") or c.get("display_name") or c.get("hostname") or "(no name)"


def texts(c):
    return [str(c[k]) for k in ("name", "display_name", "hostname", "note") if c.get(k)]


def match(c, person):
    """"name" if the person's name is anywhere in the client's names, "variant" if a short form is a
    word of its own there ("Jen-iPhone", "JensPhone", but not "Jenkins"), else None."""
    found = texts(c)
    if any(person.lower() in t.lower() for t in found):
        return "name"
    for variant in VARIANTS.get(person.lower(), []):
        # Split on punctuation and before capitals and digits, then allow a possessive s.
        for t in found:
            words = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", t)
            if any(w.lower() in (variant, variant + "s") for w in words):
                return "variant"
    return None


def v2(api, path):
    resp = api.session.get("%s/proxy/network/v2/api/site/%s/%s" % (BASE, SITE, path), timeout=15)
    if resp.status_code != 200:
        raise RuntimeError("HTTP %d" % resp.status_code)
    data = resp.json()
    return data.get("data", []) if isinstance(data, dict) else data


def collect(api, days):
    """{mac: client}, merged from each list the gateway offers; which have data varies by version."""
    clients = {}
    sources = (
        ("connected now", lambda: api.call("GET", "stat/sta")),
        ("seen before", lambda: api.call("POST", "stat/alluser", {"type": "all", "conn": "all", "within": days * 24})),
        ("named in the console", lambda: api.call("GET", "rest/user")),
        ("client history", lambda: v2(api, "clients/history?onlyNonBlocked=false&withinHours=%d" % (days * 24))),
    )
    for title, fetch in sources:
        try:
            rows = fetch()
        except (RuntimeError, requests.RequestException, ValueError) as exc:
            print("  %-22s not available (%s)" % (title, str(exc)[:80]))
            continue
        print("  %-22s %d" % (title, len(rows)))
        for row in rows:
            if not row.get("mac"):
                continue
            c = clients.setdefault(norm_mac(row["mac"]), {"connected": False, "last_seen": 0})
            seen = max(c["last_seen"], row.get("last_seen") or 0)
            c.update({k: v for k, v in row.items() if v not in (None, "")})
            c["last_seen"] = seen
            c["connected"] = c["connected"] or title == "connected now"
    oldest = time.time() - days * 86400
    return {m: c for m, c in clients.items() if c["connected"] or not c["last_seen"] or c["last_seen"] >= oldest}


def show(mac, c, note=""):
    seen = "connected now" if c["connected"] else ("last seen " + ago(c["last_seen"]) if c["last_seen"] else "not seen")
    print("  %-28s %s  %-18s %s" % (label(c)[:28], mac, seen, ", ".join(x for x in (
        c.get("hostname") if c.get("hostname") != label(c) else None, c.get("oui"),
        c.get("essid") or c.get("last_connection_network_name"),
        "private MAC" if is_randomised(mac) else None, note) if x)))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("names", nargs="+", help="people to look for")
    parser.add_argument("--days", type=int, default=365, help="how far back to look (default 365)")
    parser.add_argument("--all", action="store_true", help="also list every client that matched nobody")
    args = parser.parse_args()

    api = UniFi()
    print("UniFi %s  site %s  auth: %s" % (HOST, SITE, api.login()))
    clients = collect(api, args.days)
    if not clients:
        sys.exit("The gateway returned no clients")
    ordered = sorted(clients.items(), key=lambda kv: (not kv[1]["connected"], -kv[1]["last_seen"]))

    matched, missing, people = set(), [], []
    for person in args.names:
        print("\n%s" % person)
        hits = [(m, c, how) for m, c in ordered for how in [match(c, person)] if how]
        hits.sort(key=lambda h: h[2] != "name")
        for m, c, how in hits:
            show(m, c, "similar name" if how == "variant" else "")
            matched.add(m)
        if not hits:
            print("  nothing found")
            missing.append(person)
            continue
        # Suggest likely phones only: a laptop or speaker left at home would always say "home".
        phones = [(m, c) for m, c, how in hits if how == "name" and PHONE.search(" ".join(texts(c)))]
        if phones:
            people.append({"name": person, "letter": person[:1].upper(), "macs": [m for m, _ in phones],
                           "client_names": sorted({label(c) for _, c in phones if label(c) != "(no name)"})})

    rest = [(m, c) for m, c in ordered if m not in matched]
    recent = time.time() - PHONE_DAYS * 86400
    if missing:
        print("\nPossible phones matching nobody, last %d days (for %s?)" % (PHONE_DAYS, ", ".join(missing)))
        found = [(m, c) for m, c in rest if (c["connected"] or c["last_seen"] >= recent)
                 and not c.get("is_wired") and (is_randomised(m) or PHONE.search(" ".join(texts(c))))]
        for m, c in found:
            show(m, c)
        if not found:
            print("  none")
    if args.all:
        print("\nEvery other client")
        for m, c in rest:
            show(m, c)
    if people:
        print("\nSuggested entries for manager/presence.json. Check them first, and keep only the phone each")
        print("person carries:")
        print(",\n".join("    " + json.dumps(p) for p in people))


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, requests.RequestException) as exc:
        sys.exit("ERROR: %s" % exc)
