"""Slack alerts for standout young players. Called by build_site.py.

Each entry in ALERTS is its own alert with its own Slack message. A run posts
one message per alert, listing the players that alert hasn't announced before.

The webhook address comes from the SLACK_WEBHOOK_URL setting (a repository
secret on GitHub). An alert can go to a different channel by giving it its own
secret, named in "webhook" below. With no address nothing is sent, and what
would have been sent is printed instead.
"""

import json
import os
import urllib.request

import server

# "country" is FotMob's three-letter code. A player matches a country alert if
# it is their nationality OR the country of the league the match was in.
ALERTS = [
    {"id": "u23", "title": "U23 rated 9.0+", "min": 9.0, "under": 23},
    {"id": "idn", "title": "Indonesia: U23 rated 8.5+", "min": 8.5, "under": 23, "country": "IDN",
     "webhook": "SLACK_WEBHOOK_URL_INDONESIA"},
    {"id": "nga", "title": "Nigeria: U23 rated 8.5+", "min": 8.5, "under": 23, "country": "NGA",
     "webhook": "SLACK_WEBHOOK_URL_NIGERIA"},
    {"id": "usa", "title": "USA: U23 rated 8.5+", "min": 8.5, "under": 23, "country": "USA",
     "webhook": "SLACK_WEBHOOK_URL_USA"},
]
SEEN = server.ROOT / "data" / "alerted.json"   # who has been announced -> match day
FOREVER = "9999-12-31"


def esc(s):
    return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def line(p):
    extras = [f"{p['goals']}G" if p["goals"] else "", f"{p['assists']}A" if p["assists"] else ""]
    extras = " ".join(x for x in extras if x)
    return (f"*{p['rating']:.1f}*  *{esc(p['name'])}* "
            f"({p['age']}, {esc(p['nat'])})" + (f"  ·  {extras}" if extras else "") +
            f"\n{esc(p['team'])} {p['score'].replace('-', '–')} {esc(p['opp'])}  ·  {esc(p['league'])}  ·  "
            f"<https://www.fotmob.com/players/{p['playerId']}|FotMob profile>")


def matches(alert, p):
    if p["rating"] < alert["min"] or p["age"] is None or p["age"] >= alert["under"]:
        return False
    country = alert.get("country")
    return not country or p.get("natCode") == country or p.get("country") == country


def seen_key(alert, p):
    # The first alert was the only one to begin with, so its entries have no prefix.
    return p["key"] if alert["id"] == "u23" else f'{alert["id"]}:{p["key"]}'


def post(url, text):
    req = urllib.request.Request(url, data=json.dumps({"text": text}).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30):
        pass


def run(days, keep_after):
    """Announce new standouts from these days. keep_after: forget days before this."""
    existed = SEEN.exists()
    seen = {k: d for k, d in (server.load(SEEN) or {}).items() if d >= keep_after}
    perfs = [(p, day) for day in sorted(days)
             for p in (server.load(server.DAYS / f"{day}.json") or {}).get("performances", [])]

    for alert in ALERTS:
        started = f'started:{alert["id"]}'
        # An alert's first run only notes who already qualifies, so switching
        # one on doesn't flood the channel with the last two days.
        first_run = started not in seen and not (alert["id"] == "u23" and existed)
        new = [(p, day) for p, day in perfs if matches(alert, p) and seen_key(alert, p) not in seen]
        new.sort(key=lambda x: -x[0]["rating"])
        seen[started] = FOREVER

        if first_run:
            print(f'Slack [{alert["id"]}]: first run, {len(new)} existing noted without announcing')
        elif new:
            text = f':star: *{alert["title"]}* ({len(new)})\n\n' + "\n\n".join(line(p) for p, _ in new)
            url = (os.environ.get(alert.get("webhook", ""), "") or os.environ.get("SLACK_WEBHOOK_URL", "")).strip()
            if not url:
                print(f'Slack [{alert["id"]}]: no webhook set. Would have sent:\n{text}')
            else:
                try:
                    post(url, text)
                    print(f'Slack [{alert["id"]}]: announced {len(new)}')
                except OSError as e:
                    # Not marked as seen, so the next run tries again.
                    print(f'Slack [{alert["id"]}]: could not send ({e})')
                    continue
        seen.update({seen_key(alert, p): day for p, day in new})

    server.save(SEEN, seen)
