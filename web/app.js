// Ratings Map. Talks to server.py: GET /api/day?date=, POST /api/scrape?date=.

const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const colour = r => r >= 9 ? "var(--r-blue)" : r >= 7 ? "var(--r-green)" : r >= 5 ? "var(--r-orange)" : "var(--r-red)";
const badge = r => `<span class="badge" style="background:${colour(r)}">${r.toFixed(1)}</span>`;
const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const asDate = s => new Date(s + "T12:00:00");
const longDay = s => asDate(s).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric" });
const shift = (s, n) => { const d = asDate(s); d.setDate(d.getDate() + n); return iso(d); };
const initials = n => (n || "?").split(/\s+/).map(w => w[0]).slice(0, 2).join("").toUpperCase();

const REGIONS = ["All", "Europe", "North America", "South America", "Asia", "Africa", "Oceania", "International"];
// [west, south, east, north] the map zooms to when a region is picked.
const BOXES = {
  "Europe": [-12, 35, 42, 64], "North America": [-128, 8, -60, 52], "South America": [-84, -42, -34, 13],
  "Asia": [34, -8, 145, 48], "Africa": [-20, -35, 52, 37], "Oceania": [110, -47, 180, -8],
};
const AGES = [["All", 99], ["U23", 23], ["U21", 21], ["U19", 19], ["U17", 17]];
const PAGE = 150;

const today = iso(new Date());
// On your own machine server.py fetches days on request. On the public site
// there is no server: an hourly job saves each day as a file and we read that.
const HOSTED = !["localhost", "127.0.0.1"].includes(location.hostname);
const savedDays = () => fetch("data/index.json", { cache: "no-cache" }).then(r => r.ok ? r.json() : { days: [] }).catch(() => ({ days: [] }));
const state = { date: shift(today, -1), all: [], day: null, region: "All", age: 99, match: null, sort: "rating", shown: PAGE, timer: null };

// ---------- map ----------
const W = 1000, H = 520;
const svg = d3.select("#map").attr("viewBox", `0 0 ${W} ${H}`).attr("preserveAspectRatio", "xMidYMid meet");
const proj = d3.geoNaturalEarth1().fitExtent([[10, 10], [W - 10, H - 10]], { type: "Sphere" });
const geo = d3.geoPath(proj);
const g = svg.append("g");
const landG = g.append("g"), pinsG = g.append("g").attr("class", "pins");
let k = 1;
const zoom = d3.zoom().scaleExtent([1, 40]).translateExtent([[0, 0], [W, H]]).on("zoom", e => {
  k = e.transform.k; g.attr("transform", e.transform); sizePins();
});
svg.call(zoom);
$("zin").onclick = () => svg.transition().duration(250).call(zoom.scaleBy, 2);
$("zout").onclick = () => svg.transition().duration(250).call(zoom.scaleBy, .5);
$("zreset").onclick = () => zoomTo(state.region);

fetch("world.json").then(r => r.json()).then(world => {
  landG.selectAll("path").data(topojson.feature(world, world.objects.countries).features)
    .join("path").attr("class", "country").attr("d", geo);
});

function zoomTo(region) {
  const b = BOXES[region];
  if (!b) return svg.transition().duration(600).call(zoom.transform, d3.zoomIdentity);
  const [x0, y1] = proj([b[0], b[1]]), [x1, y0] = proj([b[2], b[3]]);
  const s = Math.min(40, .92 / Math.max((x1 - x0) / W, (y1 - y0) / H));
  svg.transition().duration(600).call(zoom.transform,
    d3.zoomIdentity.translate(W / 2, H / 2).scale(s).translate(-(x0 + x1) / 2, -(y0 + y1) / 2));
}

const pinR = d => (2.4 + Math.sqrt(d.players.length) * .85) / Math.pow(k, .7);
function sizePins() {
  pinsG.selectAll("circle").attr("r", pinR).attr("stroke-width", .8 / Math.pow(k, .7));
}

const tip = $("tip"), card = $("mapcard");
function showTip(e, d) {
  const p0 = d.players[0], home = p0.home ? p0.team : p0.opp, away = p0.home ? p0.opp : p0.team;
  const score = p0.home ? p0.score : p0.score.split("-").reverse().join("-");
  tip.innerHTML = `<h4>${esc(home)} ${esc(score.replace("-", "–"))} ${esc(away)}</h4>
    <p>${esc(p0.league)}${p0.stadium ? " · " + esc(p0.stadium) : ""}${p0.city ? ", " + esc(p0.city) : ""}</p>
    ${d.players.slice(0, 4).map(p => `<div class="tr">${badge(p.rating)}<span>${esc(p.name)}${p.age ? ` <span style="color:var(--muted)">${p.age}</span>` : ""}</span></div>`).join("")}
    ${d.players.length > 4 ? `<div class="more">+${d.players.length - 4} more · click to list</div>` : ""}`;
  tip.hidden = false;
  const box = card.getBoundingClientRect();
  const x = Math.min(e.clientX - box.left + 14, box.width - tip.offsetWidth - 8);
  let y = e.clientY - box.top - tip.offsetHeight - 12;
  if (y < 8) y = e.clientY - box.top + 16;
  tip.style.left = Math.max(8, x) + "px"; tip.style.top = y + "px";
}

// ---------- filters ----------
const fRating = $("rating"), fLeague = $("league"), fQ = $("q");

function passes(p, skip) {
  const q = fQ.value.trim().toLowerCase();
  return (skip === "region" || state.region === "All" || p.region === state.region)
    && (skip === "age" || state.age === 99 || (p.age != null && p.age < state.age))
    && p.rating >= +fRating.value
    && (skip === "region" || !fLeague.value || String(p.leagueId) === fLeague.value)
    && (!q || `${p.name} ${p.team} ${p.opp} ${p.league} ${p.nat}`.toLowerCase().includes(q));
}

function chips(el, items, current, pick) {
  el.innerHTML = items.map(([label, value, count]) =>
    `<button class="chip${value === current ? " on" : ""}" data-v="${esc(value)}"${count === 0 && value !== current ? " disabled" : ""}>${esc(label)}${count != null ? `<small>${count.toLocaleString()}</small>` : ""}</button>`).join("");
  el.querySelectorAll("button").forEach(b => b.onclick = () => pick(b.dataset.v));
}

function leagueOptions() {
  const keep = fLeague.value, seen = new Map();
  for (const p of state.all) {
    if (state.region === "All" || p.region === state.region) seen.set(String(p.leagueId), `${p.league}${p.country && !p.country.startsWith("INT") ? " · " + p.country : ""}`);
  }
  fLeague.innerHTML = `<option value="">All leagues (${seen.size})</option>` +
    [...seen].sort((a, b) => a[1].localeCompare(b[1])).map(([id, name]) => `<option value="${id}">${esc(name)}</option>`).join("");
  fLeague.value = seen.has(keep) ? keep : "";
}

// ---------- render ----------
function render() {
  $("rating-val").textContent = +fRating.value ? (+fRating.value).toFixed(1) + "+" : "All";

  const byRegion = d3.rollup(state.all.filter(p => passes(p, "region")), v => v.length, p => p.region);
  const total = d3.sum(byRegion.values());
  chips($("regions"), REGIONS.map(r => [r, r, r === "All" ? total : byRegion.get(r) || 0]), state.region, v => {
    state.region = v; state.match = null; leagueOptions(); zoomTo(v); reset();
  });
  chips($("ages"), AGES.map(([l, v]) => [l, v]), state.age, v => { state.age = +v; reset(); });

  const list = state.all.filter(p => passes(p));
  const matches = d3.groups(list, p => p.matchId);

  // Stats
  const top = list[0], kids = list.filter(p => p.age != null && p.age < 21);
  const young = list.filter(p => p.age != null).sort((a, b) => a.age - b.age || b.rating - a.rating)[0];
  $("stats").innerHTML = `
    <div class="stat hero"><div class="k">Top rating</div><div class="v">${top ? top.rating.toFixed(1) : "—"}</div><div class="s">${top ? esc(top.name) + " · " + esc(top.team) : "No ratings"}</div></div>
    <div class="stat"><div class="k">Ratings</div><div class="v">${list.length.toLocaleString()}</div><div class="s">${matches.length} ${matches.length === 1 ? "match" : "matches"} · avg ${list.length ? d3.mean(list, p => p.rating).toFixed(2) : "—"}</div></div>
    <div class="stat"><div class="k">Under 21</div><div class="v">${kids.length.toLocaleString()}</div><div class="s">${kids.length ? "best " + kids[0].rating.toFixed(1) + " · " + esc(kids[0].name) : "None in view"}</div></div>
    <div class="stat"><div class="k">Youngest</div><div class="v">${young ? young.age : "—"}</div><div class="s">${young ? esc(young.name) + " · " + young.rating.toFixed(1) : "No ages"}</div></div>`;

  // Pins: one per match, at its ground. state.all is sorted best first, so
  // players[0] is the best rating there.
  const pins = matches.map(([id, players]) => ({ id, players, xy: players[0].lat != null ? proj([players[0].lon, players[0].lat]) : null }))
    .filter(d => d.xy).sort((a, b) => a.players[0].rating - b.players[0].rating);
  pinsG.classed("dim", !!state.match);
  pinsG.selectAll("circle").data(pins, d => d.id).join("circle")
    .attr("class", d => "pin" + (d.id === state.match ? " on" : ""))
    .attr("cx", d => d.xy[0]).attr("cy", d => d.xy[1]).attr("fill", d => colour(d.players[0].rating))
    .on("mousemove", showTip).on("mouseleave", () => tip.hidden = true)
    .on("click", (e, d) => { state.match = state.match === d.id ? null : d.id; state.shown = PAGE; render(); });
  sizePins();

  // List
  if (state.match && !matches.some(([id]) => id === state.match)) state.match = null;
  let rows = state.match ? list.filter(p => p.matchId === state.match) : list.slice();
  if (state.sort === "age") rows = rows.filter(p => p.age != null).sort((a, b) => a.age - b.age || b.rating - a.rating);

  const venue = $("venue");
  venue.hidden = !state.match;
  if (state.match) {
    const p = rows[0] || list.find(x => x.matchId === state.match);
    venue.innerHTML = `<div><b>${esc(p.home ? p.team : p.opp)} v ${esc(p.home ? p.opp : p.team)}</b><span>${esc(p.stadium || p.league)}${p.city ? ", " + esc(p.city) : ""}</span></div><button id="venue-x">Show all</button>`;
    $("venue-x").onclick = () => { state.match = null; render(); };
  }
  $("list-title").textContent = state.match ? "Match ratings" : "Players";
  $("list-sub").textContent = `${rows.length.toLocaleString()} ${rows.length === 1 ? "rating" : "ratings"}${state.region !== "All" ? " · " + state.region : ""}${state.age !== 99 ? " · U" + state.age : ""}`;

  const el = $("list");
  if (!rows.length) {
    el.innerHTML = `<div class="empty">${state.all.length ? "No players match these filters. Lower the rating or widen the age group." : "No ratings for this day."}</div>`;
    return;
  }
  el.innerHTML = rows.slice(0, state.shown).map((p, i) => `
    <a class="row" href="https://www.fotmob.com/players/${p.playerId}" target="_blank" rel="noopener" title="Open ${esc(p.name)} on FotMob">
      <span class="n">${i + 1}</span>
      <span class="face">${esc(initials(p.name))}</span>
      <span class="who">
        <span class="name">${esc(p.name)}${p.goals || p.assists ? `<em>${[p.goals ? p.goals + "G" : "", p.assists ? p.assists + "A" : ""].filter(Boolean).join(" ")}</em>` : ""}</span>
        <span class="meta" style="display:block">${esc(p.team)} ${esc(p.score.replace("-", "–"))} ${esc(p.opp)}</span>
        <span class="meta" style="display:block">${esc(p.league)}${p.nat ? " · " + esc(p.nat) : ""}${p.sub ? " · Sub" : ""}</span>
      </span>
      <span class="end">${badge(p.rating)}<span class="age">${p.age != null ? p.age + " yrs" : ""}</span></span>
    </a>`).join("") +
    (rows.length > state.shown ? `<button class="btn more-btn" id="more">Show ${Math.min(PAGE, rows.length - state.shown)} more</button>` : "");
  if ($("more")) $("more").onclick = () => { state.shown += PAGE; render(); };
}

function reset() { state.shown = PAGE; $("list").scrollTop = 0; render(); }

// ---------- loading a day ----------
function overlay(title, text, { progress = null, button = null } = {}) {
  $("overlay").hidden = !title;
  if (!title) return;
  $("ov-title").textContent = title; $("ov-text").textContent = text;
  $("ov-bar").hidden = progress == null;
  if (progress != null) $("ov-bar").firstElementChild.style.width = Math.round(progress * 100) + "%";
  $("ov-btn").hidden = !button;
  if (button) { $("ov-btn").textContent = button[0]; $("ov-btn").onclick = button[1]; }
}

function setData(day) {
  state.day = day; state.all = day ? day.performances : []; state.match = null;
  leagueOptions(); reset();
  $("refresh").hidden = !day || HOSTED;
  clearTimeout(state.auto);
  if (!day) { $("progress").hidden = true; return $("status").textContent = ""; }
  const m = day.matches, when = new Date(day.scrapedAt).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  $("status").textContent = `${m.rated} rated matches of ${m.scheduled}${m.failed ? ` · ${m.failed} failed` : ""} · fetched ${when}`;
  // A day still being played: say how far through it is, and keep it fresh.
  const left = (day.toPlay || []).length, note = $("progress");
  note.hidden = !left;
  if (left) {
    const now = new Date().toISOString(), next = day.toPlay.find(t => t > now);
    const live = day.toPlay.filter(t => t <= now).length;
    note.innerHTML = `<b>Day in progress.</b> ${m.finished} of ${m.scheduled} matches finished${live ? `, ${live} being played` : ""}${next ? `, next kick-off ${new Date(next).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}` : ""}. Ratings appear after full time; this updates ${HOSTED ? "about once an hour" : "every 10 minutes"}.`;
    clearTimeout(state.auto);
    state.auto = setTimeout(() => { if (state.date === day.date) scrape(false); }, 10 * 60 * 1000);
  }
}

async function scrape(force) {
  if (HOSTED) return poll();
  await fetch(`/api/scrape?date=${state.date}${force ? "&force=1" : ""}`, { method: "POST" });
  poll();
}

async function poll() {
  clearTimeout(state.timer);
  const date = state.date;
  let res;
  if (HOSTED) {
    const r = await fetch(`data/days/${date}.json`, { cache: "no-cache" }).catch(() => null);
    if (date !== state.date) return;
    if (!r || !r.ok) {
      setData(null);
      const days = (await savedDays()).days, latest = days[days.length - 1];
      if (date !== state.date) return;
      return overlay("Not saved", latest ? `This site keeps ${days.length} recent days. The latest is ${longDay(latest)}.` : "No days have been saved yet. Check back within the hour.",
        latest ? { button: ["Go to latest day", () => go(latest)] } : {});
    }
    res = { day: await r.json() };
  } else try {
    res = await (await fetch(`/api/day?date=${date}`)).json();
  } catch {
    return overlay("Can't reach the app", "Start it again with: python server.py", { button: ["Try again", poll] });
  }
  if (date !== state.date) return;
  const job = res.job;
  if (job && job.state === "running") {
    if (state.day) { $("status").textContent = `Updating: ${job.phase.toLowerCase()} ${job.done} of ${job.total}`; state.timer = setTimeout(poll, 900); return; }
    setData(null);
    overlay(`Fetching ${longDay(date)}`, job.total ? `${job.phase}: ${job.done} of ${job.total}` : "Starting",
      // The league check is roughly the first third of the wait.
      { progress: !job.total ? 0 : job.phase === "Checking leagues" ? .3 * job.done / job.total : .3 + .7 * job.done / job.total });
    state.timer = setTimeout(poll, 900);
    return;
  }
  if (job && job.state === "error" && !res.day) {
    setData(null);
    return overlay("Couldn't fetch this day", job.error, { button: ["Try again", () => scrape(true)] });
  }
  if (!res.day) {
    setData(null);
    if (date > today) return overlay("Nothing yet", "This day hasn't been played.");
    return scrape(false);  // first visit to this day: fetch it
  }
  setData(res.day);
  if (!res.day.performances.length) {
    return overlay("No ratings", `FotMob had no rated matches in the tracked leagues on ${longDay(date)}.`, HOSTED ? {} : { button: ["Check again", () => scrape(true)] });
  }
  overlay(null);
}

function go(date) {
  if (date > today) return;
  state.date = date; state.day = null;
  $("date").value = date; $("date").max = today;
  $("date-label").textContent = date === today ? "Today" : date === shift(today, -1) ? "Yesterday · " + asDate(date).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : longDay(date);
  $("next").disabled = date >= today;
  $("hero-date").textContent = `${date.slice(8)}.${date.slice(5, 7)}.${date.slice(2, 4)}`;
  $("hero-eyebrow").textContent = "Matchday · " + asDate(date).toLocaleDateString(undefined, { weekday: "long" });
  history.replaceState(null, "", "#" + date);
  poll();
}

$("prev").onclick = () => go(shift(state.date, -1));
$("next").onclick = () => go(shift(state.date, 1));
$("date").onchange = e => e.target.value && go(e.target.value);
$("date").onclick = e => e.target.showPicker && e.target.showPicker();
$("refresh").onclick = () => scrape(true);
[fRating, fQ].forEach(el => el.addEventListener("input", reset));
fLeague.addEventListener("change", reset);
document.querySelectorAll(".sort button").forEach(b => b.onclick = () => {
  state.sort = b.dataset.sort;
  document.querySelectorAll(".sort button").forEach(x => x.classList.toggle("on", x === b));
  reset();
});

render();
const linked = /^#\d{4}-\d\d-\d\d$/.test(location.hash) && location.hash.slice(1) <= today ? location.hash.slice(1) : null;
if (linked || !HOSTED) go(linked || state.date);
else savedDays().then(({ days }) => go(days.length ? days[days.length - 1] : state.date));  // open on the newest saved day
