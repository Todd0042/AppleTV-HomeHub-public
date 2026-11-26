"""Offline English thesaurus loader compiled from LibreOffice MyThes / WordNet 2.1."""

from __future__ import annotations

import gzip
from functools import lru_cache
from pathlib import Path

_THESAURUS_PATH = Path(__file__).resolve().parent / "data" / "thesaurus_en.tsv.gz"

# Canonical TMDB/HomeHub genres already map cleanly via curated cinema aliases and
# genre tags; expanding them with general-purpose dictionary senses introduces noise
# (e.g., "action" -> "lawsuit", "romance" -> "Latin language").
_CANONICAL_GENRES: frozenset[str] = frozenset(
    {
        "action",
        "adventure",
        "animation",
        "comedy",
        "crime",
        "documentary",
        "drama",
        "family",
        "fantasy",
        "history",
        "horror",
        "music",
        "mystery",
        "romance",
        "science fiction",
        "sci-fi",
        "thriller",
        "war",
        "western",
    }
)


@lru_cache(maxsize=1)
def _load_thesaurus() -> dict[str, tuple[str, ...]]:
    """Load the compressed English synonym index into memory once on first lookup."""
    if not _THESAURUS_PATH.exists():
        return {}
    entries: dict[str, tuple[str, ...]] = {}
    with gzip.open(_THESAURUS_PATH, "rt", encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if not line or "\t" not in line:
                continue
            head, raw_syns = line.split("\t", 1)
            entries[head] = tuple(s for s in raw_syns.split("|") if s)
    return entries


def stem_word_variants(word: str) -> list[str]:
    """Return conservative singular/base morphological candidates for an English word."""
    w = (word or "").strip().lower()
    if len(w) < 4 or " " in w or not w.replace("-", "").isalpha():
        return []

    candidates: list[str] = []

    def _push(val: str) -> None:
        if len(val) >= 3 and val != w and val not in candidates:
            candidates.append(val)

    if w.endswith("ies") and len(w) > 4:
        _push(w[:-3] + "y")
    elif w.endswith("ves") and len(w) > 4:
        _push(w[:-3] + "f")
        _push(w[:-3] + "fe")
    elif w.endswith(("ches", "shes", "sses", "xes", "zes")) and len(w) > 4:
        _push(w[:-2])
    elif w.endswith("s") and not w.endswith("ss"):
        _push(w[:-1])

    if w.endswith("ing") and len(w) > 5:
        stem = w[:-3]
        _push(stem)
        _push(stem + "e")
        if len(stem) >= 3 and stem[-1] == stem[-2]:
            _push(stem[:-1])
    elif w.endswith("ed") and len(w) > 4:
        stem = w[:-2]
        _push(stem)
        _push(stem + "e")
        if len(stem) >= 3 and stem[-1] == stem[-2]:
            _push(stem[:-1])

    return candidates


def get_thesaurus_synonyms(term: str, *, max_synonyms: int = 14) -> tuple[str, ...]:
    """Look up offline English synonyms for any non-genre user term or phrase."""
    clean = " ".join((term or "").strip().lower().split())
    if not clean or clean in _CANONICAL_GENRES:
        return ()

    table = _load_thesaurus()
    if not table:
        return ()

    seen: set[str] = {clean}
    results: list[str] = []
    lookup_keys = [clean, *stem_word_variants(clean)]

    for key in lookup_keys:
        for syn in table.get(key, ()):
            if syn in seen:
                continue
            seen.add(syn)
            results.append(syn)
            if len(results) >= max_synonyms:
                return tuple(results)

    return tuple(results)
