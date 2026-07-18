"""Shared repertoire of analyzed board states across puzzle runs."""

from __future__ import annotations

import csv
import os
from dataclasses import asdict, dataclass
from pathlib import Path

_DEFAULT = Path(__file__).resolve().parent / "puzzle.state.catalog.csv"

_FIELDS = (
    "role_p1",
    "role_p2",
    "draw_mode",
    "board",
    "length",
    "turn",
    "kind",
    "winner",
    "seal",
    "analyzer_depth",
    "best_choice",
    "score",
)


@dataclass(frozen=True)
class CatalogEntry:
    role_p1: str
    role_p2: str
    draw_mode: str
    board: str
    length: int
    turn: int
    kind: str  # win | lose | draw | extend
    winner: str  # "", "0", "1", "-1"
    seal: str  # pipe-joined patterns
    analyzer_depth: int
    best_choice: int
    score: int

    @property
    def key(self) -> tuple:
        return (self.role_p1, self.role_p2, self.draw_mode, self.board)


def _ensure(path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.stat().st_size > 0:
        return
    with open(path, "w", encoding="utf-8", newline="") as f:
        csv.DictWriter(f, fieldnames=_FIELDS).writeheader()
        f.flush()
        os.fsync(f.fileno())


def load_index(path: Path | None = None) -> dict[tuple, CatalogEntry]:
    """board-key → entry (last write wins)."""
    dest = Path(path) if path is not None else _DEFAULT
    _ensure(dest)
    out: dict[tuple, CatalogEntry] = {}
    with open(dest, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            e = CatalogEntry(
                role_p1=row["role_p1"],
                role_p2=row["role_p2"],
                draw_mode=row["draw_mode"],
                board=row["board"],
                length=int(row["length"]),
                turn=int(row["turn"]),
                kind=row["kind"],
                winner=row["winner"],
                seal=row["seal"],
                analyzer_depth=int(row["analyzer_depth"]),
                best_choice=int(row["best_choice"]),
                score=int(row["score"]),
            )
            out[e.key] = e
    return out


def append_entries(
    entries: list[CatalogEntry], *, path: Path | None = None
) -> None:
    if not entries:
        return
    dest = Path(path) if path is not None else _DEFAULT
    _ensure(dest)
    with open(dest, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=_FIELDS)
        for e in entries:
            w.writerow(asdict(e))
        f.flush()
        os.fsync(f.fileno())


def lookup(
    index: dict[tuple, CatalogEntry],
    *,
    role_p1: str,
    role_p2: str,
    draw_mode: str,
    board: str,
) -> CatalogEntry | None:
    return index.get((role_p1, role_p2, draw_mode, board))
