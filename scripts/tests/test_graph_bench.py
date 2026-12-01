"""graph-v1 benchmark: scoring, phrasing and the frozen query file."""

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bench_graph  # noqa: E402


def test_score_counts_products_against_the_key() -> None:
    row = {"key": ["a", "b", "c"], "leak": "x", "key_same_l1": ["a", "b"]}
    got = bench_graph.score(row, ["x", "a", "z", "b"])
    assert got["p"] == 0.5
    assert got["r10"] == 2 / 3
    assert got["r10_same_category"] == 1.0
    assert got["hit1"] == 0.0
    assert got["leak"] == 1.0


def test_score_of_an_empty_answer_is_zero() -> None:
    got = bench_graph.score({"key": ["a"]}, [])
    assert (got["answered"], got["p"], got["r10"], got["hit1"]) == (0.0, 0.0, 0.0, 0.0)


def test_recall_is_capped_at_ten_products() -> None:
    key = [str(i) for i in range(40)]
    assert bench_graph.score({"key": key}, key)["r10"] == 1.0


def test_only_the_first_ten_images_count() -> None:
    hits = [(str(i), [f"p{i // 3}"]) for i in range(30)]
    assert bench_graph.shown_products(hits) == ["p0", "p1", "p2", "p3"]


def test_phrasing_without_accents() -> None:
    assert bench_graph.phrase("{n}đặc sản {v}", {"v": "Bến Tre"}) == "dac san ben tre"
    assert bench_graph.phrase("đặc sản {v}", {"v": "Bến Tre"}) == "đặc sản Bến Tre"


def test_frozen_queries_match_their_manifest() -> None:
    body = (bench_graph.SET / "queries.jsonl").read_text(encoding="utf-8")
    manifest = json.loads((bench_graph.SET / "manifest.json").read_text(encoding="utf-8"))
    assert hashlib.sha256(body.encode()).hexdigest() == manifest["sha256"]
    rows = [json.loads(line) for line in body.splitlines()]
    assert len(rows) == manifest["queries"]
    assert all(row["key"] and row["query"] for row in rows)
    assert all(row["leak"] not in row["key"] for row in rows if "leak" in row)
