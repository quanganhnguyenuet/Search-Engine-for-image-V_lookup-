"""One run of a CSV import as a pipeline (the steps themselves are in imports.py).

An image moves on as soon as it is ready instead of waiting for the whole file: names are matched
first (they need no image), downloads and OCR run side by side, a product goes to near-duplicate
removal and then to publishing or labelling as soon as its own images are read, and several
labelling batches run at once, each enriched by one model and then reviewed by the other.

Worker threads only compute: downloads (network), OCR (CPU) and the two models. They never touch
the import state. The job's thread, running ``ImportRun``, applies their results, removes near
duplicates, publishes (the search service runs the GPU work on its own thread) and decides what
starts next, so besides the admin's requests the state has a single writer. A decision the admin
makes while the run goes is picked up by it.
"""

from __future__ import annotations

import itertools
import threading
import time
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

LABEL_BATCH = 5
# A product that is ready waits this long at most for others to fill its batch.
LABEL_MAX_WAIT = 20.0
TICK = 0.5
SAVE_EVERY = 1.0


@dataclass(eq=False)
class Claim:
    """A new product on its way to the registry, under the decision that sent it there."""

    group: dict
    decision: dict
    entity_id: str
    ready_at: float

    @property
    def current(self) -> bool:
        """False once the admin decided again: whatever a model answers is then dropped."""
        return self.group.get("decision") is self.decision and not self.group.get("registered")

    @property
    def row(self) -> tuple[dict, dict, str]:
        return self.group, self.decision, self.entity_id


@dataclass
class Batch:
    number: int
    step: str
    claims: list[Claim]
    model: str | None
    since: str

    def view(self) -> dict:
        return {
            "id": self.number,
            "step": self.step,
            "names": [claim.group["name"] for claim in self.claims],
            "model": self.model,
            "since": self.since,
        }


class ImportRun:
    def __init__(self, imports, state: dict, service) -> None:
        settings = imports.settings
        self.imports = imports
        self.state = state
        self.service = service
        labeller = imports.labeller
        self.models = labeller.models()
        self.unavailable = labeller.available()
        self.verifies = labeller.verifies
        # The free Gemini API allows a few requests a minute; the other engines take several.
        self.parallel = 1 if self.models["engine"] == "api" else settings.admin_label_parallel
        self.fetch_workers = settings.admin_fetch_workers
        self.wake = threading.Event()
        self.failed_stage: str | None = None
        self.operation: str | None = None  # the stage this thread is working on itself
        # images
        self.downloads: list[tuple[dict, Future]] = []  # in file order, the order applied
        self.applied = 0
        self.texts: dict[str, Future] = {}  # asset id -> its OCR
        self.texts_lock = threading.Lock()
        self.unread: dict[str, dict] = {}  # asset id -> kept row whose OCR is not stored yet
        self.known: set[str] = set()
        self.seen: dict[str, int] = {}
        self.tally: Counter = Counter()  # what the log lines of the image stages report
        # new products
        self.waiting: dict[str, dict] = {}  # registered before this run, not released yet
        self.assigned: dict[str, str] = {}  # group key -> entity id given in this run
        self.claimed: dict[str, dict] = {}  # group key -> decision it was claimed under
        self.packs: dict[str, dict] = {}
        self.to_enrich: list[Claim] = []
        self.to_verify: list[list[Claim]] = []
        self.batches: dict[Future, Batch] = {}
        self.numbers = itertools.count(1)
        self._saved_at = 0.0
        self._dirty = False

    # ---------------------------------------------------------------- the loop

    def run(self) -> None:
        self.fetchers = ThreadPoolExecutor(self.fetch_workers, thread_name_prefix="import-fetch")
        self.askers = ThreadPoolExecutor(2 * self.parallel, thread_name_prefix="import-llm")
        try:
            self.imports._match(self.state, self.service)
            self.waiting = self.imports._waiting_entities(self.service)
            self._start_images()
            while True:
                self._apply_downloads()
                self._apply_texts()
                moved = self._move_products()
                if self._images_read():
                    self._report_images()
                self._start_batches()
                moved = self._apply_batches() or moved
                self._sync()
                if moved:
                    continue  # what moved may let something else start
                if not self._busy():
                    break
                self.wake.wait(TICK)
                self.wake.clear()
            self._report_images()
        except BaseException:
            running = self._running()
            self.failed_stage = self.failed_stage or next(iter(sorted(running)), None)
            raise
        finally:
            self._close()

    def _close(self) -> None:
        # Threads still asking a model or a server finish on their own; their answers are unused.
        self.fetchers.shutdown(wait=False, cancel_futures=True)
        self.askers.shutdown(wait=False, cancel_futures=True)
        with self.texts_lock:
            for future in self.texts.values():
                future.cancel()

    def _woken(self, _future: Future) -> None:
        self.wake.set()

    def _images_read(self) -> bool:
        return self.applied == len(self.downloads) and not self.unread

    def _busy(self) -> bool:
        return bool(not self._images_read() or self.to_enrich or self.to_verify or self.batches)

    def _running(self) -> set[str]:
        running = set()
        if self.applied < len(self.downloads):
            running.add("fetch")
        with self.texts_lock:
            reading = any(not future.done() for future in self.texts.values())
        if self.unread or reading:
            running.add("ocr")
        if self.operation:
            running.add(self.operation)
        running.update(batch.step for batch in self.batches.values())
        return running

    def _sync(self, force: bool = False) -> None:
        """Show what runs now: the running stages and their clocks, the batches, the progress."""
        rows = self.state["rows"]
        finished = sum(
            r.get("status") is not None and (r["status"] != "ok" or bool(r.get("ocr")))
            for r in rows
        )
        batches = sorted(self.batches.values(), key=lambda batch: batch.number)
        changed = self.imports._set_running(
            self.state,
            self._running(),
            [batch.view() for batch in batches],
            {"done": finished, "total": len(rows)},
        )
        now = time.monotonic()
        if force or changed or (self._dirty and now - self._saved_at >= SAVE_EVERY):
            self.imports._save(self.state)
            self._saved_at, self._dirty = now, False

    @contextmanager
    def _doing(self, stage: str):
        self.operation = stage
        self._sync()
        try:
            yield
        except BaseException:
            self.failed_stage = stage
            raise
        finally:
            self.operation = None

    # ---------------------------------------------------------------- images

    def _start_images(self) -> None:
        state, imports = self.state, self.imports
        folder = imports.root / state["id"] / "images"
        folder.mkdir(parents=True, exist_ok=True)
        self.known = set(self.service.image_paths) | set(imports.admin.store.uploads())
        self.seen = {r["asset_id"]: r["line"] for r in state["rows"] if r.get("status") == "ok"}
        for row in state["rows"]:  # kept by an earlier run that did not get to their OCR
            if row.get("status") == "ok" and not row.get("ocr"):
                if imports._item(state, row["asset_id"]).get("ocr") is None:
                    self.unread[row["asset_id"]] = row
                    self._read_soon(row["asset_id"], folder / row["file"])
                else:
                    with imports.lock:
                        row["ocr"] = True
        todo = [r for r in state["rows"] if r.get("status") is None]
        download = imports._downloader(self.known, folder, self._keep)
        for row in todo:
            future = self.fetchers.submit(download, row)
            future.add_done_callback(self._woken)
            self.downloads.append((row, future))
        self._sync()

    def _keep(self, asset_id: str, path: Path, data: bytes) -> None:
        """From a download thread: store a new image and read it without waiting for the rows
        before it. The file is named by its content, so writing it twice cannot differ."""
        with self.texts_lock:
            if asset_id in self.texts:
                return
            path.write_bytes(data)
            self._submit_text(asset_id, path)

    def _read_soon(self, asset_id: str, path: Path) -> None:
        with self.texts_lock:
            if asset_id not in self.texts:
                self._submit_text(asset_id, path)

    def _submit_text(self, asset_id: str, path: Path) -> None:
        future = self.imports.ocr_pool.submit(self.imports._read_text, path)
        future.add_done_callback(self._woken)
        self.texts[asset_id] = future

    def _apply_downloads(self) -> None:
        """In file order, so which of two equal rows is "the duplicate" does not depend on which
        server answered first."""
        before = self.applied
        while self.applied < len(self.downloads) and self.downloads[self.applied][1].done():
            row, future = self.downloads[self.applied]
            result = future.result()  # download errors are results; a bug raises and fails the run
            if self.imports._apply_download(self.state, row, result, self.known, self.seen):
                self.unread[row["asset_id"]] = row
            self.applied += 1
            self._dirty = True
        if before < self.applied == len(self.downloads):
            outcome = Counter(row["status"] for row, _ in self.downloads)
            self.imports._event(
                self.state,
                "fetch",
                f"Tải {len(self.downloads)} ảnh: {outcome['ok']} ảnh mới, "
                f"{outcome['duplicate']} trùng, {outcome['failed']} lỗi",
                "warn" if outcome["failed"] else "info",
            )

    def _apply_texts(self) -> None:
        for asset_id, row in list(self.unread.items()):
            future = self.texts.get(asset_id)
            if future is None or not future.done():
                continue
            boxes, failed = future.result()
            self.imports._store_text(self.state, row, boxes)
            self.tally.update(read=1, with_text=bool(boxes), unreadable=failed)
            del self.unread[asset_id]
            self._dirty = True

    def _report_images(self) -> None:
        """Log lines of the image stages, once all images are in (and again for any that an
        admin's decision sends on later)."""
        tally, say = self.tally, self.imports._event
        if tally["read"]:
            unreadable = tally["unreadable"]
            say(
                self.state,
                "ocr",
                f"Đọc chữ trên {tally['read']} ảnh: {tally['with_text']} ảnh có chữ"
                + (f", {unreadable} ảnh không đọc được" if unreadable else ""),
                "warn" if unreadable else "info",
            )
        if tally["checked"]:
            say(
                self.state,
                "dedupe",
                f"So ảnh gần trùng: kiểm {tally['checked']} ảnh, bỏ {tally['removed']} ảnh",
            )
        for step, kind in (("publish", "sản phẩm có sẵn"), ("publish_new", "sản phẩm mới")):
            if tally[step]:
                say(
                    self.state,
                    step,
                    f"Nạp {tally[step]} ảnh của {tally[step + ':products']} {kind} vào tìm kiếm",
                )
        if +tally:
            tally.clear()
            self._dirty = True

    # ---------------------------------------------------------------- products

    def _move_products(self) -> bool:
        """Send every product whose images are all read on to its next step."""
        state, imports = self.state, self.imports
        arriving = {
            r["group"]
            for r in state["rows"]
            if r.get("status") is None or (r.get("status") == "ok" and not r.get("ocr"))
        }
        moved = False
        for group in state["groups"]:
            decision = group.get("decision")
            if decision is None or group["key"] in arriving:
                continue
            kept = imports._kept(state, group)
            if set(kept) - set(group.get("near_checked") or ()):
                with self._doing("dedupe"):
                    checked, removed = imports._dedupe_group(state, self.service, group)
                self.tally.update(checked=checked, removed=removed)
                moved = True
                if group.get("decision") is not decision:
                    continue  # decided again meanwhile: the next pass takes the new decision
                kept = imports._kept(state, group)
            if not kept:
                continue
            if decision["type"] == "existing":
                if group.get("target"):
                    moved = self._publish(group, "publish", kept) or moved
            elif group.get("registered"):
                service = imports.get_service()  # a release swaps in a new one
                if group["target"] in service.admin_index.graph_entities:
                    moved = self._publish(group, "publish_new", kept) or moved
            elif self.claimed.get(group["key"]) is not decision:
                self.claimed[group["key"]] = decision
                self._claim(group, decision, kept)
                moved = True
        return moved

    def _publish(self, group: dict, step: str, kept: list[str]) -> bool:
        if not set(kept) - set(group.get("published") or ()):
            return False
        with self._doing(step):
            count = self.imports._publish_group(
                self.state, group, self.imports.get_service(), self._sync
            )
        if count:
            self.tally.update({step: count, f"{step}:products": 1})
        return True

    def _claim(self, group: dict, decision: dict, kept: list[str]) -> None:
        from visualseek_retrieval.csv_import import evidence_pack

        others = {eid for key, eid in self.assigned.items() if key != group["key"]}
        entity_id = self.imports._claim(self.state, self.service, group, self.waiting, others)
        self.assigned[group["key"]] = group["target"]
        self._dirty = True
        if entity_id is None:
            return  # it already waits for a release with its labels
        items = [self.imports._item(self.state, asset_id) for asset_id in kept]
        self.packs[entity_id] = evidence_pack(entity_id, group["name"], items)
        claim = Claim(group, decision, entity_id, time.monotonic())
        draft = group.get("draft")
        if draft is None:
            self.to_enrich.append(claim)
        elif self.verifies and draft.get("label") and not self.unavailable:
            self.to_verify.append([claim])  # labelled by an earlier run, not reviewed yet
        else:
            self._register([claim], {})

    def _start_batches(self) -> None:
        self.to_enrich = [claim for claim in self.to_enrich if claim.current]
        no_more = self._images_read()
        names = self.service.admin_index.category_names
        while self.to_enrich and self._asking("enrich") < self.parallel:
            waited = time.monotonic() - self.to_enrich[0].ready_at
            if len(self.to_enrich) < LABEL_BATCH and not no_more and waited < LABEL_MAX_WAIT:
                break
            claims, self.to_enrich = self.to_enrich[:LABEL_BATCH], self.to_enrich[LABEL_BATCH:]
            packs = [self.packs[claim.entity_id] for claim in claims]
            self._ask("enrich", claims, self.imports._ask_labels, packs, names, self.unavailable)
        while self.to_verify and self._asking("verify") < self.parallel:
            claims = [claim for claim in self.to_verify.pop(0) if claim.current]
            if not claims:
                continue
            items = [
                {
                    "pack": self.packs[claim.entity_id],
                    "label": claim.group["draft"]["label"],
                    "enrich": claim.group["draft"]["enrich"],
                }
                for claim in claims
            ]
            self._ask("verify", claims, self.imports._ask_review, items, names)

    def _asking(self, step: str) -> int:
        return sum(batch.step == step for batch in self.batches.values())

    def _ask(self, step: str, claims: list[Claim], question, *arguments) -> None:
        phase = "enriching" if step == "enrich" else "verifying"
        self.imports._set_phase([claim.row for claim in claims], phase)
        model = self.models["enrich" if step == "enrich" else "verify"]
        since = datetime.now(UTC).isoformat(timespec="seconds")
        batch = Batch(next(self.numbers), step, claims, model, since)
        future = self.askers.submit(question, *arguments)
        future.add_done_callback(self._woken)
        self.batches[future] = batch
        self._dirty = True

    def _apply_batches(self) -> bool:
        done = sorted((f for f in self.batches if f.done()), key=lambda f: self.batches[f].number)
        for future in done:
            batch = self.batches.pop(future)
            rows = [claim.row for claim in batch.claims]
            self.imports._set_phase(rows, None)
            if batch.step == "enrich":
                self.imports._apply_labels(self.state, rows, future.result(), batch.model)
                checkable = [
                    claim
                    for claim in batch.claims
                    if self.verifies
                    and not self.unavailable
                    and claim.current
                    and (claim.group.get("draft") or {}).get("label")
                ]
                if checkable:
                    self.to_verify.append(checkable)
                self._register([c for c in batch.claims if c not in checkable], {})
            else:
                reviews = self.imports._reviews(self.state, rows, future.result(), batch.model)
                self._register(batch.claims, reviews)
        if done:
            self._sync(force=True)  # labels and reviews cost model quota: keep them at once
        return bool(done)

    def _register(self, claims: list[Claim], reviews: dict) -> None:
        if claims:
            rows = [claim.row for claim in claims]
            self.imports._register_batch(self.state, self.service, rows, self.packs, reviews)
