"""Preference matching and random weighted Date Night title selection."""

from __future__ import annotations

import json
import re
import secrets
from typing import Any

from .thesaurus import get_thesaurus_synonyms, stem_word_variants

_RNG = secrets.SystemRandom()

_MULTI_WORD_PHRASES: tuple[str, ...] = (
    "science fiction",
    "sci fi",
    "true crime",
    "feel good",
    "martial arts",
    "stand up",
    "rom com",
    "film noir",
    "coming of age",
    "dark comedy",
    "supernatural",
)

_STOP_WORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "any",
        "find",
        "for",
        "good",
        "i",
        "like",
        "me",
        "movie",
        "movies",
        "new",
        "night",
        "or",
        "something",
        "show",
        "shows",
        "series",
        "some",
        "the",
        "tv",
        "want",
        "watch",
        "we",
        "with",
    }
)

_INTEREST_SYNONYMS: dict[str, tuple[str, ...]] = {
    "sci-fi": ("science fiction", "sci-fi & fantasy", "sci-fi", "futuristic"),
    "scifi": ("science fiction", "sci-fi & fantasy", "sci-fi", "futuristic"),
    "sci fi": ("science fiction", "sci-fi & fantasy", "sci-fi", "futuristic"),
    "science fiction": ("science fiction", "sci-fi & fantasy", "sci-fi"),
    "space": ("science fiction", "sci-fi & fantasy", "space", "astronaut", "galaxy", "orbit"),
    "romcom": ("romance", "comedy"),
    "rom com": ("romance", "comedy"),
    "romantic": ("romance", "love", "relationship"),
    "love": ("romance", "love"),
    "funny": ("comedy", "humor", "hilarious", "laugh"),
    "humor": ("comedy", "humor"),
    "laugh": ("comedy", "hilarious"),
    "feel good": ("comedy", "family", "romance", "music", "heartwarming"),
    "scary": ("horror", "thriller", "terror", "supernatural"),
    "spooky": ("horror", "mystery", "ghost", "supernatural"),
    "creepy": ("horror", "thriller", "mystery"),
    "animated": ("animation", "animated"),
    "cartoon": ("animation", "family"),
    "anime": ("animation", "anime"),
    "doc": ("documentary",),
    "docu": ("documentary",),
    "kids": ("family", "animation", "kids"),
    "wholesome": ("family", "animation"),
    "suspense": ("thriller", "mystery", "crime"),
    "whodunit": ("mystery", "crime", "detective"),
    "detective": ("mystery", "crime", "detective", "investigation"),
    "fantasy": ("fantasy", "sci-fi & fantasy", "magic"),
    "magic": ("fantasy", "sci-fi & fantasy", "magic", "wizard"),
    "superhero": ("action", "adventure", "science fiction", "hero", "marvel", "dc"),
    "heist": ("crime", "thriller", "action", "heist", "robbery"),
    "historical": ("history", "war", "historical"),
    "martial arts": ("action", "martial arts", "kung fu"),
    "true crime": ("crime", "documentary", "mystery", "murder"),
    "dark comedy": ("comedy", "crime", "thriller", "dark comedy"),
    "musical": ("music", "musical"),
    "christmas": ("christmas", "xmas", "holiday", "santa", "festive", "winter"),
    "xmas": ("christmas", "xmas", "holiday", "santa", "festive", "winter"),
    "holiday": ("holiday", "christmas", "xmas", "festive", "season"),
    "nudity": ("nudity", "nude", "sexual content"),
    "action": ("action", "combat", "martial arts", "stunt", "explosive"),
    "comedy": ("comedy", "humor", "humorous", "funny", "laugh", "hilarious", "satire"),
    "romance": ("romance", "romantic", "love", "passion", "heartbreak"),
    "thriller": ("thriller", "suspense", "tension", "conspiracy"),
    "horror": ("horror", "terror", "scary", "supernatural", "slasher"),
    "cozy": ("cozy", "cosy", "heartwarming", "feel good", "family", "romance"),
}

_DECADE_RANGES: dict[str, tuple[int, int]] = {
    "70s": (1970, 1979),
    "1970s": (1970, 1979),
    "80s": (1980, 1989),
    "1980s": (1980, 1989),
    "90s": (1990, 1999),
    "1990s": (1990, 1999),
    "2000s": (2000, 2009),
    "2010s": (2010, 2019),
    "2020s": (2020, 2029),
    "recent": (2022, 2099),
    "classic": (1900, 1995),
    "retro": (1970, 1999),
}


def parse_interest_terms(raw: str) -> list[str]:
    """Parse free-text user preferences into clean normalized interest tokens/phrases."""
    text = (raw or "").strip().lower()
    if not text:
        return []

    tokens: list[str] = []
    seen: set[str] = set()

    def _add(tok: str) -> None:
        clean = tok.strip(" .,:;!?\"'()[]{}")
        if not clean or clean in _STOP_WORDS or clean in seen:
            return
        seen.add(clean)
        tokens.append(clean)

    # Extract explicit separators first, preserving multi-word expressions inside each chunk
    chunks = re.split(r"[,;/&\n+]+|\band\b", text)
    for chunk in chunks:
        c = " ".join(chunk.split())
        if not c:
            continue
        for phrase in _MULTI_WORD_PHRASES:
            if phrase in c:
                _add(phrase)
                c = c.replace(phrase, " ").strip()
        for word in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", c):
            if word == "sci-fi":
                _add("sci-fi")
            elif len(word) >= 2:
                _add(word)
    return tokens


def _word_match(needle: str, haystack: str) -> bool:
    if not needle or not haystack:
        return False
    if " " in needle or "-" in needle or "&" in needle:
        return needle in haystack
    if len(needle) >= 4 and needle.isalpha():
        return re.search(rf"\b{re.escape(needle)}(?:s|es|ed|d)?\b", haystack) is not None
    return re.search(rf"\b{re.escape(needle)}\b", haystack) is not None


def _score_alias_bucket(
    aliases: tuple[str, ...] | list[str],
    *,
    genres: list[str],
    title_low: str,
    reasons: list[str],
    overview_low: str,
    genre_w: int,
    title_w: int,
    reason_w: int,
    overview_w: int,
) -> int:
    """Return the highest field-weighted match score across a set of term aliases."""
    best = 0
    for alias in aliases:
        if any(alias == g or _word_match(alias, g) for g in genres):
            best = max(best, genre_w)
        elif _word_match(alias, title_low):
            best = max(best, title_w)
        elif any(_word_match(alias, r) for r in reasons):
            best = max(best, reason_w)
        elif _word_match(alias, overview_low):
            best = max(best, overview_w)
        if best >= genre_w:
            break
    return best


def score_row_for_terms(row: dict[str, Any], terms: list[str]) -> tuple[int, list[str]]:
    """Score one media_items row against user interest terms, cinema aliases, and English thesaurus."""
    if not terms:
        return 0, []

    genres = [str(g).strip().lower() for g in json.loads(row.get("genres_json") or "[]")]
    reasons = [str(r).strip().lower() for r in json.loads(row.get("rating_reasons_json") or "[]")]
    title_low = str(row.get("title") or "").lower()
    overview_low = str(row.get("overview") or "").lower()
    year = row.get("release_year")

    total_score = 0
    matched: list[str] = []

    for term in terms:
        term_score = 0

        year_range = _DECADE_RANGES.get(term)
        if year_range and isinstance(year, int) and year_range[0] <= year <= year_range[1]:
            term_score = max(term_score, 3)

        # 1. Exact term + morphological base forms + cinema-specific alias map
        primary_aliases = list(_INTEREST_SYNONYMS.get(term, (term,)))
        if term not in primary_aliases:
            primary_aliases.insert(0, term)
        for stem in stem_word_variants(term):
            if stem not in primary_aliases:
                primary_aliases.append(stem)

        term_score = max(
            term_score,
            _score_alias_bucket(
                primary_aliases,
                genres=genres,
                title_low=title_low,
                reasons=reasons,
                overview_low=overview_low,
                genre_w=4,
                title_w=3,
                reason_w=2,
                overview_w=1,
            ),
        )

        # 2. Cloned offline English thesaurus expansion (slightly lower tie-break weights vs direct hits)
        if term_score < 3:
            thesaurus_aliases = get_thesaurus_synonyms(term)
            if thesaurus_aliases:
                term_score = max(
                    term_score,
                    _score_alias_bucket(
                        thesaurus_aliases,
                        genres=genres,
                        title_low=title_low,
                        reasons=reasons,
                        overview_low=overview_low,
                        genre_w=3,
                        title_w=2,
                        reason_w=2,
                        overview_w=1,
                    ),
                )

        if term_score > 0:
            total_score += term_score
            matched.append(term)

    return total_score, matched


def select_date_night_candidate(
    rows: list[dict[str, Any]],
    user1_interests: str,
    user2_interests: str,
    *,
    exclude_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Select one random Date Night match prioritizing shared overlap between both users' preferences."""
    if not rows:
        return {
            "media_id": None,
            "match_tier": "none",
            "matched_user1": [],
            "matched_user2": [],
            "candidate_count": 0,
            "cycled": False,
        }

    excluded = set(exclude_ids or [])
    eligible = [r for r in rows if r["id"] not in excluded]
    cycled = False
    if not eligible:
        eligible = rows
        cycled = True

    terms1 = parse_interest_terms(user1_interests)
    terms2 = parse_interest_terms(user2_interests)

    if not terms1 and not terms2:
        chosen = _RNG.choice(eligible)
        return {
            "media_id": chosen["id"],
            "match_tier": "random",
            "matched_user1": [],
            "matched_user2": [],
            "candidate_count": len(eligible),
            "cycled": cycled,
        }

    scored: list[dict[str, Any]] = []
    for row in eligible:
        s1, m1 = score_row_for_terms(row, terms1)
        s2, m2 = score_row_for_terms(row, terms2)
        scored.append({"row": row, "s1": s1, "s2": s2, "m1": m1, "m2": m2})

    if terms1 and terms2:
        both_pool = [c for c in scored if c["s1"] > 0 and c["s2"] > 0]
        if both_pool:
            both_pool.sort(
                key=lambda c: (
                    min(c["s1"], c["s2"]),
                    c["s1"] + c["s2"],
                    float(c["row"].get("rating") or 0.0),
                    int(c["row"].get("vote_count") or 0),
                ),
                reverse=True,
            )
            top_min = min(both_pool[0]["s1"], both_pool[0]["s2"])
            band = [c for c in both_pool[:40] if min(c["s1"], c["s2"]) >= max(1, top_min - 2)]
            picked = _RNG.choice(band or both_pool[:15])
            return {
                "media_id": picked["row"]["id"],
                "match_tier": "both",
                "matched_user1": picked["m1"],
                "matched_user2": picked["m2"],
                "candidate_count": len(both_pool),
                "cycled": cycled,
            }

        partial_pool = [c for c in scored if c["s1"] > 0 or c["s2"] > 0]
        if partial_pool:
            partial_pool.sort(
                key=lambda c: (
                    c["s1"] + c["s2"],
                    float(c["row"].get("rating") or 0.0),
                    int(c["row"].get("vote_count") or 0),
                ),
                reverse=True,
            )
            top_sum = partial_pool[0]["s1"] + partial_pool[0]["s2"]
            band = [c for c in partial_pool[:35] if (c["s1"] + c["s2"]) >= max(1, top_sum - 2)]
            picked = _RNG.choice(band or partial_pool[:15])
            return {
                "media_id": picked["row"]["id"],
                "match_tier": "partial",
                "matched_user1": picked["m1"],
                "matched_user2": picked["m2"],
                "candidate_count": len(partial_pool),
                "cycled": cycled,
            }

        return {
            "media_id": None,
            "match_tier": "none",
            "matched_user1": [],
            "matched_user2": [],
            "candidate_count": 0,
            "cycled": cycled,
        }

    # Single-side interest list entered
    single_key = "s1" if terms1 else "s2"
    single_pool = [c for c in scored if c[single_key] > 0]
    if single_pool:
        single_pool.sort(
            key=lambda c: (
                c[single_key],
                float(c["row"].get("rating") or 0.0),
                int(c["row"].get("vote_count") or 0),
            ),
            reverse=True,
        )
        top_score = single_pool[0][single_key]
        band = [c for c in single_pool[:40] if c[single_key] >= max(1, top_score - 2)]
        picked = _RNG.choice(band or single_pool[:15])
        return {
            "media_id": picked["row"]["id"],
            "match_tier": "single",
            "matched_user1": picked["m1"],
            "matched_user2": picked["m2"],
            "candidate_count": len(single_pool),
            "cycled": cycled,
        }

    return {
        "media_id": None,
        "match_tier": "none",
        "matched_user1": [],
        "matched_user2": [],
        "candidate_count": 0,
        "cycled": cycled,
    }
