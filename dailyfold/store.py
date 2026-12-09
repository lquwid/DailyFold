"""The backlog: a single SQLite file that remembers what was collected, featured and taught.

It dedupes articles across outlets, clusters retellings of the same story, keeps the last
weeks of coverage so desks can write "what changed since yesterday", and tracks lessons,
builds and forecasts so later editions can build on earlier ones.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

from .textutil import fingerprint, iso, jaccard, parse_iso, url_hash, utcnow, weighted_overlap

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY,
    url_hash TEXT UNIQUE NOT NULL,
    url TEXT NOT NULL,
    section TEXT NOT NULL,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT,
    image_url TEXT,
    weight REAL DEFAULT 1.0,
    published_at TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    fingerprint TEXT,
    cluster_id INTEGER,
    used_on TEXT
);
CREATE INDEX IF NOT EXISTS items_section_published ON items(section, published_at);
CREATE INDEX IF NOT EXISTS items_cluster ON items(cluster_id);

CREATE TABLE IF NOT EXISTS editions (
    day TEXT PRIMARY KEY,
    number INTEGER,
    status TEXT,
    generated_at TEXT,
    provider TEXT,
    model TEXT,
    usage TEXT,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS coverage (
    day TEXT NOT NULL,
    section TEXT NOT NULL,
    headline TEXT NOT NULL,
    summary TEXT,
    urls TEXT,
    PRIMARY KEY (day, section, headline)
);

CREATE TABLE IF NOT EXISTS lessons (
    day TEXT PRIMARY KEY,
    topic_key TEXT,
    field TEXT,
    title TEXT,
    series TEXT,
    part INTEGER,
    takeaways TEXT,
    recall_question TEXT,
    recall_answer TEXT
);

CREATE TABLE IF NOT EXISTS builds (
    day TEXT PRIMARY KEY,
    title TEXT,
    uses TEXT,
    status TEXT DEFAULT 'suggested'
);

CREATE TABLE IF NOT EXISTS forecasts (
    day TEXT NOT NULL,
    place TEXT NOT NULL,
    kind TEXT NOT NULL,
    high REAL,
    low REAL,
    precip REAL,
    made_at TEXT,
    PRIMARY KEY (day, place, kind)
);

CREATE TABLE IF NOT EXISTS feedback (
    id TEXT PRIMARY KEY,
    received_at TEXT,
    edition TEXT,
    ref TEXT,
    value TEXT
);
"""


# How alike two outlets' openings must be (weighted cosine, 0 to 1) to count as one story. Tuned on
# a week of real items: true retellings scored 0.20 to 0.79, unrelated pairs mostly under 0.18.
SAME_STORY = 0.2


def _story_words(text: str) -> set[str]:
    return set(fingerprint(text[:600]).split())


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=DELETE")  # one file on disk, friendlier to git
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.commit()
        self.db.close()

    # ---- items -------------------------------------------------------------------------

    def known_sources(self) -> set[str]:
        return {r[0] for r in self.db.execute("SELECT DISTINCT source FROM items")}

    def add_items(self, items: Iterable[dict]) -> int:
        added = 0
        fetched = iso(utcnow())
        for it in items:
            fp = fingerprint(it["title"])
            cur = self.db.execute(
                """INSERT OR IGNORE INTO items
                   (url_hash, url, section, source, title, summary, image_url, weight,
                    published_at, fetched_at, fingerprint)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (url_hash(it["url"]), it["url"], it["section"], it["source"], it["title"],
                 it.get("summary"), it.get("image_url"), it.get("weight", 1.0),
                 it["published_at"], fetched, fp),
            )
            if cur.rowcount:
                added += 1
                item_id = cur.lastrowid
                cluster = self._cluster_for(it["section"], fp, item_id, it["source"],
                                            f"{it['title']} {it.get('summary') or ''}")
                self.db.execute("UPDATE items SET cluster_id=? WHERE id=?", (cluster, item_id))
        self.db.commit()
        return added

    def _cluster_for(self, section: str, fp: str, item_id: int, source: str = "", text: str = "") -> int:
        """The story this item retells, if any. Two tests: nearly the same headline, or (for items
        from different outlets) much the same opening, weighing rare words over common ones. The
        second catches retellings with unlike headlines, such as "Quoting Anthropic" on a blog and a
        news site's "Anthropic blocks Claude from cybersecurity research"."""
        tokens = set(fp.split())
        since = iso(utcnow() - timedelta(days=4))
        rows = self.db.execute(
            "SELECT id, cluster_id, fingerprint, source, title, summary FROM items "
            "WHERE section=? AND id<>? AND fetched_at>=?", (section, item_id, since)).fetchall()
        best_id, best_sim = item_id, 0.0
        if len(tokens) >= 3:
            for row in rows:
                sim = jaccard(tokens, set((row["fingerprint"] or "").split()))
                if sim > best_sim:
                    best_sim, best_id = sim, row["cluster_id"] or row["id"]
        if best_sim >= 0.5 or not text:
            return best_id if best_sim >= 0.5 else item_id
        mine = _story_words(text)
        others = [(row, _story_words(f"{row['title']} {row['summary'] or ''}")) for row in rows]
        best_id, best_sim = item_id, 0.0
        for row, words in others:
            if row["source"] == source:  # one outlet rarely repeats itself; its boilerplate would match
                continue
            sim = weighted_overlap(mine, words, [w for _, w in others])
            if sim > best_sim:
                best_sim, best_id = sim, row["cluster_id"] or row["id"]
        return best_id if best_sim >= SAME_STORY else item_id

    def word_sets(self, section: str, days: int = 4) -> list[set[str]]:
        """Each recent item's story words: the pool that tells rare words from common ones."""
        since = iso(utcnow() - timedelta(days=days))
        return [_story_words(f"{r['title']} {r['summary'] or ''}") for r in self.db.execute(
            "SELECT title, summary FROM items WHERE section=? AND fetched_at>=?", (section, since))]

    def candidates(self, section: str, *, now: datetime, hours: int = 48, limit: int = 30,
                   interests: Iterable[str] = (), half_life: float = 24.0) -> list[dict]:
        """Best unfeatured item per story cluster, ranked by freshness, source weight,
        how many outlets covered it, and overlap with the reader's interests."""
        since = iso(now - timedelta(hours=hours))
        rows = self.db.execute(
            """SELECT i.*, (SELECT COUNT(DISTINCT j.source) FROM items j
                            WHERE j.cluster_id = i.cluster_id) AS outlets
               FROM items i
               WHERE i.section=? AND i.published_at>=? AND i.used_on IS NULL""",
            (section, since),
        ).fetchall()
        keys = [k.lower() for k in interests]
        best: dict[int, tuple[float, sqlite3.Row]] = {}
        for row in rows:
            published = parse_iso(row["published_at"]) or now
            age_h = max(0.0, (now - published).total_seconds() / 3600)
            text = f"{row['title']} {row['summary'] or ''}".lower()
            hits = sum(1 for k in keys if k in text)
            score = (row["weight"] or 1.0) * 0.5 ** (age_h / half_life)
            score *= (1 + 0.2 * min(hits, 3)) * (1 + 0.3 * ((row["outlets"] or 1) - 1))
            cluster = row["cluster_id"] or row["id"]
            if cluster not in best or score > best[cluster][0]:
                best[cluster] = (score, row)
        ranked = sorted(best.values(), key=lambda pair: pair[0], reverse=True)[:limit]
        return [
            {
                "ref": f"{section[:2]}{row['id']}",
                "title": row["title"],
                "source": row["source"],
                "published": row["published_at"],
                "outlets": row["outlets"],
                "summary": row["summary"] or "",
                "url": row["url"],
                "image_url": row["image_url"],
                "score": round(score, 3),
            }
            for score, row in ranked
        ]

    def mark_used(self, urls: Iterable[str], day: date) -> int:
        hashes = {url_hash(u) for u in urls if u}
        if not hashes:
            return 0
        marked = 0
        for h in hashes:
            row = self.db.execute("SELECT cluster_id, id FROM items WHERE url_hash=?", (h,)).fetchone()
            if row:
                cluster = row["cluster_id"] or row["id"]
                cur = self.db.execute(
                    "UPDATE items SET used_on=? WHERE (cluster_id=? OR id=?) AND used_on IS NULL",
                    (day.isoformat(), cluster, row["id"]),
                )
                marked += cur.rowcount
        self.db.commit()
        return marked

    # ---- continuity --------------------------------------------------------------------

    def record_coverage(self, day: date, section: str, entries: Iterable[tuple[str, str, list[str]]]) -> None:
        self.db.execute("DELETE FROM coverage WHERE day=? AND section=?", (day.isoformat(), section))
        for headline, summary, urls in entries:
            self.db.execute(
                "INSERT OR REPLACE INTO coverage VALUES (?,?,?,?,?)",
                (day.isoformat(), section, headline, summary, json.dumps(urls)),
            )
        self.db.commit()

    def recent_coverage(self, section: str, before: date, days: int) -> list[dict]:
        since = (before - timedelta(days=days)).isoformat()
        rows = self.db.execute(
            "SELECT day, headline, summary FROM coverage WHERE section=? AND day<? AND day>=? ORDER BY day DESC",
            (section, before.isoformat(), since),
        )
        return [dict(r) for r in rows]

    def record_lesson(self, day: date, lesson: dict) -> None:
        recall = lesson.get("exercises") or []
        core = next((x for x in recall if x.get("difficulty") == "core"), recall[0] if recall else None)
        self.db.execute(
            "INSERT OR REPLACE INTO lessons VALUES (?,?,?,?,?,?,?,?,?)",
            (day.isoformat(), lesson.get("topic_key"), lesson.get("field"), lesson.get("title"),
             lesson.get("series"), lesson.get("part"), json.dumps(lesson.get("takeaways", [])),
             core.get("prompt") if core else None, core.get("solution") if core else None),
        )
        self.db.commit()

    def recent_lessons(self, before: date, days: int) -> list[dict]:
        since = (before - timedelta(days=days)).isoformat()
        rows = self.db.execute(
            "SELECT day, topic_key, field, title, series, part FROM lessons WHERE day<? AND day>=? ORDER BY day DESC",
            (before.isoformat(), since),
        )
        return [dict(r) for r in rows]

    def recall_card(self, day: date) -> dict | None:
        """Spaced repetition: resurface a question from a lesson 2, 7, 21 or 60 days back."""
        for gap in (2, 7, 21, 60):
            row = self.db.execute(
                "SELECT day, title, recall_question, recall_answer FROM lessons WHERE day=? AND recall_question IS NOT NULL",
                ((day - timedelta(days=gap)).isoformat(),),
            ).fetchone()
            if row:
                return {"from_date": row["day"], "lesson": row["title"],
                        "question": row["recall_question"], "answer": row["recall_answer"]}
        return None

    def record_build(self, day: date, build: dict) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO builds (day, title, uses) VALUES (?,?,?)",
            (day.isoformat(), build.get("title"), json.dumps(build.get("uses", []))),
        )
        self.db.commit()

    def recent_builds(self, before: date, days: int) -> list[dict]:
        since = (before - timedelta(days=days)).isoformat()
        rows = self.db.execute(
            "SELECT day, title, status FROM builds WHERE day<? AND day>=? ORDER BY day DESC",
            (before.isoformat(), since),
        )
        return [dict(r) for r in rows]

    # ---- forecasts, so tomorrow's paper can grade today's ------------------------------

    def record_forecast(self, day: date, place: str, kind: str, high, low, precip) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO forecasts VALUES (?,?,?,?,?,?,?)",
            (day.isoformat(), place, kind, high, low, precip, iso(utcnow())),
        )
        self.db.commit()

    def forecast(self, day: date, place: str, kind: str) -> dict | None:
        row = self.db.execute(
            "SELECT high, low, precip, made_at FROM forecasts WHERE day=? AND place=? AND kind=?",
            (day.isoformat(), place, kind),
        ).fetchone()
        return dict(row) if row else None

    # ---- editions and feedback ---------------------------------------------------------

    def record_edition(self, day: date, number: int, status: str, provider: str, model: str,
                       usage: dict, notes: str = "") -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO editions VALUES (?,?,?,?,?,?,?,?)",
            (day.isoformat(), number, status, iso(utcnow()), provider, model, json.dumps(usage), notes),
        )
        self.db.commit()

    def edition_status(self, day: date) -> str | None:
        row = self.db.execute("SELECT status FROM editions WHERE day=?", (day.isoformat(),)).fetchone()
        return row["status"] if row else None

    def add_feedback(self, rows: Iterable[dict]) -> int:
        added = 0
        for r in rows:
            cur = self.db.execute(
                "INSERT OR IGNORE INTO feedback VALUES (?,?,?,?,?)",
                (r["id"], r["received_at"], r.get("edition"), r.get("ref"), r.get("value")),
            )
            added += cur.rowcount
        self.db.commit()
        return added

    def feedback_summary(self, days: int = 30) -> list[dict]:
        since = iso(utcnow() - timedelta(days=days))
        rows = self.db.execute(
            "SELECT ref, value, COUNT(*) AS n FROM feedback WHERE received_at>=? GROUP BY ref, value ORDER BY n DESC LIMIT 40",
            (since,),
        )
        return [dict(r) for r in rows]

    # ---- housekeeping ------------------------------------------------------------------

    def prune(self, keep_days: int = 60) -> int:
        cutoff = iso(datetime.now(timezone.utc) - timedelta(days=keep_days))
        cur = self.db.execute("DELETE FROM items WHERE fetched_at<?", (cutoff,))
        self.db.commit()
        self.db.execute("VACUUM")  # the file is committed daily; keep it compact
        return cur.rowcount

    def stats(self) -> dict:
        q = lambda sql: self.db.execute(sql).fetchone()[0]  # noqa: E731
        return {
            "items": q("SELECT COUNT(*) FROM items"),
            "sources": q("SELECT COUNT(DISTINCT source) FROM items"),
            "clusters": q("SELECT COUNT(DISTINCT cluster_id) FROM items"),
            "featured": q("SELECT COUNT(*) FROM items WHERE used_on IS NOT NULL"),
            "editions": q("SELECT COUNT(*) FROM editions"),
            "lessons": q("SELECT COUNT(*) FROM lessons"),
            "builds": q("SELECT COUNT(*) FROM builds"),
        }
