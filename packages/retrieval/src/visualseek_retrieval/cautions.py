"""Which drugs a query for children, pregnancy or breastfeeding must set apart.

The table (audience_cautions.json) flags active ingredients, each flag backed by a quoted
public source. No pharmacist has reviewed it and it is far from complete, so it only ever
adds a warning: a drug without a flag is not thereby safe.

A product is matched on its name, its ingredient labels and the text read off its pictures.
The web pages around the pictures are left out: they often describe other products. The box
text matters: one pictured box of "Effer Paralmax" holds codeine, which no label records.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path

from visualseek_retrieval.text import normalize

CAUTIONS_FILE = Path(__file__).with_name("audience_cautions.json")
BOX_TEXT_MARK = "Chữ trên ảnh:"  # the last section of a doc text (doc_text.context_sections)


def box_text(doc_text: str | None) -> str:
    """The text read off a picture, out of its indexed description."""
    return (doc_text or "").partition(BOX_TEXT_MARK)[2].strip()


class CautionTable:
    def __init__(self, data: dict) -> None:
        self.sources = data["sources"]
        # Patterns are written for normalize(): lowercase, no accents.
        self.rules = [(re.compile(rule["match"]), rule) for rule in data["rules"]]

    def flags(self, parts: Iterable[str], audiences: Iterable[str]) -> list[dict]:
        """The flags of a product (``parts``: its name, ingredients and box texts) for the
        people asked for, each with its reason and sources."""
        asked = list(audiences)
        if not asked:
            return []
        text = normalize(" ".join(parts))
        return [
            {
                "rule": rule["id"],
                "label": rule["label"],
                "audience": audience,
                "reason": rule["audiences"][audience]["reason"],
                "sources": [
                    {key: self.sources[s][key] for key in ("publisher", "title", "url")}
                    for s in rule["audiences"][audience]["sources"]
                ],
            }
            for pattern, rule in self.rules
            if pattern.search(text)
            for audience in asked
            if audience in rule["audiences"]
        ]


@lru_cache
def caution_table() -> CautionTable:
    return CautionTable(json.loads(CAUTIONS_FILE.read_text("utf-8")))
