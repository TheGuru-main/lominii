"""Dense vocabulary: each seat becomes one embedding row.

Rows:
  0 .. unit_count-1          letter, digit and symbol units (the face ids, identity)
  unit_count                 overflow marker row (0010)
  unit_count + 1             shift marker row (0011, collision marker, kept)
  unit_count + 2             unk-BPE marker row (0012)
  unit_count + 3 ...         word seats, one row each, in order of first appearance

A seat seen in training gets its row. An unseen word falls back to BPE over its unit ids.
A unit that BPE cannot place falls back to the unk-BPE row. There is no seat cap.
The map is saved as tokenizer_vocab.json, and vocab_size is the number of rows.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from . import lominii_platform.tokenizer as tokenizer as tk

UNIT_COUNT = int(tk.LOMINII_FACE["next_id"])


class Vocab:
    def __init__(self, rows: dict | None = None, unit_count: int | None = None):
        self.unit_count = int(unit_count or UNIT_COUNT)
        self.overflow_row = self.unit_count
        self.shift_row = self.unit_count + 1
        self.unk_row = self.unit_count + 2
        self.rows: dict[str, int] = dict(rows or {})
        self.next_row = (max(self.rows.values()) + 1) if self.rows else self.unit_count + 3

    def add(self, seat: int) -> int:
        """Return the row for a seat, assigning the next row the first time it is seen."""
        seat = int(seat)
        if seat < self.unit_count:
            return seat
        key = str(seat)
        if key not in self.rows:
            self.rows[key] = self.next_row
            self.next_row += 1
        return self.rows[key]

    def row_for_seat(self, seat: int) -> int | None:
        seat = int(seat)
        if seat < self.unit_count:
            return seat
        return self.rows.get(str(seat))

    def rows_for_token(self, token: str, lang: str = "en") -> list[int]:
        """Rows for a token: its seat if seen, else its BPE units, else unk-BPE."""
        seat = tk.face_seat_for_token(token, lang)["seat"]
        row = self.row_for_seat(seat)
        if row is not None:
            return [row]
        units = tk.face_bpe_units(token, lang)
        rows = [self.row_for_seat(u) for u in units] if units else []
        if not rows or any(r is None for r in rows):
            return [self.unk_row]
        return rows

    @property
    def vocab_size(self) -> int:
        return self.next_row

    def save(self, path: str | Path) -> None:
        payload = {
            "unit_count": self.unit_count,
            "overflow_row": self.overflow_row,
            "shift_row": self.shift_row,
            "unk_row": self.unk_row,
            "vocab_size": self.vocab_size,
            "rows": self.rows,
        }
        Path(path).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "Vocab":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        v = cls(rows=data["rows"], unit_count=data["unit_count"])
        v.next_row = data["vocab_size"]
        return v


def build(corpus: Iterable[tuple[str, str]]) -> Vocab:
    """Build the vocabulary from (token, language) pairs seen in training."""
    v = Vocab()
    for token, lang in corpus:
        v.add(tk.face_seat_for_token(token, lang)["seat"])
    return v
