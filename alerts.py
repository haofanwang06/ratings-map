"""Slack alert for standout young players. Called by build_site.py.

Posts one message listing every player under MAX_AGE rated MIN_RATING or
higher that hasn't been announced before. The webhook address comes from the
SLACK_WEBHOOK_URL setting (a repository secret on GitHub); without it nothing
is sent, and what would have been sent is printed instead.
"""

import json
import os
import urllib.request

import server

MIN_RATING = 9.0
MAX_AGE = 23     # under 23
SEEN = server.ROOT / "data" / "alerted.json"   # performance key -> match day
SITE = "https://haofanwang06.github.io/ratings-map/"


def esc(s):
    return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def line(p, day):
    extras = [f"{p['goals']}G" if p["goals"] else "", f"{p['assists']}A" if p["assists"] else ""]
    extras = " ".join(x for x in extras if x)
    return (f"*{p['rating']:.1f}*  <https://www.fotmob.com/players/{p['playerId']}|{esc(p['name'])}> "
            f"({p['age']}, {esc(p['nat'])})" + (f"  ·  {extras}" if extras else "") +
            f"\n{esc(p['team'])} {p['score'].replace('-', '–')} {esc(p['opp'])}  ·  {esc(p['league'])}  ·  <{SITE}#{day}|map>")


def standouts(day):
    saved = server.load(server.DAYS / f"{day}.json") or {}
    return [p for p in saved.get("performances", [])
            if p["rating"] >= MIN_RATING and p["age"] is not None and p["age"] < MAX_AGE]


def run(days, keep_after):
    """Announce new standouts from these days. keep_after: forget days before this."""
    first_run = not SEEN.exists()
    seen = {k: d for k, d in (server.load(SEEN) or {}).items() if d >= keep_after}
    new = [(p, day) for day in sorted(days) for p in standouts(day) if p["key"] not in seen]
    new.sort(key=lambda x: -x[0]["rating"])
    url = os.environ.get("SLACK_WEBHOOK_URL", "").strip()

    if new and not first_run:
        title = f":star: *{len(new)} U{MAX_AGE} {'player' if len(new) == 1 else 'players'} rated {MIN_RATING:.1f}+*"
        text = title + "\n\n" + "\n\n".join(line(p, day) for p, day in new)
        if url:
            req = urllib.request.Request(url, data=json.dumps({"text": text}).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=30):
                    print(f"Slack: announced {len(new)}")
            except OSError as e:
                # Not marked as seen, so the next run tries again.
                print(f"Slack: could not send ({e})")
                return
        else:
            print("Slack: SLACK_WEBHOOK_URL is not set. Would have sent:\n" + text)
    elif first_run:
        # Don't announce the backlog the first time this runs.
        print(f"Slack: first run, {len(new)} existing standouts noted without announcing")

    seen.update({p["key"]: day for p, day in new})
    server.save(SEEN, seen)
