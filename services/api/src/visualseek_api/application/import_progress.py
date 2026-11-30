"""How far a CSV import is, stage by stage, for the /admin pages.

Every number is counted from the import state (its rows and groups), so a restart or a later run
cannot leave a counter behind. The job (import_runner.py) only records what cannot be counted:
which stages run, each one's time, the batches the models are working on and the event log.
"""

from __future__ import annotations

import time
from collections import Counter

from visualseek_retrieval.verification import tally

# The order an item goes through them; the job runs several at once.
STAGES = (
    "read",
    "fetch",
    "ocr",
    "match",
    "dedupe",
    "publish",
    "enrich",
    "verify",
    "graph",
    "publish_new",
)
BUSY = ("queued", "running")
REVIEWED = ("passed", "changed")
EVENT_VIEW = 120


def pipeline(
    state: dict,
    statuses: dict[str, str],
    live: set[str],
    verifies: bool,
    now: float | None = None,
) -> dict:
    """{"stages": [...], "running": [id], "current": id | None, "active": [batch],
    "elapsed": seconds | None, "events": [...]}.

    ``statuses``: group key -> group status; ``live``: entity ids in the loaded graph;
    ``verifies``: the labelling engine has a second model that checks the labels."""
    now = time.time() if now is None else now
    rows, skipped, groups = state["rows"], state["skipped"], state["groups"]
    busy = state["status"] in BUSY
    running = set(state.get("running") or ()) if state["status"] == "running" else set()
    # Saved by the job that ran one step at a time: it has the step it stopped in.
    failed_at = state.get("failed_stage") or state.get("step")
    legacy = "timeline" not in state  # imported before the job recorded its stages

    files = [r for r in rows if r.get("file")]  # downloaded and kept at fetch time
    of_group: dict[str, list[dict]] = {g["key"]: [] for g in groups}
    for row in rows:
        of_group[row["group"]].append(row)
    kept = {key: [r for r in mine if r.get("status") == "ok"] for key, mine in of_group.items()}

    def kind(group: dict) -> str | None:
        return (group.get("decision") or {}).get("type")

    # A product counts while it has images, or while some of its rows are still downloading.
    arriving = {r["group"] for r in rows if r.get("status") is None}
    counted = {key for key, images in kept.items() if images} | arriving
    existing = [g for g in groups if kind(g) == "existing" and g["key"] in counted]
    new = [g for g in groups if kind(g) == "new" and g["key"] in counted]
    waiting_match = [g for g in groups if statuses.get(g["key"]) == "waiting_match"]
    fetched = all(r.get("status") is not None for r in rows)
    # Which products are new is known only once every name is matched and chosen.
    settled = fetched and not waiting_match and all(g.get("match") is not None for g in groups)

    def seconds(entry: dict | None) -> float | None:
        if not entry:
            return None
        going = now - entry["since"] if busy and entry.get("since") else 0.0
        return round(entry.get("seconds", 0.0) + max(0.0, going), 1)

    def stage(
        stage_id: str,
        unit: str,
        done: int,
        total: int,
        counts: dict,
        *,
        failed: int = 0,
        waiting: int = 0,
        known: bool = True,
    ) -> dict:
        if stage_id in running:
            status = "running"
        elif state["status"] == "failed" and failed_at == stage_id:
            status = "failed"
        elif failed:
            status = "failed"
        elif waiting:
            status = "waiting"
        elif total == 0:
            status = "skipped" if known else "pending"
        elif done >= total:
            status = "done"
        else:
            status = "pending"
        return {
            "id": stage_id,
            "status": status,
            "unit": unit,
            "done": done,
            "total": total,
            "counts": counts,
            "seconds": seconds((state.get("timeline") or {}).get(stage_id)),
        }

    # -- images in ---------------------------------------------------------------------------
    lines = len(rows) + len(skipped)
    out = [stage("read", "rows", lines, lines, {"valid": len(rows), "skipped": len(skipped)})]
    out.append(
        stage(
            "fetch",
            "images",
            sum(r.get("status") is not None for r in rows),
            len(rows),
            {
                "downloaded": len(files),
                "duplicate": sum(
                    r.get("status") == "duplicate" and not r.get("file") for r in rows
                ),
                "failed": sum(r.get("status") == "failed" for r in rows),
            },
        )
    )
    ocr_done = len(files) if legacy and not busy else sum(bool(r.get("ocr")) for r in files)
    out.append(stage("ocr", "images", ocr_done, len(files), {}, known=fetched))

    # -- against the graph -------------------------------------------------------------------
    matched = [g for g in groups if g.get("match") is not None]
    out.append(
        stage(
            "match",
            "products",
            len(matched),
            len(groups),
            {
                "existing": sum(kind(g) == "existing" for g in groups),
                "new": sum(kind(g) == "new" for g in groups),
                "waiting": len(waiting_match),
                "waiting_images": sum(len(kept[g["key"]]) for g in waiting_match),
            },
            waiting=len(waiting_match),
        )
    )
    checked = removed = 0
    for group in groups:
        seen = set(group.get("near_checked") or ())
        for row in of_group[group["key"]]:
            if not row.get("file"):
                continue
            near = row.get("status") == "duplicate"
            removed += near
            checked += near or row["asset_id"] in seen
    out.append(
        stage(
            "dedupe",
            "images",
            checked,
            len(files),
            {
                "removed": removed,
                "kept": len(files) - removed,
                "held": sum(len(kept[g["key"]]) for g in waiting_match),
            },
            known=fetched,
        )
    )

    def published(chosen: list[dict]) -> tuple[int, int]:
        done = sum(
            len(set(g.get("published") or ()) & {r["asset_id"] for r in kept[g["key"]]})
            for g in chosen
        )
        return done, sum(len(kept[g["key"]]) for g in chosen)

    done, total = published(existing)
    out.append(stage("publish", "images", done, total, {"products": len(existing)}, known=settled))

    # -- new products: label, review, graph --------------------------------------------------
    def new_images(chosen: list[dict]) -> int:
        return sum(len(kept[g["key"]]) for g in chosen)

    def draft_error(group: dict) -> str | None:
        return group.get("error") or (group.get("draft") or {}).get("error")

    labelled = [g for g in new if g.get("registered") or g.get("draft")]
    label_failed = [g for g in new if draft_error(g)]
    out.append(
        stage(
            "enrich",
            "products",
            len(labelled),
            len(new),
            {"images": new_images(new), "failed": len(label_failed)},
            failed=len(label_failed),
            known=settled,
        )
    )

    def verify_status(group: dict) -> str | None:
        return (group.get("verify") or {}).get("status")

    # A registered product without a review has nothing to review: no label, no second model, or
    # it was labelled before the review existed.
    reviewable = [g for g in new if verify_status(g) or (verifies and not g.get("registered"))]
    reviewed = [g for g in reviewable if verify_status(g) in REVIEWED]
    review_failed = [g for g in reviewable if verify_status(g) == "failed"]
    claims = tally([c for g in reviewed for c in g["verify"].get("checks") or ()])
    out.append(
        stage(
            "verify",
            "products",
            len(reviewed),
            len(reviewable),
            {
                **claims,
                "images": new_images(reviewable),
                "failed": len(review_failed),
                "unchecked": len(new) - len(reviewable),
            },
            failed=len(review_failed),
            known=settled,
        )
    )

    in_graph = [g for g in new if g.get("target") in live and g.get("registered")]
    drafted = [g for g in new if g.get("registered") and (g.get("label") or g in in_graph)]
    unreleased = [g for g in new if g.get("registered") and g.get("target") not in live]
    relations = Counter(
        r["rel"] for g in new for r in (g.get("graph") or {}).get("relations") or ()
    )
    out.append(
        stage(
            "graph",
            "products",
            len(drafted),
            len(new),
            {
                "relations": sum(relations.values()),
                "by_relation": dict(relations),
                "live": len(in_graph),
                "unreleased": len(unreleased),
            },
            # Applying is the admin's turn only once the job has stopped.
            waiting=0 if busy else len(unreleased),
            known=settled,
        )
    )
    done, total = published(new)
    out.append(stage("publish_new", "images", done, total, {"products": len(new)}, known=settled))

    def first(status: str) -> str | None:
        return next((s["id"] for s in out if s["status"] == status), None)

    if state["status"] == "queued":
        current = None
    else:
        current = first("running") or first("failed") or first("waiting")
    active = state.get("active")
    return {
        "stages": out,
        "running": [s["id"] for s in out if s["status"] == "running"],
        "current": current,
        "active": active if busy and isinstance(active, list) else [],
        "elapsed": seconds(state.get("clock")),
        "events": (state.get("events") or [])[-EVENT_VIEW:],
    }
