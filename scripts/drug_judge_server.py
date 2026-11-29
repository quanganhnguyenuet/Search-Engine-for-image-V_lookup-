"""Local page to grade the eval/drug-v2 pool (scripts/build_eval_drug.py), one card per product.

Grades: right, partial, irrelevant, wrong_use ("sai công dụng": irrelevant and likely to be
taken as usable). The page does not say which configuration found a product, shows no purpose or
ingredient the system labelled, and lists the products in a shuffled order. Only queries that
need grading are shown (scripts/evaluate_drug.py scores the others by itself).
Every save appends to eval/drug-v2/judgments.jsonl; the last line per query wins.

    python scripts/drug_judge_server.py --judge <name>      # http://127.0.0.1:8015
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
SET = "drug-v2"
CORPUS = ROOT / "data/processed/products-v1"
POOL = CORPUS / "eval" / SET / "pool.jsonl"
UPLOAD_DIR = ROOT / "data/admin/uploads"
PAGE = Path(__file__).resolve().parent / "drug_judge" / "index.html"
ASSET_ID = re.compile(r"^[0-9a-f]{64}$")
AUTOMATIC = ("name", "box_text", "no_answer")


class Judgment(BaseModel):
    qid: str = Field(max_length=8)
    grades: dict[str, Literal["right", "partial", "irrelevant", "wrong_use"]]
    flag: Literal["bad_query"] | None = None
    note: str = Field(default="", max_length=500)


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def validate(judgment: Judgment, pool: dict | None) -> str | None:
    """Every product of the query needs a grade, unless the query itself is marked bad. Grades
    of products an earlier pool showed are kept, so a rebuilt pool loses nothing."""
    if pool is None:
        return f"unknown query {judgment.qid}"
    missing = {e["entity_id"] for e in pool["entities"]} - set(judgment.grades)
    if missing and judgment.flag != "bad_query":
        return f"{len(missing)} product(s) of the query are not graded"
    return None


def shuffled(qid: str, entities: list[dict]) -> list[dict]:
    """A fixed order that says nothing about the rank any configuration gave."""
    return sorted(
        entities, key=lambda e: hashlib.sha256(f"{qid}:{e['entity_id']}".encode()).hexdigest()
    )


def blind(query: dict, row: dict, judgment: dict | None) -> dict:
    """What the page gets about one query: no runs, no outcomes."""
    return {
        **{k: query[k] for k in ("qid", "kind", "query", "expect")},
        "entities": shuffled(query["qid"], row["entities"]),
        "judgment": judgment,
    }


def create_app(judge: str, pool_path: Path = POOL, judgments: Path | None = None):
    from fastapi import FastAPI, HTTPException
    from fastapi.responses import FileResponse, HTMLResponse

    judgments = judgments or ROOT / "eval" / SET / "judgments.jsonl"
    queries = [
        q for q in read_jsonl(ROOT / "eval" / SET / "queries.jsonl") if q["kind"] not in AUTOMATIC
    ]
    pool = {row["qid"]: row for row in read_jsonl(pool_path)}
    if not pool:
        raise SystemExit("pool is missing: run scripts/build_eval_drug.py")
    assets = {
        a["asset_id"]: a for row in pool.values() for e in row["entities"] for a in e["assets"]
    }
    image_root = Path(json.loads((CORPUS / "manifest.json").read_text("utf-8"))["image_root"])
    lock = threading.Lock()
    app = FastAPI(title=f"{SET} judging")

    @app.get("/", response_class=HTMLResponse)
    def page() -> str:
        return PAGE.read_text(encoding="utf-8")

    @app.get("/api/state")
    def state() -> dict:
        decided = {row["qid"]: row for row in read_jsonl(judgments)}
        return {
            "judge": judge,
            "set": SET,
            "queries": [
                blind(q, pool[q["qid"]], decided.get(q["qid"])) for q in queries if q["qid"] in pool
            ],
        }

    @app.get("/img/{asset_id}")
    def image(asset_id: str):
        asset = assets.get(asset_id) if ASSET_ID.match(asset_id) else None
        if asset is None:
            raise HTTPException(404)
        path = (UPLOAD_DIR if asset["upload"] else image_root) / asset["image_path"]
        if not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, headers={"Cache-Control": "max-age=86400"})

    @app.post("/api/judgments")
    def save(judgment: Judgment) -> dict:
        error = validate(judgment, pool.get(judgment.qid))
        if error:
            raise HTTPException(422, error)
        at = datetime.now(UTC).isoformat(timespec="seconds")
        row = {**judgment.model_dump(), "judge": judge, "at": at}
        with lock:
            judgments.parent.mkdir(parents=True, exist_ok=True)
            with judgments.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        return {"ok": True, "at": at}

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8015)
    parser.add_argument("--judge", default="human-1")
    parser.add_argument("--pool", type=Path, default=POOL, help="pool of a later run to grade")
    args = parser.parse_args()
    import uvicorn

    app = create_app(args.judge, args.pool)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
