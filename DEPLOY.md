# Football FC: running and publishing

## What's in this folder

| File | What it does |
|---|---|
| `index.html` | The whole app. The `ffc-config` block near the bottom holds the leagues and **where to watch in India**. |
| `build.py` | Makes the public website in `dist/`: a real page for every league, table and match, plus `sitemap.xml` and `robots.txt`, so Google can find them. |
| `serve.py` | Local web server. `start.bat` runs it. |
| `sw.js`, `manifest.webmanifest`, `icons/` | Let phones install it as an app and open it offline. `icons/og-image.jpg` is the picture shown when a link is shared. |
| `.github/workflows/deploy.yml` | Rebuilds and publishes the site on GitHub Pages every 30 minutes. |

## Run it on your computer

Double-click `start.bat`, or run `python serve.py`, then open http://localhost:8080.
To preview the public version: `python build.py --site-url http://localhost:8081` and `python serve.py --dir dist --port 8081`.

## Put it online (free, with GitHub Pages)

1. Create a GitHub account and a **public** repository (for example `football-fc`). Public repositories get free Pages hosting and free scheduled builds.
2. Upload this folder to it. `.gitignore` already leaves out `dist/` and `backups/`.
3. In the repository, go to **Settings → Pages → Source** and choose **GitHub Actions**.
4. Open the **Actions** tab, then **Build and publish → Run workflow**. A couple of minutes later the site is live at `https://<your-username>.github.io/football-fc/`. After that it rebuilds itself every 30 minutes.

**A custom domain (recommended, e.g. footballfc.in, roughly ₹500–1,000 a year):** add it under Settings → Pages → Custom domain and follow GitHub's DNS steps. Search engines only read `robots.txt` at the root of a domain, so a custom domain is better for Google than a `github.io/football-fc/` address.

## Get found on Google

1. Add the site in **Google Search Console** (free) and verify you own it.
2. Submit `https://<your-site>/sitemap.xml`.
3. New pages usually appear in search within days to a few weeks. Search Console shows which searches bring visitors.

## Keep it accurate

- **Where to watch in India** is typed in by hand in `index.html` (the `ffc-config` block, `watchChecked` date). TV rights change between seasons, so check them again before each new season.
- **The data comes from ESPN's public feed.** It's free and needs no key, but it isn't an official service: ESPN can change or block it, and its terms don't cover running a public site on it. Before the site gets big, switch to a licensed data provider (API-Football, football-data.org or Sportmonks).
- **GitHub pauses scheduled builds** in public repositories after 60 days with no commits. Push a small change now and then, or re-enable the workflow in the Actions tab.
- If ESPN's feed is down during a build, `build.py` stops without publishing. The last good version stays online.
