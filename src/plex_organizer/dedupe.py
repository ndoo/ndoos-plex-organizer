from __future__ import annotations

import hashlib
import logging
import os
import posixpath
import re
from collections import defaultdict
from dataclasses import dataclass

from .config import DISC_DIRS
from .delugeidx import DelugeIndex
from .model import PlexItem
from .pathmap import PathMapper

log = logging.getLogger(__name__)

_COUNTER = re.compile(r" #\d+$")


@dataclass
class Dupe:
    path: str  # Plex path of the copy to delete
    keep: str  # Plex path of the copy that stays
    size: int
    keep_owner: str = "free"


def _digest(local: str) -> str:
    h = hashlib.sha256()
    with open(local, "rb") as fh:
        while chunk := fh.read(1 << 22):
            h.update(chunk)
    return h.hexdigest()


def find(items: list[PlexItem], mapper: PathMapper, index: DelugeIndex | None) -> list[Dupe]:
    by_size: dict[int, list[tuple[str, os.stat_result]]] = defaultdict(list)
    for path in sorted({f.path for it in items for f in it.files}):
        if DISC_DIRS & set(path.split("/")):
            continue
        try:
            st = os.stat(mapper.to_local(path))
        except FileNotFoundError:
            continue
        if st.st_size:
            by_size[st.st_size].append((path, st))
    out: list[Dupe] = []
    for size, group in sorted(by_size.items()):
        if len(group) < 2:
            continue
        inode_digest: dict[tuple[int, int], str] = {}
        by_digest: dict[str, list[str]] = defaultdict(list)
        for path, st in group:
            key = (st.st_dev, st.st_ino)
            if key not in inode_digest:
                log.info("hashing %s", path)
                inode_digest[key] = _digest(mapper.to_local(path))
            by_digest[inode_digest[key]].append(path)
        for same in by_digest.values():
            if len(same) < 2:
                continue
            owned = [p for p in same if index is not None and index.lookup(mapper.to_deluge(p))]
            free = [p for p in same if p not in owned]
            if owned:
                keep = owned[0]
            else:
                keep = min(free, key=lambda p: (bool(_COUNTER.search(posixpath.splitext(p)[0])), p))
                free.remove(keep)
            hit = index.lookup(mapper.to_deluge(keep)) if index is not None else None
            out += [Dupe(p, keep, size, hit[0] if hit else "free") for p in free]
    return out


def apply(dupes: list[Dupe], mapper: PathMapper, log_path: str) -> int:
    removed = 0
    with open(log_path, "a") as fh:
        for d in dupes:
            try:
                os.remove(mapper.to_local(d.path))
            except FileNotFoundError:
                continue
            fh.write(d.path + "\n")
            removed += 1
    return removed
