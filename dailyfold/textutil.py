"""Small text, URL and time helpers shared by collectors, the store and the renderer."""
from __future__ import annotations

import hashlib
import html
import math
import re
import unicodedata
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_TAGS = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")
_TRACKING = re.compile(r"^(utm_|fbclid$|gclid$|mc_|ref$|ref_src$|cmpid$|ncid$|smid$|taid$|sr_share$)")
_STOP = set(
    "a an and are as at be by for from has have how in into is it its new of on or that the this to "
    "was what when where which who why will with after over about than their them they these more most "
    "says say said study shows could may might can just now first".split()
)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def strip_html(text: str | None) -> str:
    if not text:
        return ""
    text = re.sub(r"<(script|style)\b.*?</\1>", " ", text, flags=re.S | re.I)
    return clean(html.unescape(_TAGS.sub(" ", text)))


def clean(text: str | None) -> str:
    return _SPACE.sub(" ", text or "").strip()


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rsplit(" ", 1)[0]
    return cut.rstrip(",;:.") + "…"


def slugify(text: str, limit: int = 60) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:limit] or "item"


def canonical_url(url: str) -> str:
    parts = urlsplit(url.strip())
    host = parts.netloc.lower()
    for prefix in ("www.", "m.", "amp."):
        if host.startswith(prefix):
            host = host[len(prefix):]
    query = [(k, v) for k, v in parse_qsl(parts.query) if not _TRACKING.match(k)]
    path = re.sub(r"/amp/?$", "", parts.path).rstrip("/") or "/"
    return urlunsplit(("https", host, path, urlencode(query), ""))


def url_hash(url: str) -> str:
    return hashlib.sha1(canonical_url(url).encode()).hexdigest()[:16]


def fingerprint(title: str) -> str:
    """Order-free token set used to spot the same story told by different outlets."""
    text = unicodedata.normalize("NFKD", title.lower())
    tokens = set()
    for word in re.findall(r"[a-z0-9]+", text):
        if word in _STOP or len(word) < 3:
            continue
        tokens.add(word[:-1] if len(word) > 4 and word.endswith("s") else word)
    return " ".join(sorted(tokens))


def weighted_overlap(a: set[str], b: set[str], corpus: list[set[str]]) -> float:
    """Cosine similarity of two word sets, each word weighted by how rare it is in `corpus`."""
    shared = a & b
    if not shared:
        return 0.0
    n = len(corpus) + 2
    def weight(word: str) -> float:
        return max(math.log(n / (1 + sum(1 for doc in corpus if word in doc))), 0.0)
    w = {word: weight(word) for word in a | b}
    norm = math.sqrt(sum(w[x] ** 2 for x in a)) * math.sqrt(sum(w[x] ** 2 for x in b))
    return sum(w[x] ** 2 for x in shared) / norm if norm else 0.0


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def roman(n: int) -> str:
    out = []
    for value, numeral in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
                           (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= value:
            out.append(numeral)
            n -= value
    return "".join(out)
