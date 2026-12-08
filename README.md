# The Daily Fold

A morning newspaper built for the unfolded Galaxy Z Fold8 Ultra: Boston and world weather with
radar and satellite loops, the latest math and science, a 20-minute lesson, and AI news with one
full build plan a day. It publishes as a full-screen web app (no browser chrome) and pings your
phone when the paper is out.

## How it works

```
collect ──► store ──► research ──► write ──► render ──► publish ──► notify
feeds,      SQLite    Claude +     JSON per   HTML, PWA,  GitHub      ntfy push
NWS, NHC,   backlog,  web search   section,   charts,     Pages       to the Fold
GOES, ...   dedupe    per desk     validated  maps, math
```

- **Collect** (`dailyfold/collect/`): about 38 RSS feeds and page watchers, NWS forecast,
  alerts, observations and forecast discussion, Open-Meteo models and the 51-member ECMWF ensemble,
  tides, air quality, NHC storms and cones, GDACS and NASA EONET hazards, ERA5 global temperature,
  NSIDC sea ice, NWS radar loops and GOES-19 satellite frames.
- **Store** (`data/dailyfold.db`): every item, clustered so retellings of one story count as one,
  scored by freshness, your interests and how many outlets carry it. Coverage history stops repeats,
  and lessons come back as spaced-repetition recall cards after 2, 7, 21 and 60 days.
- **Research and write** (`dailyfold/research/`): one desk per section. Each desk researches with
  Claude's web search and fetch tools, then writes JSON against a strict schema (`dailyfold/models.py`).
  If a desk fails or the budget runs out, that section falls back to a digest built straight from its sources.
- **Render** (`dailyfold/render/`): server-side charts, a world map with the night side, animated
  weather icons, MathML math and sanitized SVG figures. Output is an installable PWA in `site/`, plus
  an optional single-file HTML edition in `dist/`.

## Try it now (no keys needed)

```powershell
python -m venv .venv
.venv\Scripts\pip install -e .
.venv\Scripts\python -m dailyfold sample      # rebuilds the Oct. 22, 2026 edition from fixtures/
.venv\Scripts\python -m dailyfold serve       # open the printed address on your phone over Wi-Fi
```

## Set up the daily paper

1. **Keys.** Copy `.env.example` to `.env` and fill in `ANTHROPIC_API_KEY` (console.anthropic.com),
   `NWS_CONTACT` (an email address or URL; the NWS requires one) and `NTFY_TOPIC` (a long random name).
2. **Config.** In `config.yaml`, set `edition.base_url` to your Pages address. Interests, cities,
   the lesson level and the tech you own all live under `reader:`.
3. **First live run.** Run `python -m dailyfold run --no-notify --bundle` once and read the result.
   Each desk's cost is printed at the end.
4. **GitHub.** Push the repository, add the `.env` values as repository secrets, and under
   Settings → Pages set the source to **GitHub Actions**. `.github/workflows/daily.yml` builds the
   paper at 6:05 a.m. Boston time, commits `data/` and deploys.
5. **The Fold.** Install the ntfy app and subscribe to your topic. Open the Pages address in Chrome
   or Samsung Internet, then choose **Add to home screen**. Launched from the icon, the paper runs
   full screen with no address bar, works offline, and the morning ping opens it directly.

## Costs

Pick a preset with `llm.preset` in `config.yaml`, and run `python -m dailyfold cost` to compare them.
The estimates are rough; after a few real issues the same command also shows what yours actually cost.

| Preset | About per issue | What you get |
| --- | --- | --- |
| `digest` | $0 | No Claude: sections straight from their sources |
| `lean` | $1.30 | Sonnet, light research |
| `standard` (default) | $2.00 | Sonnet, solid research; the AI desk thinks harder |
| `deluxe` | $6.60 | Opus at high effort, deep research |

Try a preset for one run with `python -m dailyfold --preset lean run`. Anything set in `config.yaml`
(a model, an effort, one desk's `max_searches`) overrides the preset. `llm.budget_usd` is a firm
per-issue cap that a preset never raises. Writing every section is reserved first; research then
goes to AI, science, the lesson, world weather and local weather, in that order, while money is left.
Before each step the real spend is checked, and a section that no longer fits becomes a digest.
`python -m dailyfold cost` shows what your cap buys.

## Placeholders to fill

- `research/providers.py` → `CustomProvider`: plug in another model or a local one. Implement
  `research()` (markdown notes with URLs) and `write()` (validate against `strict_schema(schema)`).
- `collect/search.py`: Tavily and Brave news search, enabled with `search.provider` in `config.yaml`.

## Other ways to run it

- **Windows Task Scheduler**: a daily task at 6:05 a.m. running `.venv\Scripts\python -m dailyfold run --if-due`
  from this folder. Publish `site/` however you like.
- **Private hosting**: deploy `site/` to Cloudflare Pages behind Cloudflare Access if you don't want
  a public URL. (GitHub Pages sites are public, even when the repository is private.)

## Commands

| Command | What it does |
| --- | --- |
| `run [--date D] [--provider anthropic\|fixtures\|none] [--if-due] [--bundle] [--fragment]` | Build an edition end to end |
| `collect [--date D]` | Gather feeds, weather and media only |
| `sample [--live]` | Rebuild the bundled sample edition |
| `render` | Re-render the site from saved editions |
| `serve [--port N]` | Serve `site/` on your network |
| `status` | Backlog size and recent editions with their cost |
