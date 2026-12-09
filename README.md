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
.venv\Scripts\python -m dailyfold sample          # rebuilds the Oct. 22, 2026 edition from fixtures/ into .sample/
.venv\Scripts\python -m dailyfold serve --sample  # open the printed address on your phone over Wi-Fi
```

The sample keeps its own backlog in `.sample/`, so it never appears in (or skews) the real paper.

## Set up the daily paper

1. **Keys.** Copy `.env.example` to `.env` and fill in `ANTHROPIC_API_KEY` (console.anthropic.com),
   `NWS_CONTACT` (an email address or URL; the NWS requires one) and `NTFY_TOPIC` (a long random name).
   Keep personal details out of `config.yaml`: the repository is public, `.env` is not committed.
2. **Config.** In `config.yaml`, set `edition.base_url` to your Pages address. Interests, cities,
   the lesson level and the tech you own all live under `reader:`.
3. **First live run.** Run `python -m dailyfold run --no-notify --bundle` once and read the result.
   Each desk's cost is printed at the end.
4. **GitHub.** Push the repository, add the `.env` values as repository secrets, and under
   Settings → Pages set the source to **GitHub Actions**. `.github/workflows/daily.yml` builds the
   paper when you start it (see *From your phone*), commits `data/`, deploys, then pings your phone.
   It has no timer, so it never runs or spends on its own; the file shows how to add one.
5. **The Fold.** Install the ntfy app and subscribe to your topic (server `ntfy.sh`, the exact
   `NTFY_TOPIC` value). Check it with `python -m dailyfold notify --test`. Open the Pages address in Chrome
   or Samsung Internet, then choose **Add to home screen**. Launched from the icon, the paper runs
   full screen with no address bar, works offline, and the morning ping opens it directly.

## Costs

Pick a preset with `llm.preset` in `config.yaml`, and run `python -m dailyfold cost` to compare them.
The estimates are rough; after a few real issues the same command also shows what yours actually cost.

| Preset | About per issue | What you get |
| --- | --- | --- |
| `digest` | $0 | No Claude: sections straight from their sources |
| `lean` | $1.10 | Sonnet, light research |
| `standard` (in use, capped at $1) | $1.75 | Sonnet, solid research; the AI desk thinks harder |
| `deluxe` | $6.25 | Opus at high effort, deep research |

These are full API prices. With research on your Claude subscription (below), the API only writes,
about $0.50 an issue with `standard`, and the cap never bites unless that research fails.

Try a preset for one run with `python -m dailyfold --preset lean run`. Anything set in `config.yaml`
(a model, an effort, one desk's `max_searches`) overrides the preset. `llm.budget_usd` is a firm
per-issue cap that a preset never raises. Writing every section is reserved first; research then
goes to AI, science, the lesson, world weather and local weather, in that order, while money is left.
Before each step the real spend is checked, and a section that no longer fits becomes a digest.
`python -m dailyfold cost` shows what your cap buys. Within one research call, the search and fetch
limits hold across resumed turns and the call stops once it has used its share of the cap, so the cap
can be overshot by at most the call in flight. Research notes are saved as soon as they arrive and
reused by any later run for the same day, so a retry or rebuild only pays for the writing.

## Research on your Claude subscription

The API is pay-per-use and capped at $1 an issue, which only buys a couple of article reads per
section. So the workflow does the research with Claude Code signed in to your Claude plan instead:

1. `python -m dailyfold prep --today` collects the day and writes one research brief per section
   to `data/raw/<day>/briefs/` (no API spend).
2. Claude Code answers each brief with web search and web fetch and no per-story limit, reading
   the full articles and their primary sources. The notes go to `data/raw/<day>/notes/`.
3. `python -m dailyfold run --today --no-collect` finds the notes and pays the API only for the
   writing (about $0.30 to $0.50), still under the $1 cap.

Set it up once: on any computer with Claude Code, run `claude setup-token`, sign in, and save the
token it prints as a repository secret named `CLAUDE_CODE_OAUTH_TOKEN` (Settings → Secrets and
variables → Actions). Without the secret, the workflow researches through the API as before. Any
section whose subscription research fails (a usage limit, a timeout) falls back to the API too.

The research counts against the same usage limits as your chats (a five-hour and a weekly limit)
and uses Sonnet to stretch them. Anthropic's rules: Claude Code's
[GitHub Actions](https://code.claude.com/docs/en/github-actions) and
[authentication](https://code.claude.com/docs/en/authentication) docs describe this setup; plan
limits assume "ordinary, individual usage" ([legal and compliance](https://code.claude.com/docs/en/legal-and-compliance));
see also the [Consumer Terms](https://www.anthropic.com/legal/consumer-terms) and
[using Claude Code with Pro or Max](https://support.claude.com/en/articles/11145838-using-claude-code-with-your-pro-or-max-plan).

## From your phone

- **Read:** the morning ntfy ping opens the paper; it is sent only after the site is live.
- **Build now:** in the GitHub app, open the repository → **Actions** → **Daily edition** → **Run workflow**.
  A manual run builds *today's* paper and skips if it already exists, unless you tick **rebuild**
  (which pays for the writing again, but reuses the day's research). You can also pick a cheaper preset
  for that run. The ping arrives when it's done (about 10 minutes).
- **One-tap button (optional):** create a fine-grained GitHub token limited to this repository with
  *Actions: read and write*, and make a home-screen shortcut (for example with the *HTTP Shortcuts* app)
  that sends `POST https://api.github.com/repos/<you>/DailyFold/actions/workflows/daily.yml/dispatches`
  with headers `Authorization: Bearer <token>` and `Accept: application/vnd.github+json` and body
  `{"ref":"main"}`. Keep the token on the phone only: never put it in this repository or in an ntfy message.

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
| `run [--date D \| --today] [--provider anthropic\|fixtures\|none] [--if-due \| --if-missing] [--no-notify] [--bundle] [--fragment]` | Build an edition end to end |
| `collect [--date D]` | Gather feeds, weather and media only |
| `prep [--date D \| --today] [--if-missing] [--no-collect]` | Collect, then write research briefs for Claude Code |
| `sample [--live]` | Rebuild the bundled sample edition into `.sample/` |
| `render` | Re-render the site from saved editions |
| `serve [--port N] [--sample]` | Serve `site/` (or the sample) on your network |
| `notify [--test]` | Send the phone ping for the latest edition, or a test ping |
| `cost` | Estimated and actual cost per issue, and what your cap buys |
| `status` | Backlog size and recent editions with their cost |
