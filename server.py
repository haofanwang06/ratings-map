"""FotMob ratings map: a small local app.

    python server.py            # then open http://127.0.0.1:8765
    python server.py 9000       # another port

Pick a day on the page. The server reads that day's matches from FotMob's
public web pages, keeps every player rating, and the page draws them on a map.

How it gets the data
    FotMob's JSON API (/api/...) now needs a signed request and is off limits in
    robots.txt, so this does not use it. It reads the same public pages a
    browser does:
      1. each league's fixtures page  -> which matches were played on the day
      2. each match page              -> line-ups, ratings, ages, stadium
    Both pages carry their data in a <script id="__NEXT_DATA__"> block.

FotMob's terms restrict automated and commercial use. Keep this to internal
research, and leave the request rate (WORKERS, PAUSE) gentle.

Python 3.9+. Nothing to install.
"""

import gzip
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
DAYS = ROOT / "data" / "days"
MATCH_CACHE = ROOT / "cache" / "matches"
LEAGUE_CACHE = ROOT / "cache" / "leagues"
# Match files saved by the older tools in this folder. Read, never written.
OLD_CACHES = [ROOT.parent / "performance-map" / "cache", ROOT.parent / "fotmob-radar" / "cache"]

SITE = "https://www.fotmob.com"
HEADERS = {"User-Agent": "Mozilla/5.0 (RisingBallersRadar)", "Accept-Encoding": "gzip"}
WORKERS = 4            # pages fetched at once
PAUSE = 0.2            # seconds each worker waits before a request
LEAGUE_TTL = 6 * 3600  # how long a league's fixture list is trusted
LIVE_TTL = 5 * 60      # the same, for today and yesterday
NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)

REGIONS = {
    "Europe": "ALB AND ARM AUT AZE BEL BIH BLR BUL CRO CYP CZE DEN ENG ESP EST FIN FRA FRO GEO GER GIB GRE HUN "
              "IRL ISL ISR ITA KAZ KOS KVX LAT LIE LTU LUX MDA MKD MLT MNE NED NIR NOR POL POR ROU RUS SCO SMR "
              "SRB SUI SVK SVN SWE TUR UKR WAL",
    "North America": "CAN CRC CUB DOM GUA HAI HON JAM MEX NCA PAN SLV TRI USA",
    "South America": "ARG BOL BRA CHI COL ECU PAR PER URU VEN",
    "Asia": "BAN BHR CAM CHN HKG IDN IND IRN IRQ JOR JPN KOR KSA KUW LBN MAS OMA PHI QAT SIN SYR THA UAE UZB VIE",
    "Africa": "ALG ANG CIV CMR COD EGY ETH GHA KEN MAR NGA RSA SEN TAN TUN UGA ZAM ZIM",
    "Oceania": "AUS FIJ NZL",
}
REGION_OF = {code: region for region, codes in REGIONS.items() for code in codes.split()}


def region_of(ccode):
    if not ccode or ccode.startswith("INT"):
        return "International"
    return REGION_OF.get(ccode, "Other")


def save(path, value):
    # Write to a temporary file first, so a crash can't leave half a file behind.
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp%d" % threading.get_ident())
    tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def load(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


class Refused(Exception):
    """FotMob answered, but would not give us the page."""


def page_props(path, retries=3):
    """The data block of a fotmob.com page, or None if the page doesn't exist."""
    for attempt in range(retries):
        time.sleep(PAUSE)
        try:
            req = urllib.request.Request(SITE + path, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=40) as r:
                body = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
            m = NEXT_DATA.search(body.decode("utf-8", "replace"))
            return json.loads(m.group(1))["props"]["pageProps"] if m else None
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code in (401, 403) or attempt == retries - 1:
                raise Refused(f"FotMob answered {e.code} for {path}")
            time.sleep(3 * (attempt + 1))  # 429 or a server error: wait, try again
        except (OSError, ValueError) as e:
            if attempt == retries - 1:
                raise Refused(f"Could not read {path}: {e}")
            time.sleep(2 * (attempt + 1))


# ---------- leagues: which matches were played on the day ----------

def league_fixtures(league, max_age=LEAGUE_TTL):
    path = LEAGUE_CACHE / f"{league['id']}.json"
    cached = load(path)
    if cached and time.time() - cached["fetched"] < max_age:
        return cached
    props = page_props(f"/leagues/{league['id']}/fixtures")
    details = (props or {}).get("details") or {}
    out = {
        "fetched": time.time(),
        "id": league["id"],
        "name": details.get("name") or league["name"],
        "country": details.get("country") or league.get("country"),
        "matches": [
            {"id": str(m["id"]), "utc": m["status"].get("utcTime") or "",
             "finished": bool(m["status"].get("finished")), "cancelled": bool(m["status"].get("cancelled")),
             "home": m["home"]["name"], "away": m["away"]["name"]}
            for m in ((props or {}).get("fixtures") or {}).get("allMatches") or [] if m.get("status")
        ],
    }
    save(path, out)
    return out


# ---------- matches: the ratings ----------

def match_details(match_id):
    for folder in OLD_CACHES:
        old = load(folder / f"{match_id}.json")
        if isinstance(old, dict) and old.get("general"):
            return old
    return page_props(f"/match/{match_id}")


def performances(details, league):
    content = details.get("content") or {}
    lineup = content.get("lineup") or {}
    home, away = lineup.get("homeTeam"), lineup.get("awayTeam")
    if not home or not away:
        return []
    general = details["general"]
    stadium = ((content.get("matchFacts") or {}).get("infoBox") or {}).get("Stadium") or {}
    teams = details["header"]["teams"]
    goals = {home["id"]: teams[0].get("score"), away["id"]: teams[1].get("score")}
    ccode = league["country"] or general.get("countryCode")
    out = []
    for team, opp in ((home, away), (away, home)):
        for is_sub, players in ((False, team.get("starters") or []), (True, team.get("subs") or [])):
            for p in players:
                perf = p.get("performance") or {}
                if perf.get("rating") is None:
                    continue
                events = Counter(e.get("type") for e in perf.get("events") or [])
                out.append({
                    "key": f'{general["matchId"]}:{p["id"]}',
                    "playerId": p["id"],
                    "name": p.get("name"),
                    "age": p.get("age"),
                    "nat": p.get("countryName"),
                    "natCode": p.get("countryCode"),
                    "value": p.get("marketValue"),
                    "rating": perf["rating"],
                    "goals": events.get("goal", 0),
                    "assists": events.get("assist", 0),
                    "sub": is_sub,
                    "team": team.get("name"),
                    "teamId": team.get("id"),
                    "opp": opp.get("name"),
                    "home": team is home,
                    # Score from this player's side: an away win reads 3-0, not 0-3.
                    "score": f'{goals[team["id"]]}-{goals[opp["id"]]}',
                    "league": league["name"],
                    "leagueId": league["id"],
                    "country": ccode,
                    "region": region_of(ccode),
                    "stadium": stadium.get("name"),
                    "city": stadium.get("city"),
                    "lat": stadium.get("lat"),
                    "lon": stadium.get("long"),
                    "matchId": str(general["matchId"]),
                    "kickoff": general.get("matchTimeUTCDate"),
                })
    return out


def match_performances(match, league):
    """Ratings for one finished match, from the cache when we already have them."""
    path = MATCH_CACHE / f"{match['id']}.json"
    cached = load(path)
    if cached is not None:
        return cached
    details = match_details(match["id"])
    perfs = performances(details, league) if details and details.get("general") else []
    # Ratings can arrive a while after the whistle, so an empty answer for a
    # recent match isn't final.
    age = time.time() - datetime.fromisoformat(match["utc"].replace("Z", "+00:00")).timestamp()
    if perfs or age > 8 * 3600:
        save(path, perfs)
    return perfs


# ---------- one day ----------

JOBS = {}  # date -> {"state", "phase", "done", "total", "error"}
JOBS_LOCK = threading.Lock()


def scrape_day(day, force):
    job = JOBS[day]
    try:
        leagues = load(ROOT / "leagues.json")
        # Today and yesterday are still changing (games finishing, late
        # results), so their fixture lists go stale in minutes, not hours.
        recent = day >= (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
        max_age = 0 if force else LIVE_TTL if recent else LEAGUE_TTL
        job.update(phase="Checking leagues", done=0, total=len(leagues))
        fixtures, failed = [], 0

        def one_league(league):
            try:
                return league_fixtures(league, max_age)
            except Refused as e:
                print("  !", e, file=sys.stderr)
                return None
            finally:
                job["done"] += 1

        with ThreadPoolExecutor(WORKERS) as pool:
            for result in pool.map(one_league, leagues):
                if result is None:
                    failed += 1
                else:
                    fixtures.append(result)
        if failed > len(leagues) / 2:
            raise Refused("FotMob refused most requests. Wait a while and try again.")

        todo = [(m, lg) for lg in fixtures for m in lg["matches"] if m["utc"][:10] == day and not m["cancelled"]]
        finished = [(m, lg) for m, lg in todo if m["finished"]]
        job.update(phase="Reading matches", done=0, total=len(finished))
        perfs, rated, failed = [], 0, 0

        def one_match(pair):
            try:
                return match_performances(*pair)
            except Refused as e:
                print("  !", e, file=sys.stderr)
                return None
            finally:
                job["done"] += 1

        with ThreadPoolExecutor(WORKERS) as pool:
            for result in pool.map(one_match, finished):
                if result is None:
                    failed += 1
                elif result:
                    rated += 1
                    perfs.extend(result)
        if finished and failed > len(finished) / 2:
            raise Refused("FotMob refused most match pages. Wait a while and try again.")

        perfs.sort(key=lambda p: -p["rating"])
        save(DAYS / f"{day}.json", {
            "date": day,
            "scrapedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "matches": {"scheduled": len(todo), "finished": len(finished), "rated": rated, "failed": failed},
            # Kick-off times of the games not finished yet, soonest first.
            "toPlay": sorted(m["utc"] for m, _ in todo if not m["finished"]),
            "leaguesChecked": len(fixtures),
            # False while games are still to be played, or some pages failed.
            "complete": len(finished) == len(todo) and not failed,
            "performances": perfs,
        })
        job.update(state="done")
    except Exception as e:  # shown on the page
        job.update(state="error", error=str(e))


def start_job(day, force=False):
    with JOBS_LOCK:
        job = JOBS.get(day)
        if job and job["state"] == "running":
            return
        JOBS[day] = {"state": "running", "phase": "Starting", "done": 0, "total": 0, "error": None}
    threading.Thread(target=scrape_day, args=(day, force), daemon=True).start()


# ---------- web ----------

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(WEB), **kw)

    def log_message(self, *a):
        pass

    def send_json(self, value, code=200):
        body = json.dumps(value, ensure_ascii=False).encode("utf-8")
        if len(body) > 2000 and "gzip" in self.headers.get("Accept-Encoding", ""):
            body, zipped = gzip.compress(body, 5), True
        else:
            zipped = False
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        if zipped:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def day_param(self):
        day = (parse_qs(urlparse(self.path).query).get("date") or [""])[0]
        try:
            datetime.strptime(day, "%Y-%m-%d")
        except ValueError:
            return None
        today = datetime.now(timezone.utc).date() + timedelta(days=1)
        return day if day <= today.isoformat() else None

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/api/day":
            day = self.day_param()
            if not day:
                return self.send_json({"error": "Pick a date that isn't in the future."}, 400)
            job = JOBS.get(day)
            if job and job["state"] == "running":
                return self.send_json({"date": day, "job": job})
            return self.send_json({"date": day, "job": job, "day": load(DAYS / f"{day}.json")})
        if url.path == "/api/days":
            return self.send_json(sorted(p.stem for p in DAYS.glob("*.json")) if DAYS.exists() else [])
        super().do_GET()

    def do_POST(self):
        if urlparse(self.path).path != "/api/scrape":
            return self.send_json({"error": "Not found"}, 404)
        day = self.day_param()
        if not day:
            return self.send_json({"error": "Pick a date that isn't in the future."}, 400)
        start_job(day, force="force=1" in self.path)
        self.send_json({"date": day, "job": JOBS[day]})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Ratings map: http://127.0.0.1:{port}   (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
