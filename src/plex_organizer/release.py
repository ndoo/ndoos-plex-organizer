from __future__ import annotations

import re
from dataclasses import dataclass

EXTRA_EDITIONS = ("Criterion Collection", "Remastered", "Anniversary Edition", "3D")

_TAG = re.compile(r"\{edition-([^}]+)\}")
_NOISE = re.compile(r"\[[^\]]*(?:trailer|featurette)[^\]]*\]", re.I)
_EPISODE = re.compile(r"^s\d{1,2}(?:e\d{1,3}(?:-?e?\d{1,3})*)?$")
_YEAR = re.compile(r"^(?:19|20)\d{2}$")

# (canonical name or template, pattern, key in EXTRA_EDITIONS or None), in output order
_EDITIONS: tuple[tuple[str, re.Pattern, str | None], ...] = tuple(
    (name, re.compile(rf"(?<![a-z0-9])(?:{pat})(?![a-z0-9])"), extra)
    for name, pat, extra in (
        ("Unrated", r"unrated", None),
        ("Uncut", r"uncut", None),
        ("Remastered", r"(?:4k )?remaster(?:ed)?", "Remastered"),
        ("Director's Cut", r"directors? cut", None),
        ("Extended", r"extended(?: (?:cut|edition|version))?", None),
        ("Theatrical", r"theatrical(?: (?:cut|edition|version))?", None),
        ("Final Cut", r"final cut", None),
        ("Ultimate Cut", r"ultimate cut", None),
        ("Ultimate Edition", r"ultimate edition", None),
        ("International Cut", r"international cut", None),
        ("Alternate Cut", r"alternate cut", None),
        ("Rogue Cut", r"rogue cut", None),
        ("Assembly Cut", r"assembly cut", None),
        ("Special Edition", r"special edition", None),
        ("Open Matte", r"open matte", None),
        ("IMAX", r"imax(?: enhanced)?", None),
        ("Black and Chrome", r"black (?:and|&) chrome", None),
        ("Black and White", r"black (?:and|&) white", None),
        ("{0}Anniversary Edition", r"(\d{2,3}(?:th|st|nd|rd) )?anniversary(?: edition)?", "Anniversary Edition"),
        ("Criterion Collection", r"criterion(?:\d{4})?(?: collection)?", "Criterion Collection"),
        ("3D", r"3d", "3D"),
    )
)

_SOURCES: tuple[tuple[str, re.Pattern], ...] = tuple(
    (name, re.compile(rf"(?<![a-z0-9])(?:{pat})(?![a-z0-9])"))
    for name, pat in (
        ("Remux", r"remux"),
        ("WEB-DL", r"web[ -]?dl|web"),
        ("WEBRip", r"web[ -]?rip"),
        ("BluRay", r"blu[ -]?ray|bdrip|brrip"),
        ("HDTV", r"hdtv"),
        ("DVD", r"dvd(?:rip)?"),
    )
)
_HYBRID = re.compile(r"(?<![a-z0-9])hybrid(?![a-z0-9])")
_HDR: tuple[tuple[str, re.Pattern], ...] = (
    ("DV", re.compile(r"(?<![a-z0-9])(?:dv|dovi|dolby ?vision)(?![a-z0-9])")),
    ("HDR", re.compile(r"(?<![a-z0-9])(?:hdr(?:10)?(?:\+|p|plus)?|hlg)(?![a-z0-9])")),
)


@dataclass(frozen=True)
class Release:
    edition: str | None = None
    source: str | None = None
    hdr: str | None = None


def tag(stem: str) -> str | None:
    m = _TAG.search(stem)
    return m.group(1).strip() if m else None


def _key(token: str) -> str:
    return re.sub(r"[^a-z0-9]", "", token.lower())


def _split(tokens: list[str], year: int | None, episode: bool) -> int | None:
    """Index of the token that ends the title part: the episode code, or the year."""
    if episode:
        return next((i for i, t in enumerate(tokens) if _EPISODE.match(t.lower())), None)
    years = [i for i, t in enumerate(tokens) if _YEAR.match(t)]
    if not years:
        return None
    wanted = [i for i in years if year and tokens[i] == str(year)]
    return wanted[0] if wanted else years[-1]


def parse(
    stem: str,
    titles: tuple[str, ...] | list[str] = (),
    *,
    year: int | None = None,
    episode: bool = False,
    extra_editions: tuple[str, ...] | list[str] = EXTRA_EDITIONS,
) -> Release:
    """Edition and source wording of a file or folder name (extension already removed).

    `titles` are the Plex titles of the item; their words are not read as release wording.
    """
    tagged = tag(stem)
    text = _TAG.sub(" ", _NOISE.sub(" ", stem))
    text = re.sub(r"[._()\[\]{}]", " ", text).replace("'", "").replace("\u2019", "")
    tokens = text.split()
    cut = _split(tokens, year, episode)
    if cut is None:
        return Release(tagged, None)
    ignore: dict[str, int] = {}
    for title in titles:
        for word in re.sub(r"['\u2019]", "", title or "").split():
            if _key(word):
                ignore[_key(word)] = ignore.get(_key(word), 0) + 1
    kept: list[list[str]] = []
    for part in (tokens[:cut], tokens[cut + 1:]):
        out = []
        for t in part:
            k = _key(t)
            if ignore.get(k):
                ignore[k] -= 1
            else:
                out.append(t)
        kept.append(out)
    scan = " ".join(kept[0]).lower() + " | " + " ".join(kept[1]).lower()

    enabled = {e.lower() for e in extra_editions}
    editions: list[str] = []
    demoted: list[str] = []
    for name, pat, extra in _EDITIONS:
        m = pat.search(scan)
        if not m and name == "Director's Cut" and "DC" in kept[1]:
            m = True
        if not m:
            continue
        if "{0}" in name:
            name = name.format(m.group(1) or "")
        (editions if extra is None or extra.lower() in enabled else demoted).append(name)

    source = next((name for name, pat in _SOURCES if pat.search(scan)), None)
    if _HYBRID.search(scan):
        source = f"Hybrid {source}" if source else "Hybrid"
    source = " ".join(filter(None, [source, *demoted])) or None
    hdr = next((name for name, pat in _HDR if pat.search(scan)), None)
    return Release(tagged or " ".join(editions) or None, source, hdr)
