# The Daily Fold

A personal morning newspaper for one reader, built by `python -m dailyfold run` and published as a
full-screen web app (GitHub Pages) for a Galaxy Z Fold. The owner usually edits this repo from a
phone, through Claude Code cloud sessions. Read `README.md` for the full picture.

## Rules

- **This repository is public.** Never commit personal details (names, emails, addresses, phone
  numbers), API keys, tokens, or ntfy topic names. Secrets live only in GitHub Actions secrets and
  the owner's local `.env`, which is gitignored. If a change seems to need a secret in a file, stop and ask.
- **The paper runs only on demand.** `.github/workflows/daily.yml` has `workflow_dispatch` and no
  `schedule:`. Don't add a schedule unless the owner asks for one in so many words.
- **Research runs on the owner's Claude subscription first.** The workflow's `prep` step writes a
  brief per desk, Claude Code (signed in with the `CLAUDE_CODE_OAUTH_TOKEN` secret, never an API key)
  answers each with notes, and the API only writes. Keep `ANTHROPIC_API_KEY` out of that step, or it
  bills the API.
- **Spending is capped.** There are three options (presets in `dailyfold/costs.py`): `free` ($0),
  `standard` (in use, about $0.50, at most $0.60) and `plus` (about $1, at most $1). `llm.budget_usd`
  in `config.yaml` ($1) is a ceiling over all of them. Don't raise a cap or the ceiling, switch to a
  pricier option or model, or add API research unless asked.
  When asked, report the new cost (see Check your work).
- **Don't commit `data/`.** The workflow commits each day's paper and backlog there. `site/`, `dist/`,
  `.sample/`, `data/raw/` and `.env` are build output or private and are gitignored.
- **Don't run real editions here.** No `run` with the Anthropic provider (it spends money; there is
  no key here anyway). `run`, `collect` and `notify` also write to `data/` or message the owner's
  phone. If one of them ran by mistake, `git checkout -- data/` before committing.

## Where things live

| To change | Edit |
|---|---|
| Reader's interests, cities, lesson level, tech owned | `config.yaml` → `reader:` |
| Cost: which option, the ceiling | `config.yaml` → `llm:` (`preset`, `budget_usd`); the options are defined in `dailyfold/costs.py` |
| One section's research depth, model, effort | `config.yaml` → `desks:`, e.g. `ai: {max_searches: 4}` |
| News sources | `config.yaml` → `feeds:` (`enabled: false` mutes one) |
| Tone, and what each section covers | `prompts/editorial.md` (all desks), `prompts/<section>.md` (`## Research` and `## Write` parts) |
| Section structure (fields the model must fill) | `dailyfold/models.py`, then the matching `dailyfold/render/templates/_<section>.html.j2` and `dailyfold/research/fallbacks.py` |
| Look and layout | `dailyfold/render/static/fold.css`, templates in `dailyfold/render/templates/` |
| How a run works | `dailyfold/pipeline.py`; desks and the budget in `dailyfold/research/editor.py` |
| A one-off issue (another town, a special request) | a file in `overlays/`, picked with the workflow's `overlay` input; see `overlays/scotch-plains-christmas.yaml` |
| Research on the owner's Claude subscription | `.github/workflows/daily.yml` (the Claude Code step); briefs from `prep`, `write_briefs` in `dailyfold/research/editor.py` |

Sections (desks): `weather_local`, `weather_world`, `science`, `ai`, `lesson`, `front`.

## Check your work

Set up once per session:

```bash
pip install -e .
```

After any change:

```bash
python -m dailyfold cost       # config still loads; shows the cost per issue and what the cap buys
python -m dailyfold sample     # renders the bundled sample paper into .sample/ (no API key needed)
```

`sample` checks templates, models and rendering, but it replays saved section output, so a changed
model or prompt won't show its effect there. If the change touches `models.py`, update the sample
fixtures in `fixtures/2026-10-22/` so `sample` still passes. There are no unit tests yet.

## Handing off

Push to a branch, open a pull request, then **merge it into `main` yourself** (squash merge through
the GitHub API) as soon as `python -m dailyfold cost` and `python -m dailyfold sample` pass. The
owner never merges pull requests; this standing instruction is their permission to merge your own.
Don't merge if a check fails or if the change needs something only the owner can do first (say so
instead). The pull request says, in plain words:
- what changed for the reader,
- the cost per issue before and after, from `python -m dailyfold cost`,
- anything the owner must do outside the repo (a new secret, a setting on GitHub).

After merging, tell the owner the same things in chat, and that they can start a run
(Actions → Daily edition → Run workflow). Runs must use `main`: only `main` may deploy to the
site. If a push that changes `.github/workflows/` is refused for lack of permission, say so in
the pull request and give the exact edit, so the owner can make it on github.com.
