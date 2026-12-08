"""A check for the habits of machine-written prose. It doesn't rewrite anything: it records what
slipped past the prompts, so the run log and `dailyfold status` show whether the rules hold."""
from __future__ import annotations

import re

_WORDS = ("delve", "delves", "tapestry", "realm", "testament", "pivotal", "seamless", "seamlessly",
          "leverage", "leverages", "unlock", "unlocks", "foster", "fosters",
          "underscore", "underscores", "showcase", "showcases", "multifaceted", "ever-evolving",
          "cutting-edge", "groundbreaking", "paradigm", "game changer", "game-changer", "game-changing")
_PHRASES = ("it's not just", "it is not just", "here's the thing", "here's why", "in other words",
            "simply put", "at its core", "when it comes to", "it's worth noting", "it is worth noting",
            "pave the way", "paves the way", "a significant step", "raises important questions",
            "only time will tell", "remains to be seen", "a growing body of", "the catch?")
_PATTERN = re.compile(r"\b(" + "|".join(re.escape(w) for w in _WORDS + _PHRASES) + r")\b", re.IGNORECASE)
_QUOTED = re.compile(r"[\"“][^\"”]*[\"”]")


def _texts(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            if key not in ("sources", "url", "image_url", "figure_svg", "code") and not key.startswith("_"):
                yield from _texts(item)
    elif isinstance(value, list):
        for item in value:
            yield from _texts(item)


def tells(section: dict, limit: int = 12) -> list[str]:
    """Stock words and moves found outside quotation marks, plus fields with several em dashes."""
    found: list[str] = []
    for text in _texts(section):
        own = _QUOTED.sub(" ", text)  # the original writers may use whatever words they like
        found += [m.group(1).lower() for m in _PATTERN.finditer(own)]
        if own.count("—") > 1:
            found.append(f"{own.count('—')} em dashes in one field")
    return list(dict.fromkeys(found))[:limit]
