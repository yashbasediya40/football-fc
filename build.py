#!/usr/bin/env python3
"""Build Football FC as a static website that Google can index.

1. Reads index.html (the app) and its settings block (#ffc-config).
2. Fetches ESPN's public football feed: fixtures and results for about ten days,
   league tables, and match details for games around today.
3. Writes a real page for the home page, every league, league table and match.
   Each has its own title, description, link-preview tags (WhatsApp, Facebook, X),
   structured data and readable content. In the browser the live app takes over,
   so scores still update every 30 seconds.
4. Writes sitemap.xml, robots.txt and 404.html (the app, for any other address).

Usage:
  python build.py --site-url https://footballfc.in
  python build.py --site-url https://yourname.github.io/football-fc --out dist
Upload the output folder to any static host. Re-run every 15-30 minutes to keep
pages fresh (.github/workflows/deploy.yml does this on GitHub Pages).
Only the Python standard library is needed.
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import html
import json
import os
import re
import shutil
import sys
import time
import unicodedata
import urllib.request
from urllib.parse import urlsplit

ROOT = os.path.dirname(os.path.abspath(__file__))
API = "https://site.api.espn.com/apis/site/v2/sports/soccer"
API2 = "https://site.api.espn.com/apis/v2/sports/soccer"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30), "IST")   # India has no daylight saving
UA = "Mozilla/5.0 (compatible; FootballFC-build/1.0)"
DAYS_BACK, DAYS_AHEAD = 3, 7          # fixtures/results window for match pages
DETAIL_HOURS = (-48, 30)              # fetch lineups/H2H/form for games in this window around now
MAX_DETAILS = 60
ASSETS = ["sw.js", "manifest.webmanifest", "icons"]


def esc(s):
    return html.escape("" if s is None else str(s), quote=True)


def kebab(s):
    """URL slug. Must match kebab() in index.html."""
    s = unicodedata.normalize("NFKD", "" if s is None else str(s))
    s = re.sub(r"[̀-ͯ]", "", s).lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def get(url, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:   # network blips: retry with a short back-off
            last = e
            time.sleep(1 + 2 * i)
    raise last


def fetch_all(urls, workers=8):
    """{key: url} -> ({key: json}, [failed keys])"""
    out, failed = {}, []
    with cf.ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(get, u): k for k, u in urls.items()}
        for f in cf.as_completed(futs):
            k = futs[f]
            try:
                out[k] = f.result()
            except Exception as e:
                failed.append(k)
                print(f"  ! {k}: {e}", file=sys.stderr)
    return out, failed


# ---------- reading ESPN data ----------
def when(e):
    return dt.datetime.fromisoformat(e["date"].replace("Z", "+00:00"))


def ist(e):
    return when(e).astimezone(IST)


def fmt_time(t):
    return t.strftime("%I:%M %p").lstrip("0")            # 7:30 PM


def fmt_day(t):
    return t.strftime("%a %d %b").replace(" 0", " ")     # Sat 6 Dec


def fmt_long_day(t):
    return t.strftime("%A %d %B %Y").replace(" 0", " ")  # Saturday 6 December 2026


def state_of(e):
    return e["status"]["type"]["state"]                  # pre / in / post


def postponed(e):
    return bool(re.search(r"postpon|cancel|suspend|abandon", e["status"]["type"].get("description", ""), re.I))


def sides(e):
    c = e["competitions"][0]
    h = next(x for x in c["competitors"] if x["homeAway"] == "home")
    a = next(x for x in c["competitors"] if x["homeAway"] == "away")
    return h, a, c


def names(e):
    h, a, _ = sides(e)
    return h["team"]["displayName"], a["team"]["displayName"]


def match_path(lg, e):
    hn, an = names(e)
    return f"{lg['path']}/{kebab(hn)}-vs-{kebab(an)}-{e['id']}/"


def score(e):
    h, a, _ = sides(e)
    return f"{h.get('score') or 0}–{a.get('score') or 0}"


def goals(e):
    h, a, c = sides(e)
    out = []
    for d in c.get("details") or []:
        if not d.get("scoringPlay"):
            continue
        who = ((d.get("athletesInvolved") or [{}])[0] or {}).get("displayName") or "Goal"
        team = h if (d.get("team") or {}).get("id") == h["team"]["id"] else a
        tag = " (pen)" if d.get("penaltyKick") else " (own goal)" if d.get("ownGoal") else ""
        out.append(((d.get("clock") or {}).get("displayValue", ""), who + tag, team["team"]["displayName"]))
    return out


def watch_text(lg):
    w = lg.get("watch") or {}
    parts = []
    if w.get("free"):
        parts.append(f"{w['free']} (free)")
    if w.get("app"):
        parts.append(f"{w['app']} (streaming)")
    if w.get("tv"):
        parts.append(f"{w['tv']} (TV)")
    return ", ".join(parts)


# ---------- HTML pieces ----------
class Site:
    def __init__(self, url, base_path, tpl):
        self.url, self.base, self.tpl = url, base_path, tpl
        self.og_image = f"{url}/icons/og-image.jpg"   # 1200x630, kept under WhatsApp's ~300 KB preview limit
        self.pages = []          # (path, lastmod, indexable)

    def abs(self, path):
        return f"{self.url}/{path}"

    def a(self, path, text):
        return f'<a href="{esc(self.base + path)}" data-nav="{esc(path)}">{esc(text)}</a>'

    def render(self, path, title, desc, body, jsonld=(), noindex=False, og_type="website"):
        url = self.abs(path)
        head = [f'<link rel="canonical" href="{esc(url)}">']
        if noindex:
            head.append('<meta name="robots" content="noindex">')
        head += [
            '<meta property="og:site_name" content="Football FC">',
            f'<meta property="og:type" content="{og_type}">',
            f'<meta property="og:title" content="{esc(title)}">',
            f'<meta property="og:description" content="{esc(desc)}">',
            f'<meta property="og:url" content="{esc(url)}">',
            f'<meta property="og:image" content="{esc(self.og_image)}">',
            '<meta property="og:image:type" content="image/jpeg">',
            '<meta property="og:image:width" content="1200">',
            '<meta property="og:image:height" content="630">',
            '<meta property="og:locale" content="en_IN">',
            '<meta name="twitter:card" content="summary_large_image">',
            f'<meta name="twitter:title" content="{esc(title)}">',
            f'<meta name="twitter:description" content="{esc(desc)}">',
            f'<meta name="twitter:image" content="{esc(self.og_image)}">',
        ]
        for j in jsonld:
            head.append('<script type="application/ld+json">' + json.dumps(j, ensure_ascii=False).replace("</", "<\\/") + "</script>")
        page, n = re.subn(r'<meta name="ffc-base"[^>]*>\s*<!--.*?-->\s*<script id="ffc-base">.*?</script>',
                          lambda m: f'<base href="{esc(self.base)}">', self.tpl, count=1, flags=re.S)
        if n != 1:
            sys.exit("index.html: could not find the ffc-base block to replace")
        page = re.sub(r"<title>.*?</title>", lambda m: f"<title>{esc(title)}</title>", page, count=1, flags=re.S)
        page = re.sub(r'<meta name="description" content="[^"]*">', lambda m: f'<meta name="description" content="{esc(desc)}">', page, count=1)
        if "<!--SEO:HEAD-->" not in page or "<!--SEO:BODY-->" not in page:
            sys.exit("index.html: the <!--SEO:HEAD--> / <!--SEO:BODY--> markers are missing")
        return page.replace("<!--SEO:HEAD-->", "\n".join(head), 1).replace("<!--SEO:BODY-->", body, 1)


def crumbs(site, items):
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n, "item": site.abs(p)} for i, (n, p) in enumerate(items)]}


def match_li(site, lg, e):
    hn, an = names(e)
    st = state_of(e)
    if st == "pre":
        text, meta = f"{hn} vs {an}", ("Postponed" if postponed(e) else f"{fmt_day(ist(e))}, {fmt_time(ist(e))} IST")
    elif st == "in":
        text, meta = f"{hn} {score(e)} {an}", f"LIVE {e['status'].get('displayClock', '')}".strip()
    else:
        text, meta = f"{hn} {score(e)} {an}", f"{e['status']['type'].get('shortDetail') or 'FT'} · {fmt_day(ist(e))}"
    return f'<li>{site.a(match_path(lg, e), text)} <span class="k">{esc(meta)}</span></li>'


def standings_rows(table_json):
    groups = []
    for g in table_json.get("children") or []:
        rows = []
        for en in (g.get("standings") or {}).get("entries") or []:
            s = {x.get("name"): x.get("displayValue", "") for x in en.get("stats") or []}
            note = (en.get("note") or {}).get("description", "")
            try:
                rank = int(s.get("rank") or 99)
            except ValueError:
                rank = 99
            rows.append((rank, (en.get("team") or {}).get("displayName", ""), s, note))
        rows.sort(key=lambda r: r[0])
        season = (g.get("standings") or {}).get("seasonDisplayName", "")
        groups.append((g.get("name", ""), season, rows))
    return groups


def season_of(table_json):
    for _, season, _ in standings_rows(table_json):
        m = re.search(r"\d{4}-\d{2,4}", season or "")
        if m:
            return m.group(0)
    return ""


# ---------- pages ----------
def page_match(site, lg, e, d, built):
    hn, an = names(e)
    h, a, c = sides(e)
    st, path, t = state_of(e), match_path(lg, e), ist(e)
    venue = (d or {}).get("gameInfo", {}).get("venue") or c.get("venue") or {}
    vtxt = venue.get("fullName", "") + (f", {venue['address']['city']}" if (venue.get("address") or {}).get("city") else "")
    wt = watch_text(lg)
    gl = goals(e)
    if st == "pre":
        title = f"{hn} vs {an}: {fmt_day(t)}, {fmt_time(t)} IST, where to watch in India · Football FC"
        desc = f"{hn} vs {an} in the {lg['name']} on {fmt_long_day(t)} at {fmt_time(t)} IST{', ' + vtxt if vtxt else ''}." \
               + (f" Watch in India on {wt}." if wt else "") + " Lineups, head to head and form on Football FC."
        line = f"Kick-off: {fmt_long_day(t)}, {fmt_time(t)} IST" if not postponed(e) else "Postponed"
    else:
        live = st == "in"
        title = f"{hn} {score(e)} {an}{' (live)' if live else ''}: {lg['name']} {'live score' if live else 'result'} · Football FC"
        scorers = "; ".join(f"{w} {m}" for m, w, _ in gl)
        desc = (f"Live: {hn} {score(e)} {an} ({e['status'].get('displayClock', '')})." if live else f"Full time: {hn} {score(e)} {an}.") \
               + (f" Goals: {scorers}." if scorers else "") + " Lineups, stats and head to head on Football FC."
        line = (f"LIVE {e['status'].get('displayClock', '')}: " if live else "Full time: ") + f"{hn} {score(e)} {an}"
    parts = [f'<p class="k">{site.a(lg["path"] + "/", lg["name"])} · {esc(fmt_long_day(t))}, {esc(fmt_time(t))} IST</p>',
             f"<h1>{esc(hn)} vs {esc(an)}</h1>", f'<p class="score">{esc(line)}</p>']
    if vtxt:
        parts.append(f"<p>Stadium: {esc(vtxt)}</p>")
    if wt and st != "post":
        parts.append(f"<p>Where to watch in India: {esc(wt)}.</p>")
    if gl:
        parts.append("<h2>Goals</h2><ul>" + "".join(f"<li>{esc(m)} {esc(w)} ({esc(team)})</li>" for m, w, team in gl) + "</ul>")
    if d:
        rosters = d.get("rosters") or []
        if any(r.get("roster") for r in rosters):
            parts.append("<h2>Lineups</h2>")
            for r in sorted(rosters, key=lambda r: r.get("homeAway") != "home"):
                xi = [p for p in r.get("roster") or [] if p.get("starter")]
                bench = [p for p in r.get("roster") or [] if not p.get("starter")]
                nm = (r.get("team") or {}).get("displayName", "")
                parts.append(f"<p><b>{esc(nm)}</b>{' (' + esc(r['formation']) + ')' if r.get('formation') else ''}: "
                             + esc(", ".join(f"{p.get('jersey', '')} {(p.get('athlete') or {}).get('displayName', '')}".strip() for p in xi)) + "</p>")
                if bench:
                    parts.append(f'<p class="k">Substitutes: {esc(", ".join((p.get("athlete") or {}).get("displayName", "") for p in bench))}</p>')
        teams = (d.get("boxscore") or {}).get("teams") or []
        if st != "pre" and len(teams) == 2:
            stat = lambda t, n: next((s.get("displayValue") for s in t.get("statistics") or [] if s.get("name") == n), None)
            th = next((t for t in teams if (t.get("team") or {}).get("id") == h["team"]["id"]), teams[0])
            ta = next((t for t in teams if t is not th), teams[1])
            rows = [(lab, stat(th, n), stat(ta, n)) for n, lab in (("possessionPct", "Possession %"), ("totalShots", "Shots"), ("shotsOnTarget", "Shots on target"), ("wonCorners", "Corners"))]
            rows = [r for r in rows if r[1] is not None and r[2] is not None]
            if rows:
                parts.append("<h2>Match stats</h2><ul>" + "".join(f"<li>{esc(lab)}: {esc(hn)} {esc(x)}, {esc(an)} {esc(y)}</li>" for lab, x, y in rows) + "</ul>")
        ss = (d.get("seasonseries") or [None])[0]
        if ss and ss.get("events"):
            items = []
            for g in ss["events"][:6]:
                cs = g.get("competitors") or []
                gh = next((x for x in cs if x.get("homeAway") == "home"), None)
                ga = next((x for x in cs if x.get("homeAway") == "away"), None)
                if gh and ga:
                    gd = dt.datetime.fromisoformat(g["date"].replace("Z", "+00:00")).astimezone(IST)
                    items.append(f"<li>{esc(gh['team']['displayName'])} {esc(gh.get('score'))}–{esc(ga.get('score'))} {esc(ga['team']['displayName'])} <span class=\"k\">{esc(fmt_day(gd))} {gd.year}</span></li>")
            parts.append(f"<h2>Head to head</h2><p>{esc(ss.get('summary', ''))}</p><ul>{''.join(items)}</ul>")
        form = d.get("lastFiveGames") or []
        if form:
            parts.append("<h2>Recent form</h2><ul>" + "".join(
                f"<li>{esc((f.get('team') or {}).get('displayName', ''))}: {esc(' '.join(g.get('gameResult', '') for g in (f.get('events') or [])[:5]))}</li>" for f in form) + "</ul>")
    more = [site.a(lg["path"] + "/", f"More {lg['name']} fixtures and results")]
    if lg.get("table"):
        more.append(site.a(lg["path"] + "/table/", f"{lg['name']} table"))
    parts.append(f"<p>{' · '.join(more)}</p>")
    parts.append(f'<p class="k">Page updated {esc(fmt_day(built))}, {esc(fmt_time(built))} IST. Live scores update automatically.</p>')

    ld = {"@context": "https://schema.org", "@type": "SportsEvent", "name": f"{hn} vs {an}", "sport": "Football",
          "startDate": when(e).isoformat(), "url": site.abs(path),
          "eventStatus": "https://schema.org/EventPostponed" if postponed(e) else "https://schema.org/EventScheduled",
          "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
          "homeTeam": {"@type": "SportsTeam", "name": hn}, "awayTeam": {"@type": "SportsTeam", "name": an},
          "competitor": [{"@type": "SportsTeam", "name": hn}, {"@type": "SportsTeam", "name": an}],
          "superEvent": {"@type": "SportsEvent", "name": lg["name"]}, "description": desc}
    if venue.get("fullName"):
        ld["location"] = {"@type": "Place", "name": venue["fullName"], "address": (venue.get("address") or {}).get("city", "")}
    body = '<article class="ssr-card">' + "".join(parts) + "</article>"
    return path, site.render(path, title, desc, body, [ld, crumbs(site, [("Football FC", ""), (lg["name"], lg["path"] + "/"), (f"{hn} vs {an}", path)])])


def page_league(site, lg, evs, built):
    path = lg["path"] + "/"
    live = sorted([e for e in evs if state_of(e) == "in"], key=when)
    upcoming = sorted([e for e in evs if state_of(e) == "pre"], key=when)[:20]
    results = sorted([e for e in evs if state_of(e) == "post"], key=when, reverse=True)[:20]
    wt = watch_text(lg)
    title = f"{lg['name']} fixtures, results & live scores in IST · Football FC"
    desc = f"{lg['name']} fixtures with kick-off times in IST, live scores and latest results." + (f" Watch in India on {wt}." if wt else "")
    parts = [f"<h1>{esc(lg['name'])} fixtures, results and live scores</h1>",
             f'<p class="k">Kick-off times in Indian Standard Time.{" Where to watch in India: " + esc(wt) + "." if wt else ""}</p>']
    for head, lst in (("Live now", live), ("Upcoming fixtures", upcoming), ("Latest results", results)):
        if lst:
            parts.append(f"<h2>{head}</h2><ul>" + "".join(match_li(site, lg, e) for e in lst) + "</ul>")
    if not (live or upcoming or results):
        parts.append("<p>No matches in the next few days.</p>")
    if lg.get("table"):
        parts.append(f"<p>{site.a(lg['path'] + '/table/', lg['name'] + ' table')}</p>")
    parts.append(f'<p class="k">Updated {esc(fmt_day(built))}, {esc(fmt_time(built))} IST.</p>')
    body = '<section class="ssr-card">' + "".join(parts) + "</section>"
    return path, site.render(path, title, desc, body, [crumbs(site, [("Football FC", ""), (lg["name"], path)])])


def page_table(site, lg, tj, built):
    path = lg["path"] + "/table/"
    season = season_of(tj)
    title = f"{lg['name']} table {season} · Football FC".replace("  ", " ")
    desc = f"{lg['name']} {season} standings: points, wins, draws, losses and goal difference, updated through the season."
    parts = [f"<h1>{esc(lg['name'])} table {esc(season)}</h1>"]
    for gname, _, rows in standings_rows(tj):
        if gname and len(standings_rows(tj)) > 1:
            parts.append(f"<h2>{esc(gname)}</h2>")
        body_rows = "".join(f"<tr><td>{r}</td><td class=\"tm\">{esc(n)}</td><td>{esc(s.get('gamesPlayed'))}</td><td>{esc(s.get('wins'))}</td>"
                            f"<td>{esc(s.get('ties'))}</td><td>{esc(s.get('losses'))}</td><td>{esc(s.get('pointDifferential'))}</td><td class=\"pts\">{esc(s.get('points'))}</td></tr>"
                            for r, n, s, _ in rows)
        parts.append('<div class="tablewrap"><table><thead><tr><th>#</th><th style="text-align:left">Club</th><th>P</th><th>W</th><th>D</th><th>L</th><th>GD</th><th>Pts</th></tr></thead>'
                     f"<tbody>{body_rows}</tbody></table></div>")
        notes = sorted({(r, note) for r, _, _, note in rows if note}, key=lambda x: x[0])
        seen = []
        for _, note in notes:
            if note not in seen:
                seen.append(note)
        if seen:
            parts.append(f'<p class="k">Zones: {esc(", ".join(seen))}.</p>')
    parts.append(f"<p>{site.a(lg['path'] + '/', lg['name'] + ' fixtures and results')}</p>")
    parts.append(f'<p class="k">Updated {esc(fmt_day(built))}, {esc(fmt_time(built))} IST.</p>')
    body = '<section class="ssr-card">' + "".join(parts) + "</section>"
    return path, site.render(path, title, desc, body, [crumbs(site, [("Football FC", ""), (lg["name"], lg["path"] + "/"), ("Table", path)])])


def day_sections(site, leagues, by_league, day, label):
    blocks = []
    for lg in leagues:
        evs = sorted([e for e in by_league.get(lg["slug"], []) if ist(e).date() == day], key=when)
        if evs:
            blocks.append(f"<h3>{site.a(lg['path'] + '/', lg['name'])}</h3><ul>" + "".join(match_li(site, lg, e) for e in evs) + "</ul>")
    return f"<h2>{esc(label)}</h2>" + ("".join(blocks) if blocks else "<p>No matches in our leagues.</p>")


def page_home(site, leagues, by_league, cfg, built, path="", live_page=False):
    today = built.date()
    if live_page:
        title, h1 = "Live football scores now: Premier League, ISL, Champions League · Football FC", "Live football scores"
        desc = "Live football scores right now from the Premier League, Champions League, ISL, LaLiga, Serie A, Bundesliga and more, with kick-off times in IST."
    else:
        title, h1 = "Football FC · Live football scores, fixtures & results in IST", "Live football scores today"
        desc = "Live football scores, fixtures and results with kick-off times in IST: Premier League, Champions League, ISL, LaLiga, Serie A, Bundesliga and more, plus where to watch in India."
    parts = [f"<h1>{esc(h1)}</h1>", f'<p class="k">All kick-off times in Indian Standard Time. Updated {esc(fmt_day(built))}, {esc(fmt_time(built))} IST.</p>',
             day_sections(site, leagues, by_league, today, f"Today, {fmt_day(built)}")]
    if not live_page:
        tomorrow = today + dt.timedelta(days=1)
        parts.append(day_sections(site, leagues, by_league, tomorrow, f"Tomorrow, {fmt_day(built + dt.timedelta(days=1))}"))
        results = []
        for lg in leagues:
            evs = sorted([e for e in by_league.get(lg["slug"], []) if state_of(e) == "post" and ist(e).date() == today - dt.timedelta(days=1)], key=when)
            if evs:
                results.append(f"<h3>{site.a(lg['path'] + '/', lg['name'])}</h3><ul>" + "".join(match_li(site, lg, e) for e in evs) + "</ul>")
        if results:
            parts.append("<h2>Yesterday's results</h2>" + "".join(results))
        parts.append(f"<h2>Where to watch football in India ({esc(cfg.get('watchChecked', ''))})</h2><ul>"
                     + "".join(f"<li>{site.a(lg['path'] + '/', lg['name'])}: {esc(watch_text(lg))}</li>" for lg in leagues if lg.get("watch")) + "</ul>")
        parts.append("<h2>League tables</h2><ul>" + "".join(f"<li>{site.a(lg['path'] + '/table/', lg['name'] + ' table')}</li>" for lg in leagues if lg.get("table")) + "</ul>")
    body = '<section class="ssr-card">' + "".join(parts) + "</section>"
    ld = [{"@context": "https://schema.org", "@type": "WebSite", "name": "Football FC", "url": site.abs("")}] if not live_page else []
    return path, site.render(path, title, desc, body, ld)


# ---------- main ----------
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--site-url", required=True, help="where the site will live, e.g. https://footballfc.in")
    ap.add_argument("--out", default="dist", help="output folder (default: dist)")
    args = ap.parse_args()

    site_url = args.site_url.rstrip("/")
    if not re.match(r"^https?://[^/]+", site_url):
        sys.exit("--site-url must start with http:// or https://")
    base_path = urlsplit(site_url).path.rstrip("/") + "/"
    out = os.path.abspath(os.path.join(ROOT, args.out))
    if out == ROOT or not out.startswith(ROOT + os.sep):
        sys.exit("--out must be a folder inside the project, e.g. dist")

    tpl = open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()
    m = re.search(r'<script type="application/json" id="ffc-config">(.*?)</script>', tpl, re.S)
    if not m:
        sys.exit("index.html: settings block #ffc-config not found")
    cfg = json.loads(m.group(1))
    leagues = cfg["leagues"]
    site = Site(site_url, base_path, tpl)
    now = dt.datetime.now(dt.timezone.utc)
    built = now.astimezone(IST)
    t0 = time.time()

    print("Fetching fixtures and results…")
    dates = [(now + dt.timedelta(days=d)).strftime("%Y%m%d") for d in range(-DAYS_BACK, DAYS_AHEAD + 1)]
    boards, failed = fetch_all({(l["slug"], d): f"{API}/{l['slug']}/scoreboard?dates={d}" for l in leagues for d in dates})
    total = len(leagues) * len(dates)
    if len(failed) > total * 0.25:
        sys.exit(f"Feed problems: {len(failed)} of {total} requests failed. Not publishing a half-empty site.")
    events, by_league = {}, {}
    for (slug, _), data in boards.items():
        for e in data.get("events") or []:
            try:
                sides(e)
            except (StopIteration, KeyError, IndexError):
                continue
            if e["id"] not in events:
                events[e["id"]] = (slug, e)
                by_league.setdefault(slug, []).append(e)

    print("Fetching league tables…")
    tables, _ = fetch_all({l["slug"]: f"{API2}/{l['slug']}/standings" for l in leagues if l.get("table")})

    near = [(s, e) for s, e in events.values() if DETAIL_HOURS[0] <= (when(e) - now).total_seconds() / 3600 <= DETAIL_HOURS[1]]
    near.sort(key=lambda x: abs((when(x[1]) - now).total_seconds()))
    print(f"Fetching match details for {min(len(near), MAX_DETAILS)} games around today…")
    details, _ = fetch_all({e["id"]: f"{API}/{s}/summary?event={e['id']}" for s, e in near[:MAX_DETAILS]})

    # write the site
    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(out)

    def write(path, page, lastmod=None, index=True):
        dest = os.path.join(out, *[p for p in path.split("/") if p], "index.html")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            f.write(page)
        if index:
            site.pages.append((path, lastmod or now))

    by_slug = {l["slug"]: l for l in leagues}
    write(*page_home(site, leagues, by_league, cfg, built))
    write(*page_home(site, leagues, by_league, cfg, built, path="live/", live_page=True))
    for lg in leagues:
        write(*page_league(site, lg, by_league.get(lg["slug"], []), built))
        if lg.get("table") and lg["slug"] in tables:
            write(*page_table(site, lg, tables[lg["slug"]], built))
    for slug, e in events.values():
        path, page = page_match(site, by_slug[slug], e, details.get(e["id"]), built)
        finished_long_ago = state_of(e) == "post" and (now - when(e)).days >= 1
        write(path, page, lastmod=when(e) if finished_long_ago else now)

    # app-only pages: the app fills them in; keep them out of search results
    for path, title in (("news/", "Football news & injury updates · Football FC"), ("tables/", "League tables · Football FC")):
        write(path, site.render(path, title, "Football news, injury updates and league tables.", "", noindex=True), index=False)
    with open(os.path.join(out, "404.html"), "w", encoding="utf-8") as f:
        f.write(site.render("", "Football FC", "Live football scores, fixtures and results.", "", noindex=True))

    # files and search-engine helpers
    for a in ASSETS:
        src = os.path.join(ROOT, a)
        (shutil.copytree if os.path.isdir(src) else shutil.copy2)(src, os.path.join(out, a))
    with open(os.path.join(out, "robots.txt"), "w", encoding="utf-8") as f:
        f.write(f"User-agent: *\nAllow: /\n\nSitemap: {site_url}/sitemap.xml\n")
    with open(os.path.join(out, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n')
        for path, lastmod in site.pages:
            f.write(f"  <url><loc>{esc(site.abs(path))}</loc><lastmod>{lastmod.astimezone(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}</lastmod></url>\n")
        f.write("</urlset>\n")
    open(os.path.join(out, ".nojekyll"), "w").close()   # GitHub Pages: serve files as-is

    print(f"Done in {time.time() - t0:.0f}s: {len(site.pages)} pages in the sitemap "
          f"({len(events)} matches, {len(tables)} tables, details for {len(details)} games) -> {out}")
    if failed:
        print(f"Note: {len(failed)} feed requests failed; those days/leagues may be missing.")


if __name__ == "__main__":
    main()
