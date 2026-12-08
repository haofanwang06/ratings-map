"""Build the data files for the public site. Run by .github/workflows/update.yml.

    python build_site.py            # today and yesterday (UTC)
    python build_site.py --days 5   # the last 5 days

Fetches each day with the same code the local app uses, then copies the days
to web/data/days/ and lists them in web/data/index.json for the page to read.
"""

import argparse
import shutil
import sys
from datetime import datetime, timedelta, timezone

import alerts
import server

KEEP_DAYS = 45  # older days drop off the public site
OUT = server.WEB / "data"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=2)
    args = ap.parse_args()

    today = datetime.now(timezone.utc).date()
    wanted = {(today - timedelta(days=i)).isoformat() for i in range(args.days)}
    # Also finish off any recent day that was saved before its last game ended.
    for path in server.DAYS.glob("*.json"):
        saved = server.load(path)
        if saved and not saved.get("complete") and path.stem >= (today - timedelta(days=4)).isoformat():
            wanted.add(path.stem)

    failed = 0
    for day in sorted(wanted):
        server.JOBS[day] = {"state": "running", "phase": "", "done": 0, "total": 0, "error": None}
        server.scrape_day(day, force=False)
        job = server.JOBS[day]
        if job["state"] == "error":
            failed += 1
            print(f"{day}: FAILED, {job['error']}")
        else:
            saved = server.load(server.DAYS / f"{day}.json")
            print(f"{day}: {saved['matches']}, {len(saved['performances'])} ratings")

    cutoff = (today - timedelta(days=KEEP_DAYS)).isoformat()
    alerts.run(wanted, cutoff)
    shutil.rmtree(OUT, ignore_errors=True)
    (OUT / "days").mkdir(parents=True)
    days = []
    for path in sorted(server.DAYS.glob("*.json")):
        if path.stem < cutoff:
            path.unlink()
            continue
        shutil.copy(path, OUT / "days" / path.name)
        days.append(path.stem)
    # Kept with the site so the next run knows who has been announced already.
    shutil.copy(alerts.SEEN, OUT / "alerted.json")
    server.save(OUT / "index.json", {"days": days, "updated": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    print(f"{len(days)} days on the site")

    # If every day failed FotMob is refusing us: stop, so the site keeps what it has.
    if failed == len(wanted):
        sys.exit("Nothing could be fetched. The site was left as it was.")


if __name__ == "__main__":
    main()
