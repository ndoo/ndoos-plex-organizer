from __future__ import annotations

import csv
import fnmatch
import os
import posixpath
import re
import time
from collections import defaultdict
from dataclasses import replace

from . import naming, release
from .config import DISC_DIRS, Config
from .delugeidx import DelugeIndex
from .model import MediaFile, Op, PlexItem
from .pathmap import PathMapper
from .plexsrc import path_excluded


_NORMALIZED = re.compile(r"^(.+? \(\d{4}\))")


def _annotate(cfg: Config, item: PlexItem, origins: dict[str, list[str]]) -> None:
    """Read each file's edition, source and HDR type from its current and earlier names."""
    episode = item.kind == "episode"
    titles = [item.show_title or item.title] + [t for _, t in item.episodes]
    opts = dict(year=item.year, episode=episode, extra_editions=cfg.naming.extra_editions)
    for f in item.files:
        stem = posixpath.splitext(posixpath.basename(f.path))[0]
        edition, source, hdr = release.tag(stem), None, f.hdr
        for path in [*origins.get(f.path, ()), f.path]:
            name = release.parse(posixpath.splitext(posixpath.basename(path))[0], titles, **opts)
            folder = release.parse(posixpath.basename(posixpath.dirname(path)), titles, **opts)
            edition = edition or name.edition
            source = source or name.source or folder.source
            hdr = hdr or name.hdr or folder.hdr
        f.edition, f.source, f.hdr = edition, source, hdr


def _edition(item: PlexItem, f: MediaFile) -> str | None:
    return item.edition or f.edition


def _join_editions(items: list[PlexItem]) -> list[PlexItem]:
    """Join the items Plex lists per edition of one movie, so their versions are labelled together."""
    groups: dict[tuple, list[PlexItem]] = defaultdict(list)
    for it in items:
        if it.kind == "movie" and it.year and not it.dst_override:
            groups[(it.library, it.root, it.title, it.year, it.id_tag)].append(it)
        else:
            groups[(id(it),)].append(it)
    out = []
    for members in groups.values():
        if len(members) == 1:
            out.append(members[0])
            continue
        index: dict[tuple[int, int], int] = {}
        files = [
            replace(f, media_index=index.setdefault((n, f.media_index), len(index)), edition=_edition(it, f))
            for n, it in enumerate(members)
            for f in it.files
        ]
        out.append(replace(members[0], edition=None, files=files))
    return out


def _labels(item: PlexItem, size_of=lambda p: 0) -> dict[int, str | None]:
    """Version labels per media index; None for the only version of an item or of one of its editions."""
    first: dict[int, MediaFile] = {}
    for f in item.files:
        first.setdefault(f.media_index, f)
    movie = item.kind == "movie"
    groups: dict[str | None, list[int]] = defaultdict(list)
    for mi, f in first.items():
        groups[_edition(item, f) if movie else None].append(mi)
    out: dict[int, str | None] = {}
    for members in groups.values():
        if len(members) < 2:
            labels = {mi: "" for mi in members}
        else:
            labels = {mi: naming.media_label(first[mi].resolution, first[mi].hdr, first[mi].source) for mi in members}
        if not movie:
            labels = {mi: " ".join(filter(None, [lab, first[mi].edition])) for mi, lab in labels.items()}
        counts: dict[str, int] = defaultdict(int)
        for lab in labels.values():
            counts[lab] += 1
        seen: dict[str, int] = defaultdict(int)
        for mi in sorted(members, key=lambda mi: (size_of(first[mi].path), first[mi].path)):
            lab = labels[mi]
            if counts[lab] > 1 or (not lab and len(members) > 1):
                seen[lab] += 1
                lab = f"{lab} #{seen[lab]}".strip()
            out[mi] = lab or None
    return out


def _destinations(item: PlexItem, part_paths: tuple[str, ...] = (), size_of=lambda p: 0) -> list[tuple[MediaFile, str]]:
    labels = _labels(item, size_of)
    split = item.kind == "movie" and any(fnmatch.fnmatch(f.path, g) for f in item.files for g in part_paths)
    order = {f.path: n for n, f in enumerate(sorted(item.files, key=lambda f: f.path), 1)}
    if item.dst_override:
        return [(f, item.dst_override[f.path]) for f in item.files]
    out = []
    for f in item.files:
        ext = posixpath.splitext(f.path)[1]
        part = f.part_index + 1 if f.part_count > 1 else None
        label = labels.get(f.media_index)
        if split:
            part, label = order[f.path], None
        if item.kind == "movie":
            folder, fname = naming.movie_names(
                item.title, item.year, ext, edition=_edition(item, f), label=label, part=part, id_tag=item.id_tag
            )
            dst = posixpath.join(item.root, folder, fname)
        else:
            show, season, fname = naming.episode_names(
                item.show_title or item.title,
                item.show_year,
                item.season or 0,
                item.episodes,
                ext,
                label=label,
                part=part,
                id_tag=item.id_tag,
            )
            dst = posixpath.join(item.root, show, season, fname)
        out.append((f, dst))
    return out


_COUNTER = re.compile(r" #\d+(?=\.)")


def _only_counter_differs(src: str, dst: str) -> bool:
    return (
        posixpath.dirname(src) == posixpath.dirname(dst)
        and bool(_COUNTER.search(posixpath.basename(src)) and _COUNTER.search(posixpath.basename(dst)))
        and _COUNTER.sub("", posixpath.basename(src)) == _COUNTER.sub("", posixpath.basename(dst))
    )


def _title_changed(src: str, dst: str) -> bool:
    a, b = _NORMALIZED.match(posixpath.basename(src)), _NORMALIZED.match(posixpath.basename(dst))
    return bool(a and b and a.group(1) != b.group(1))


SUB_DIRS = {"subs", "sub", "subtitles", "subtitle"}


def _sidecars(cfg: Config, mapper: PathMapper, src: str, dst: str) -> list[tuple[str, str]]:
    src_dir, src_name = posixpath.split(src)
    stem = posixpath.splitext(src_name)[0]
    dst_dir = posixpath.dirname(dst)
    dst_stem = posixpath.splitext(posixpath.basename(dst))[0]
    scan = [src_dir]
    try:
        scan += [posixpath.join(src_dir, d) for d in sorted(os.listdir(mapper.to_local(src_dir)))
                 if d.lower() in SUB_DIRS and os.path.isdir(os.path.join(mapper.to_local(src_dir), d))]
    except OSError:
        return []
    out = []
    for directory in scan:
        try:
            names = os.listdir(mapper.to_local(directory))
        except OSError:
            continue
        for n in sorted(names):
            if (directory == src_dir and n == src_name) or not n.startswith(stem + "."):
                continue
            if posixpath.splitext(n)[1].lower() not in cfg.naming.sidecar_exts:
                continue
            out.append((posixpath.join(directory, n), posixpath.join(dst_dir, dst_stem + n[len(stem):])))
    return out


def _torrent_excluded(cfg: Config, index: DelugeIndex, tid: str) -> bool:
    t = index.torrents[tid]
    ex = cfg.exclude
    return (
        tid in ex.torrents
        or any(fnmatch.fnmatch(t.name, g) for g in ex.torrents)
        or bool(t.label and t.label in ex.torrent_labels)
    )


def build_plan(
    cfg: Config,
    items: list[PlexItem],
    mapper: PathMapper,
    index: DelugeIndex | None,
    *,
    settle: bool = False,
    origins: dict[str, list[str]] | None = None,
) -> list[Op]:
    ops: list[Op] = []

    def size_of(path: str) -> int:
        try:
            return os.path.getsize(mapper.to_local(path))
        except OSError:
            return 0

    for item in items:
        if item.kind in ("movie", "episode"):
            _annotate(cfg, item, origins or {})
    for item in _join_editions(items):
        title = item.show_title or item.title
        for f, dst in _destinations(item, cfg.naming.part_paths, size_of):
            is_sub = item.kind == "custom" and posixpath.splitext(f.path)[1].lower() in cfg.naming.sidecar_exts
            pairs = [(f.path, dst, False)]
            if not is_sub:
                pairs += [(s, d, True) for s, d in _sidecars(cfg, mapper, f.path, dst)]
            for src, d, is_side in pairs:
                op = Op(item.library, item.root, src, d, title, sidecar=is_side)
                if src == d or _only_counter_differs(src, d):
                    op.dst, op.action, op.reason = src, "ok", "already named"
                elif item.kind == "movie" and not item.year:
                    op.action, op.reason = "skip", "no year (unmatched in Plex)"
                elif item.kind == "movie" and _title_changed(src, d) and not any(
                    fnmatch.fnmatch(src, g) for g in cfg.accept_title_changes
                ):
                    op.action, op.reason = "skip", "Plex match changed; review"
                ops.append(op)

    by_src: dict[str, Op] = {}
    for op in ops:
        if op.src in by_src:
            op.action, op.reason = "skip", "file claimed by another item"
        else:
            by_src[op.src] = op

    seen_dst: dict[str, Op] = {op.dst: op for op in ops if op.action == "ok"}
    for op in ops:
        local_src = mapper.to_local(op.src)
        if index is not None:
            hit = index.lookup(mapper.to_deluge(op.src))
            if hit:
                op.owner = hit[0]
        if op.action != "move":
            seen_dst.setdefault(op.dst, op)
            continue
        if DISC_DIRS & set(op.src.split("/")):
            op.action, op.reason = "skip", "inside disc structure"
        elif path_excluded(cfg, op.src):
            op.action, op.reason = "skip", "excluded path"
        elif not os.path.exists(local_src):
            op.action, op.reason = "skip", "source missing"
        elif op.dst in seen_dst:
            op.action, op.reason = "skip", "duplicate target"
        elif os.path.exists(mapper.to_local(op.dst)) and (op.dst not in by_src or by_src[op.dst].action != "move"):
            op.action, op.reason = "skip", "target exists"
        elif op.owner != "free" and index is not None:
            if _torrent_excluded(cfg, index, op.owner):
                op.action, op.reason = "skip", "excluded torrent"
            elif index.torrents[op.owner].busy:
                op.action, op.reason = "skip", "torrent busy"
            elif settle and not index.torrents[op.owner].complete:
                op.action, op.reason = "skip", "torrent incomplete"
        elif settle and time.time() - os.path.getmtime(local_src) < cfg.settle_seconds:
            op.action, op.reason = "skip", "recently modified"
        seen_dst.setdefault(op.dst, op)

    if index is not None:
        _torrent_pass(cfg, mapper, index, ops, by_src)
    return ops


def _torrent_pass(cfg: Config, mapper: PathMapper, index: DelugeIndex, ops: list[Op], by_src: dict[str, Op]) -> None:
    groups: dict[str, list[Op]] = defaultdict(list)
    for op in ops:
        if op.owner != "free":
            groups[op.owner].append(op)
    for tid, tops in groups.items():
        if all(o.action == "ok" for o in tops):
            continue
        t = index.torrents[tid]
        problem = None
        if len({o.root for o in tops}) > 1:
            problem = "torrent spans libraries"
        for _, rel in t.files:
            if problem:
                break
            peer = by_src.get(mapper.deluge_to_plex(t.abs_path(rel)))
            if peer is None:
                base = posixpath.basename(rel).lower()
                if posixpath.splitext(rel)[1].lower() in cfg.naming.video_exts and not any(
                    fnmatch.fnmatch(base, g) for g in cfg.naming.leftover_globs
                ):
                    problem = "torrent has unmatched video"
            elif peer.action == "skip":
                problem = f"torrent blocked ({peer.reason})"
        if problem:
            for o in tops:
                if o.action == "move":
                    o.action, o.reason = "skip", problem


def write_csv(ops: list[Op], path: str) -> None:
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["library", "action", "reason", "owner", "src", "dst"])
        for o in ops:
            w.writerow([o.library, o.action, o.reason, o.owner, o.src, o.dst])
