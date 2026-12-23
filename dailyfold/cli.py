"""Command line: `python -m dailyfold <command>`."""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import logging
import socket
import sys
from datetime import date, datetime
from zoneinfo import ZoneInfo

from .config import load_settings
from .costs import BLURBS, ORDER, PRESETS, actual, desk_costs, plan
from .deliver.notify import notify_edition, send_test
from .net import Net
from .pipeline import collect_day, edition_date, is_due, prepare, render, run
from .store import Store

SAMPLE_DATE = date(2026, 10, 22)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dailyfold", description="Collect, research and render The Daily Fold.")
    parser.add_argument("--config", help="Path to config.yaml (default: ./config.yaml)")
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--preset", choices=list(PRESETS), help="Cost preset for this run (overrides config.yaml)")
    parser.add_argument("--overlay", help="A file in overlays/ to lay over config.yaml for this run (another town, a special request)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("run", help="Build an edition end to end")
    p.add_argument("--date", type=date.fromisoformat, help="Edition date (default: the next morning's paper)")
    p.add_argument("--provider", choices=["anthropic", "fixtures", "none", "custom"], help="Override llm.provider")
    p.add_argument("--today", action="store_true", help="Build today's paper even after the evening cutoff")
    p.add_argument("--if-due", action="store_true", help="Exit quietly unless an edition is due (for schedulers)")
    p.add_argument("--if-missing", action="store_true", help="Exit quietly if the edition already exists (any hour)")
    p.add_argument("--no-collect", action="store_true", help="Reuse the day's saved collector output")
    p.add_argument("--no-notify", action="store_true", help="Don't send the phone notification")
    p.add_argument("--bundle", action="store_true", help="Also write a single-file HTML edition to dist/")
    p.add_argument("--fragment", action="store_true", help="Also write a fragment for hosts that add their own <html>")

    r = sub.add_parser("prep", help="Collect the day and write research briefs for Claude Code (no API spend)")
    r.add_argument("--date", type=date.fromisoformat, help="Edition date (default: the next morning's paper)")
    r.add_argument("--today", action="store_true", help="Prepare today's paper even after the evening cutoff")
    r.add_argument("--if-missing", action="store_true", help="Do nothing if the edition already exists")
    r.add_argument("--no-collect", action="store_true", help="Reuse the day's saved collector output")

    c = sub.add_parser("collect", help="Gather today's feeds, weather and media without writing an edition")
    c.add_argument("--date", type=date.fromisoformat, help="Edition date (default: the next morning's paper)")

    s = sub.add_parser("sample", help="Rebuild the bundled sample edition (no API key or network needed)")
    s.add_argument("--live", action="store_true", help="Collect today's live data instead of the saved snapshot")

    sub.add_parser("render", help="Re-render the site from saved editions")
    v = sub.add_parser("serve", help="Serve site/ so you can open it on your phone over Wi-Fi")
    v.add_argument("--port", type=int, default=8000)
    v.add_argument("--sample", action="store_true", help="Serve the sample edition built by `sample`")
    sub.add_parser("status", help="Show the backlog and recent editions")
    sub.add_parser("cost", help="Estimate what an issue costs under each preset, and show real past costs")
    n = sub.add_parser("notify", help="Send the phone notification for the latest saved edition")
    n.add_argument("--test", action="store_true", help="Send a test ping instead, to check your ntfy setup")

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = load_settings(args.config, args.preset, args.overlay)

    if args.command == "cost":
        _cost(args, settings)
        return 0

    if args.command == "run":
        now_local = datetime.now(ZoneInfo(settings.edition.timezone))
        if args.today and not args.date:
            args.date = now_local.date()
        if args.if_missing:
            day = args.date or edition_date(settings, now_local)
            if (settings.editions_dir / f"{day}.json").exists():
                print(f"the {day} edition already exists; skipping")
                return 0
        if args.if_due:
            due, why = is_due(settings, datetime.now(ZoneInfo(settings.edition.timezone)))
            print(why)
            if not due:
                return 0
        result = run(settings, day=args.date, provider_name=args.provider, collect=not args.no_collect,
                     notify=not args.no_notify, bundle=args.bundle, fragment=args.fragment)
        _report(result)
        return 0

    if args.command == "prep":
        now_local = datetime.now(ZoneInfo(settings.edition.timezone))
        day = args.date or (now_local.date() if args.today else edition_date(settings, now_local))
        if args.if_missing and (settings.editions_dir / f"{day}.json").exists():
            print(f"the {day} edition already exists; skipping", file=sys.stderr)
            return 0
        briefs = prepare(settings, day=day, collect=not args.no_collect)
        names = sorted(p.stem for p in briefs.glob("*.md"))
        print(f"briefs for {day}: {', '.join(names) or 'none needed'}", file=sys.stderr)
        print(briefs if names else "")  # the only line on stdout, for the workflow: empty means no research
        return 0

    if args.command == "collect":
        now_local = datetime.now(ZoneInfo(settings.edition.timezone))
        day = args.date or edition_date(settings, now_local)
        store, net = Store(settings.db_path), Net(settings.user_agent())
        try:
            *_, report = collect_day(settings, store, net, day, now_local)
        finally:
            store.close()
            net.close()
        print(f"Collected {day}: {report['added']} new items from {report['feeds']} feeds -> {settings.raw_dir(day)}")
        for name, error in report.get("errors", {}).items():
            print(f"  {name}: {error.splitlines()[0]}")
        return 0

    if args.command == "notify":
        latest = max(settings.editions_dir.glob("*.json"), default=None)
        net = Net(settings.user_agent())
        try:
            if args.test or not latest:
                print(send_test(settings, net))
            else:
                print(f"{latest.stem}: {notify_edition(settings, net, json.loads(latest.read_text(encoding='utf-8')))}")
        finally:
            net.close()
        return 0

    if args.command == "sample":
        # The sample keeps its own backlog so it never shows up in (or skews) the real paper.
        settings.paths.data = str(settings.root / ".sample" / "data")
        settings.paths.site = str(settings.root / ".sample" / "site")
        snapshot = settings.fixtures_dir / SAMPLE_DATE.isoformat() / "raw"
        result = run(settings, day=SAMPLE_DATE, provider_name="fixtures", notify=False, bundle=True, fragment=True,
                     raw_from=None if args.live else snapshot, collect=args.live)
        _report(result)
        return 0

    if args.command == "render":
        print(render(settings))
        return 0

    if args.command == "serve":
        if args.sample:
            settings.paths.site = str(settings.root / ".sample" / "site")
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(settings.site_dir))
        host = socket.gethostbyname(socket.gethostname())
        print(f"Serving {settings.site_dir}\n  on this PC:  http://localhost:{args.port}/\n  on your phone (same Wi-Fi): http://{host}:{args.port}/")
        http.server.ThreadingHTTPServer(("0.0.0.0", args.port), handler).serve_forever()
        return 0

    if args.command == "status":
        store = Store(settings.db_path)
        print(json.dumps(store.stats(), indent=2))
        for row in store.db.execute("SELECT day, status, provider, model, usage FROM editions ORDER BY day DESC LIMIT 7"):
            usage = json.loads(row["usage"] or "{}")
            print(f"{row['day']}  {row['status']:<10} {row['provider']}/{row['model']}  ${usage.get('cost_usd', 0):.2f}")
        store.close()
        return 0
    return 1


def _cost(args, current) -> None:
    desks = ORDER
    print("Estimated API cost per issue (USD), with research done on your Claude subscription so the API\n"
          "only writes. Rough and on the high side: compare with real issues at the bottom.\n")
    print(f"  {'option':<10}" + "".join(f"{d.replace('weather_', 'wx_'):>10}" for d in desks)
          + f"{'issue':>9}{'month':>9}{'cap':>8}")
    for name in PRESETS:
        s = load_settings(args.config, name, args.overlay)
        steps, _ = plan(s, prepaid=set(ORDER))
        est = {d: desk_costs(s, d)[0] if steps.get(d, "").endswith("write") else 0.0 for d in desks}
        total = sum(est.values())
        mark = " <- yours" if name == current.llm.preset else ""
        print(f"  {name:<10}" + "".join(f"{est.get(d, 0):>10.2f}" for d in desks)
              + f"{total:>9.2f}{total * 30:>9.0f}{s.llm.budget_usd:>8.2f}{mark}")
    print("\n  " + "\n  ".join(f"{k:<9} {v}" for k, v in BLURBS.items()))
    cap = current.llm.budget_usd
    print(f"\nYou use {current.llm.preset}, capped at ${cap:.2f} per issue.")
    if current.llm.provider == "anthropic":
        _, writing = plan(current, prepaid=set(ORDER))
        print(f"Normal run: Claude Code researches every section on your subscription; the API writes, about ${writing:.2f}.")
        steps, spent = plan(current)
        if any(step == "research + write" for step in steps.values()):
            print("If subscription research fails, the API researches with what the cap leaves after writing:")
            for desk, step in steps.items():
                print(f"  {desk:<14} {step}")
            print(f"  {'expected':<14} ${spent:.2f}   (if the cap runs out anyway, the rest become digests)")
        else:
            print("A section whose subscription research fails is written from its feed summaries, as short briefs.")
    past = actual(current.editions_dir)
    if past:
        print("\nWhat recent issues actually cost:")
        for row in past:
            parts = "  ".join(f"{d}: ${c:.2f}" for d, c in row["desks"].items())
            print(f"  {row['date']}  ${row['total']:.2f}  ({row['model']})  {parts}")
    print("\nChange it: set llm.preset in config.yaml, or pick an option when you start the workflow.")


def _report(result: dict) -> None:
    print(f"Edition {result['date']}")
    for desk in result["desks"]:
        print(f"  {desk['desk']:<14} {desk['status'][:90]}  ({desk['seconds']}s, ${desk['cost_usd']:.3f}, {desk['web_searches']} searches)")
        if desk.get("style"):
            print(f"  {'':<14} machine-prose habits: {', '.join(desk['style'])}")
    usage = result["usage"]
    print(f"  total: {usage['calls']} calls, {usage['input_tokens']:,} in / {usage['output_tokens']:,} out tokens, "
          f"{usage['web_searches']} searches, ${usage['cost_usd']:.2f}")
    for name, path in result["outputs"].items():
        print(f"  {name}: {path}")
