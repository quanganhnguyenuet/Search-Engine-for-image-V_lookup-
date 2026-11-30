"""/admin CSV import: approved image rows -> images of existing entities, or new entities.

An import is a CSV of approved images (entity name, image URL, optionally the dataset entity id,
the source page URL and its title). A background job reconciles each import until nothing is
left to do; every step is idempotent, so a restart, an admin decision or a release just runs the
job again. One import runs at a time, as a pipeline (import_runner.py): an image or a product
moves to its next step as soon as it is ready, so several steps run at once. The steps:

  1. fetch   download every image (public IPs only, per-host spacing) and read its source page
             like the corpus was read (visualseek_retrieval.page_context);
  2. dedupe  sha256 against the collection and the import; after matching, near duplicates
             (pHash + pixel check of scripts/find_near_duplicates.py) against the target
             entity's images;
  3. ocr     RapidOCR with the corpus settings (scripts/backfill_ocr.py);
  4. match   csv_import.EntityMatcher: existing entities get the images at once, near names
             wait for an admin to pick the entity or say "new", new names go to step 5;
  5. label   new entity: evidence pack -> classify (taxonomy) and enrich (relations) with the
             prompts of scripts/graph_classify.py and graph_enrich.py (through 9router: a Codex
             model), then verify: a second model (Antigravity) judges every value
             (visualseek_retrieval.verification) and only confirmed relations are kept. The
             result is registered in graph/admin/new_entities.jsonl with the review. The next
             release adds it to the graph; then its images are embedded and upserted like an
             upload.

import_progress.py counts how far each of these stages is for the /admin pages.

Files: <admin_data_dir>/imports/<id>/import.json (state), source.csv, images/, items/ (one JSON
per kept image: page summary, OCR) and <admin_data_dir>/pages/ (parsed page cache).
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import secrets
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import numpy as np
import structlog

from visualseek_api.application import import_progress
from visualseek_api.application.import_runner import ImportRun
from visualseek_api.application.llm_router import RouterClient, RouterError
from visualseek_api.core.config import Settings
from visualseek_api.core.errors import ApplicationError
from visualseek_retrieval import verification

logger = structlog.get_logger(__name__)
REPO_ROOT = Path(__file__).resolve().parents[5]
SCRIPTS = REPO_ROOT / "scripts"
TAXONOMY = REPO_ROOT / "graph/taxonomy-v1.json"
MAX_CSV_BYTES = 5 * 1024 * 1024
MAX_IMAGE_BYTES = 15_000_000
MIN_IMAGE_SIDE = 32
KEEP_FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
HOST_INTERVAL = 1.0
LABEL_RETRIES = 3
OCR_MAX_SIDE, OCR_MAX_TEXT = 960, 80  # scripts/backfill_ocr.py
# scripts/find_near_duplicates.py defaults
NEAR_MAX_HAMMING, NEAR_MAX_MAE, NEAR_MAX_ASPECT, NEAR_MAX_P99 = 6, 8.0, 0.03, 16.0
ISSUES_LIMIT = 500
THUMBS = 6
EVENT_LIMIT = 300
# Group statuses of a new product that the next release adds to the graph.
WAITING_RELEASE = ("ready", "ready_unlabelled", "verify_failed")
# Stages whose running time is kept ("read", "match" and "graph" are instant). Several run at once.
TIMED_STAGES = ("fetch", "ocr", "dedupe", "publish", "enrich", "verify", "publish_new")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _model_label(model: str | None) -> str:
    """A model id as the run log names it: "9router:cx/gpt-x" -> "Codex gpt-x"."""
    name = (model or "LLM").removeprefix("9router:")
    for prefix, label in (("cx/", "Codex "), ("ag/", "agy ")):
        if name.startswith(prefix):
            return label + name.removeprefix(prefix)
    return name


def _clock_off(entry: dict, now: float) -> None:
    since = entry.pop("since", None)
    if since:
        entry["seconds"] = round(entry.get("seconds", 0.0) + now - since, 1)


def _stop_clocks(state: dict, now: float) -> None:
    for entry in [*(state.get("timeline") or {}).values(), state.get("clock") or {}]:
        _clock_off(entry, now)


def _bad(message: str, code: str = "invalid_import") -> ApplicationError:
    return ApplicationError(message, code=code)


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(f"admin_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Labeller:
    """Classify + enrich new entities with the corpus prompts (scripts/graph_classify.py and
    scripts/graph_enrich.py), and check the result with a second model.

    Engine "router": through 9router, a Codex model labels and an Antigravity model verifies
    (visualseek_retrieval.verification). Engines "agy" (local CLI) and "api" (Gemini) label
    without a second check."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._modules = None
        self._engines: dict[str, object] = {}
        self._router: RouterClient | None = None
        self._loading = threading.RLock()  # several batches label at once

    def available(self) -> str | None:
        """None when labelling can run, else why not (shown to the admin)."""
        engine = self.settings.admin_llm_engine
        if engine == "off":
            return "Gán nhãn tự động đang tắt (ADMIN_LLM_ENGINE=off)."
        if engine == "agy" and not Path(self.settings.admin_agy_path).exists():
            return f"Không thấy agy tại {self.settings.admin_agy_path}."
        if engine == "router" and not self.settings.nine_router_api.get_secret_value():
            return (
                "Chưa có NINE_ROUTER_API trong .env (tạo key trong dashboard 9router rồi "
                "khởi động lại API)."
            )
        return None

    @property
    def verifies(self) -> bool:
        """A second model checks every label before its relations may enter the graph."""
        return self.settings.admin_llm_engine == "router"

    def models(self) -> dict:
        settings = self.settings
        engine = settings.admin_llm_engine
        enrich = {
            "router": settings.admin_router_enrich_model,
            "agy": f"agy:{settings.admin_agy_enrich_model}",
            "api": "Gemini API",
            "off": None,
        }[engine]
        verify = settings.admin_router_verify_model if engine == "router" else None
        return {"engine": engine, "enrich": enrich, "verify": verify}

    def _client(self) -> RouterClient:
        with self._loading:
            if self._router is None:
                self._router = RouterClient(
                    self.settings.nine_router_url,
                    self.settings.nine_router_api.get_secret_value(),
                    self.settings.admin_router_timeout,
                )
            return self._router

    def _router_call(self, module, system: str, schema: dict):
        """A call(user) -> (text, usage) like the engines of the labelling scripts."""
        model = self.settings.admin_router_enrich_model
        effort = self.settings.admin_router_enrich_effort

        def call(user: str) -> tuple[str, dict]:
            try:
                return self._client().chat(model, system, user, schema, effort)
            except RouterError as error:
                raise module.EngineError(str(error), error.retry) from error

        return call, f"9router:{model}"

    def _mods(self):
        with self._loading:
            if self._modules is None:
                self._modules = (_load_script("graph_classify"), _load_script("graph_enrich"))
            return self._modules

    def _engine(self, kind: str):
        with self._loading:
            if kind not in self._engines:
                self._engines[kind] = self._build_engine(kind)
            return self._engines[kind]

    def _build_engine(self, kind: str):
        classify, enrich = self._mods()
        settings = self.settings
        router = settings.admin_llm_engine == "router"
        agy = settings.admin_llm_engine == "agy"
        model = (
            settings.admin_agy_classify_model
            if kind == "classify"
            else settings.admin_agy_enrich_model
        )
        args = SimpleNamespace(
            agy=settings.admin_agy_path,
            agy_model=model,
            timeout=settings.admin_agy_timeout,
            thinking_budget=0,
        )
        if kind == "classify":
            ids, text = self._taxonomy()
            system = classify.SYSTEM + classify.BATCH_NOTE + text
            if router:
                call, name = self._router_call(classify, system, classify.agy_schema(ids))
            elif agy:
                call, name = classify.agy_engine(args, system, ids), f"agy:{model}"
            else:
                classify.load_env()
                call, name = classify.api_engine(args, system, ids), classify.MODEL
            engine = (call, name, ids, classify)
        else:
            if router:
                call, name = self._router_call(enrich, enrich.SYSTEM, enrich.agy_schema())
            elif agy:
                call, name = enrich.agy_engine(args, enrich.SYSTEM), f"agy:{model}"
            else:
                enrich.load_env()
                call, name = enrich.api_engine(args, enrich.SYSTEM), enrich.MODEL
            engine = (call, name, None, enrich)
        return engine

    def _taxonomy(self) -> tuple[list[str], str]:
        classify, _ = self._mods()
        return classify.taxonomy_prompt(json.loads(TAXONOMY.read_text(encoding="utf-8")))

    def _ask_verifier(self, system: str, user: str) -> str:
        for attempt in range(LABEL_RETRIES):
            try:
                text, _ = self._client().chat(
                    self.settings.admin_router_verify_model,
                    system,
                    user,
                    verification.reply_schema(),
                )
                return text
            except RouterError as error:
                if not error.retry or attempt == LABEL_RETRIES - 1:
                    raise
                time.sleep(20 * (attempt + 1))
        raise AssertionError("unreachable")

    def verify(self, items: list[dict], names: dict) -> tuple[dict[str, dict], str, str | None]:
        """``items``: {"pack", "label", "enrich"} per entity. Returns (entity id -> {"label",
        "enrich", "checks"} after the review, verifier model, error). Entities the verifier did
        not answer properly are asked once more, then left out and explained by the error."""
        classify, _ = self._mods()
        ids, taxonomy = self._taxonomy()
        model = f"9router:{self.settings.admin_router_verify_model}"
        system = verification.SYSTEM + taxonomy
        waiting = {item["pack"]["entity_id"]: item for item in items}
        results: dict[str, dict] = {}
        error = None
        for _ in range(2):
            if not waiting:
                break
            keys = {f"e{i}": item for i, item in enumerate(waiting.values(), 1)}
            claims = {
                k: verification.claims_of(item["label"], item["enrich"]) for k, item in keys.items()
            }
            user = "\n\n".join(
                f"### {k}\nEntity: {item['pack']['name']}\n"
                f"Evidence:\n{classify.render_pack(item['pack'])}\n"
                f"Claims:\n{verification.render_claims(claims[k], names)}"
                for k, item in keys.items()
            )
            try:
                text = self._ask_verifier(system, user)
                rows = verification.match_rows(
                    verification.parse_reply(text),
                    {k: item["pack"]["name"] for k, item in keys.items()},
                )
            except RouterError as exc:  # already retried
                error = str(exc)[:300]
                break
            except ValueError as exc:
                error = str(exc)[:300]
                continue
            for k, row in rows.items():
                verdicts = verification.verdicts_of(row, claims[k])
                if verdicts is None:
                    continue
                item = keys[k]
                label, enrich, checks = verification.apply_verdicts(
                    item["label"], item["enrich"], claims[k], verdicts, ids
                )
                entity_id = item["pack"]["entity_id"]
                results[entity_id] = {"label": label, "enrich": enrich, "checks": checks}
                waiting.pop(entity_id)
        if not waiting:
            return results, model, None
        return results, model, error or "Bên kiểm chứng không trả kết quả hợp lệ"

    def _ask(self, kind: str, user: str) -> tuple[str, str]:
        call, name, _, module = self._engine(kind)
        last = None
        for attempt in range(LABEL_RETRIES):
            try:
                text, _ = call(user)
                return text, name
            except module.EngineError as error:
                last = error
                if not error.retry:
                    break
                time.sleep(20 * (attempt + 1))
        raise RuntimeError(f"{kind}: {str(last)[:200]}")

    def classify(self, packs: list[dict]) -> dict[str, dict]:
        """entity id -> label (category, product_type, market_tier, evidence, basis,
        confidence, model, prompt_version). Entities missing from the answer are left out."""
        _, _, ids, module = self._engine("classify")
        keys = {f"e{i}": p for i, p in enumerate(packs, 1)}
        user = "\n\n".join(
            f"### {k}\nEntity: {p['name']}\nEvidence:\n{module.render_pack(p)}"
            for k, p in keys.items()
        )
        text, name = self._ask("classify", user)
        out = {}
        for label in module.parse_labels(text):
            pack = keys.get(label.get("key")) if isinstance(label, dict) else None
            if pack and pack["entity_id"] not in out and module.valid_label(label, ids):
                out[pack["entity_id"]] = {
                    **{f: label[f] for f in module.LABEL_FIELDS},
                    "model": name,
                    "prompt_version": module.PROMPT_VERSION,
                }
        return out

    def enrich(self, packs: list[dict], labels: dict[str, dict], names: dict) -> dict[str, dict]:
        _, _, _, module = self._engine("enrich")
        keys = {f"e{i}": p for i, p in enumerate(packs, 1)}

        def cat_info(entity_id: str) -> dict | None:
            label = labels.get(entity_id)
            if not label:
                return None
            return {
                "category": label["category"],
                "category_name": names.get(label["category"], ("", ""))[0],
                "product_type": label["product_type"],
            }

        user = "\n\n".join(
            f"### {k}\nEntity: {p['name']}\nEvidence:\n"
            f"{module.render_pack(p, cat_info(p['entity_id']))}"
            for k, p in keys.items()
        )
        text, name = self._ask("enrich", user)
        out = {}
        for label in module.parse_labels(text):
            pack = keys.get(label.get("key")) if isinstance(label, dict) else None
            if pack and pack["entity_id"] not in out and module.valid_enrich(label):
                out[pack["entity_id"]] = {
                    **{f: label[f] for f in module.ENRICH_FIELDS},
                    "model": name,
                    "prompt_version": module.PROMPT_VERSION,
                }
        return out


class ImportService:
    def __init__(self, admin, settings: Settings) -> None:
        from visualseek_retrieval import page_context

        self.admin = admin
        self.settings = settings
        self.root = Path(settings.admin_data_dir) / "imports"
        page_context.set_cache(Path(settings.admin_data_dir) / "pages")
        self.labeller = Labeller(settings)
        self.lock = threading.RLock()
        self.states: dict[str, dict] = {}
        self.staged: dict[str, Path] = {}  # asset id -> file of an import image, for thumbnails
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="admin-import")
        self.queued: set[str] = set()
        self.get_service = lambda: None  # set by the application (the current search service)
        self._ocr_engines = threading.local()  # one RapidOCR per OCR thread
        self._ocr_pool: ThreadPoolExecutor | None = None
        self._features: dict[str, tuple | None] = {}
        self._near = None
        self._graph_code = None
        self._load()

    # ---------------------------------------------------------------- persistence

    def _load(self) -> None:
        if not self.root.exists():
            return
        for path in sorted(self.root.glob("*/import.json")):
            try:
                state = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                logger.warning("import_state_unreadable", path=str(path))
                continue
            self.states[state["id"]] = state
            for row in state["rows"]:
                if row.get("file"):
                    self.staged[row["asset_id"]] = path.parent / "images" / row["file"]

    def _save(self, state: dict) -> None:
        with self.lock:
            folder = self.root / state["id"]
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / "import.json"
            temporary = target.with_suffix(".tmp")
            temporary.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            temporary.replace(target)

    def _item_path(self, state: dict, asset_id: str) -> Path:
        return self.root / state["id"] / "items" / f"{asset_id}.json"

    def _item(self, state: dict, asset_id: str) -> dict:
        return json.loads(self._item_path(state, asset_id).read_text(encoding="utf-8"))

    def _write_item(self, state: dict, item: dict) -> None:
        path = self._item_path(state, item["asset_id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(item, ensure_ascii=False), encoding="utf-8")

    def staged_file(self, asset_id: str) -> Path | None:
        path = self.staged.get(asset_id)
        return path if path is not None and path.exists() else None

    # ---------------------------------------------------------------- API

    def create(self, file_name: str, data: bytes, actor: dict) -> dict:
        from visualseek_retrieval.csv_import import CsvError, group_rows, read_rows

        if len(data) > MAX_CSV_BYTES:
            raise _bad("Tệp CSV quá lớn (tối đa 5 MB).", code="csv_too_large")
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                text = data.decode("cp1258")
            except UnicodeDecodeError as error:
                raise _bad("CSV phải là UTF-8.", code="invalid_csv") from error
        try:
            rows, skipped = read_rows(text)
        except CsvError as error:
            raise _bad(str(error), code="invalid_csv") from error
        import_id = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
        groups = group_rows(rows)
        by_line = {line: g["key"] for g in groups for line in g["lines"]}
        state = {
            "id": import_id,
            "file_name": Path(file_name or "import.csv").name[:120],
            "created_at": _now(),
            "actor": actor,
            "status": "queued",
            "step": "queued",
            "progress": {"done": 0, "total": len(rows)},
            "error": None,
            "rows": [{**row, "group": by_line[row["line"]], "status": None} for row in rows],
            "skipped": [{**row, "status": "skipped"} for row in skipped],
            "groups": [
                {
                    "key": g["key"],
                    "name": g["name"],
                    "csv_entity_id": g["csv_entity_id"],
                    "match": None,
                    "decision": None,
                    "target": None,
                    "near_checked": [],
                    "published": [],
                    "registered": False,
                    "label": None,
                    "enrich": None,
                    "error": None,
                    "draft": None,  # labels waiting for the review, or held when it failed
                    "verify": None,
                    "graph": None,
                    "phase": None,
                }
                for g in groups
            ],
            "timeline": {},
            "events": [],
            "active": [],  # the batches the models are working on
            "running": [],  # the stages running right now
            "clock": {"seconds": 0.0},  # wall time of the runs
            "failed_stage": None,
        }
        self._event(
            state,
            "read",
            f"Đọc CSV: {len(rows)} dòng ảnh hợp lệ, {len(skipped)} dòng bỏ qua, "
            f"{len(groups)} sản phẩm",
        )
        folder = self.root / import_id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "source.csv").write_bytes(data)
        with self.lock:
            self.states[import_id] = state
            self._save(state)
        logger.info("import_created", import_id=import_id, rows=len(rows), groups=len(groups))
        self.enqueue(import_id)
        return self.view(import_id)

    def list(self) -> list[dict]:
        with self.lock:
            states = sorted(self.states.values(), key=lambda s: s["created_at"], reverse=True)
            return [self._summary(s) for s in states]

    def view(self, import_id: str) -> dict:
        service = self.get_service()
        with self.lock:
            state = self._state(import_id)
            groups = [self._group_view(state, g, service) for g in state["groups"]]
            issues = [
                {
                    k: row.get(k)
                    for k in ("line", "entity_name", "image_url", "status", "reason", "dup_of")
                }
                for row in [*state["skipped"], *state["rows"]]
                if row.get("status") in ("skipped", "duplicate", "failed")
            ]
            return {
                **self._summary(state),
                "groups": groups,
                "issues": issues[:ISSUES_LIMIT],
                "issues_total": len(issues),
                "labeller": self.labeller.available(),
                "models": self.labeller.models(),
                "pipeline": self._pipeline(state, service),
            }

    def _pipeline(self, state: dict, service) -> dict:
        statuses = {g["key"]: self._group_status(state, g, service) for g in state["groups"]}
        targets = {g["target"] for g in state["groups"] if g.get("target")}
        live = targets & set(service.admin_index.graph_entities) if service is not None else set()
        return import_progress.pipeline(state, statuses, live, self.labeller.verifies)

    def decide(self, import_id: str, key: str, entity_id: str | None, new: bool, actor: dict):
        """Set a group's entity: an existing ``entity_id``, or ``new``. Allowed until its images
        are in the collection (an existing match) or the new entity is released."""
        service = self.get_service()
        with self.lock:
            state = self._state(import_id)
            group = self._group(state, key)
            status = self._group_status(state, group, service)
            if status in ("published", "released", "publishing"):
                raise _bad("Ảnh của nhóm này đã được nạp, không đổi được nữa.", "group_locked")
            if new == bool(entity_id):
                raise _bad("Chọn một entity có sẵn hoặc tạo entity mới.")
            if entity_id:
                entity_id = service.pipeline.review.canonical(entity_id)
                if entity_id not in service.admin_index.entities:
                    raise _bad("Không có entity này.", "not_found")
            previous = group.get("decision") or {}
            if (
                previous.get("type") == "new"
                and group.get("target") in self._waiting_entities(service)
                and not self._wanted_elsewhere(group)
            ):
                self._drop_new_entity(state, group, actor)
            group["decision"] = {
                "type": "new" if new else "existing",
                "entity_id": entity_id,
                "at": _now(),
                "actor": actor,
                "auto": False,
            }
            group["target"] = entity_id
            group["registered"] = False
            group["label"] = group["enrich"] = group["error"] = None
            group["draft"] = group["verify"] = group["graph"] = group["phase"] = None
            group["near_checked"] = []
            self._save(state)
        self.enqueue(import_id)
        return self.view(import_id)

    def retry(self, import_id: str, key: str | None = None) -> dict:
        service = self.get_service()
        with self.lock:
            state = self._state(import_id)
            waiting = self._waiting_entities(service) if service is not None else {}
            for group in state["groups"]:
                if key is None or group["key"] == key:
                    unreviewed = (group.get("verify") or {}).get("status") == "failed"
                    unfinished = group.get("registered") and (
                        unreviewed or group.get("error") or not group.get("label")
                    )
                    if unfinished and group["target"] in waiting:
                        group["registered"] = False
                        # A failed review is repeated on the same labels; anything else that is
                        # incomplete is labelled again.
                        if group.get("error") or not unreviewed:
                            group["draft"] = None
                        group["verify"] = None
                    if not group.get("registered") and (group.get("draft") or {}).get("error"):
                        group["draft"] = None  # left by a run that stopped before registering
                    group["error"] = None
            for row in state["rows"]:
                if row.get("status") == "failed":
                    row["status"] = None
            state["error"] = None
            self._save(state)
        self.enqueue(import_id)
        return self.view(import_id)

    def _waiting_entities(self, service) -> dict[str, dict]:
        """Registry rows of new entities the live graph does not have yet, by entity id."""
        from visualseek_retrieval.admin_overlay import load_new_entities

        live = service.admin_index.graph_entities
        rows = load_new_entities(Path(self.settings.admin_dir))
        return {entity_id: row for entity_id, row in rows.items() if entity_id not in live}

    def _wanted_elsewhere(self, group: dict) -> bool:
        """Another group, of any import, shares this group's new entity."""
        return any(
            other is not group
            and other.get("target") == group["target"]
            and (other.get("decision") or {}).get("type") == "new"
            for state in self.states.values()
            for other in state["groups"]
        )

    def pending_new_entities(self, service) -> list[dict]:
        """Registered new entities the live graph does not have yet (the next release adds them)."""
        rows = self._waiting_entities(service)
        names = service.admin_index.category_names
        out = []
        for entity_id, row in sorted(rows.items(), key=lambda kv: kv[1]["name"].casefold()):
            label = row.get("label") or {}
            out.append(
                {
                    "entity_id": entity_id,
                    "name": row["name"],
                    "import_id": row.get("import_id"),
                    "category": label.get("category"),
                    "category_name": names.get(label.get("category"), (None,))[0],
                    "product_type": label.get("product_type"),
                    "labelled": bool(label),
                    "unverified": (row.get("verify") or {}).get("status") == "failed",
                }
            )
        return out

    def after_release(self) -> None:
        """Publish the images of new entities that the release just added."""
        with self.lock:
            ids = [
                s["id"]
                for s in self.states.values()
                if any((g.get("decision") or {}).get("type") == "new" for g in s["groups"])
            ]
        for import_id in ids:
            self.enqueue(import_id)

    def resume(self) -> None:
        """At start-up: run every import that still has work (a restart interrupted it)."""
        with self.lock:
            ids = [s["id"] for s in self.states.values() if s["status"] not in ("done",)]
        for import_id in ids:
            self.enqueue(import_id)

    def enqueue(self, import_id: str) -> None:
        with self.lock:
            if import_id in self.queued:
                return
            self.queued.add(import_id)
            state = self.states[import_id]
            if state["status"] not in ("running",):
                state["status"] = "queued"
        self.worker.submit(self._run, import_id)

    # ---------------------------------------------------------------- views

    def _state(self, import_id: str) -> dict:
        state = self.states.get(import_id)
        if state is None:
            raise ApplicationError("Unknown import.", code="not_found", status_code=404)
        return state

    @staticmethod
    def _group(state: dict, key: str) -> dict:
        for group in state["groups"]:
            if group["key"] == key:
                return group
        raise ApplicationError("Unknown group.", code="not_found", status_code=404)

    @staticmethod
    def _kept(state: dict, group: dict) -> list[str]:
        return [
            r["asset_id"]
            for r in state["rows"]
            if r["group"] == group["key"] and r.get("status") == "ok"
        ]

    def _group_status(self, state: dict, group: dict, service) -> str:
        rows = [r for r in state["rows"] if r["group"] == group["key"]]
        if any(r.get("status") is None for r in rows) or group.get("match") is None:
            return "processing"
        kept = self._kept(state, group)
        decision = group.get("decision")
        if decision is None:
            return "waiting_match"
        if not kept:
            return "no_images"
        published = set(group.get("published") or ())
        if decision["type"] == "existing":
            return "published" if published >= set(kept) else "publishing"
        if not group.get("registered"):
            return "label_failed" if group.get("error") else "labelling"
        live = service is not None and group["target"] in service.admin_index.graph_entities
        if not live:
            if (group.get("verify") or {}).get("status") == "failed":
                return "verify_failed"
            return "ready" if group.get("label") else "ready_unlabelled"
        return "released" if published >= set(kept) else "publishing"

    def _summary(self, state: dict) -> dict:
        service = self.get_service()
        statuses = [self._group_status(state, g, service) for g in state["groups"]]
        kinds = [
            ((g.get("decision") or {}).get("type"), (g.get("match") or {}).get("kind"))
            for g in state["groups"]
        ]
        rows = state["rows"]
        return {
            "id": state["id"],
            "file_name": state["file_name"],
            "created_at": state["created_at"],
            "actor": (state.get("actor") or {}).get("email"),
            "status": state["status"],
            "step": state["step"],
            "progress": state["progress"],
            "error": state["error"],
            "counts": {
                "rows": len(rows) + len(state["skipped"]),
                "images": sum(r.get("status") == "ok" for r in rows),
                "duplicates": sum(r.get("status") == "duplicate" for r in rows),
                "failed": sum(r.get("status") == "failed" for r in rows),
                "skipped": len(state["skipped"]),
                "groups": len(state["groups"]),
                "existing": sum(d == "existing" for d, _ in kinds),
                "new": sum(d == "new" for d, _ in kinds),
                "waiting_match": statuses.count("waiting_match"),
                "ready": sum(s in WAITING_RELEASE for s in statuses),
                "released": statuses.count("released"),
                "published_images": sum(len(g.get("published") or ()) for g in state["groups"]),
                "label_failed": statuses.count("label_failed"),
                "verify_failed": statuses.count("verify_failed"),
            },
            "stages": [
                {"id": s["id"], "status": s["status"]}
                for s in self._pipeline(state, service)["stages"]
            ],
        }

    def _group_view(self, state: dict, group: dict, service) -> dict:
        kept = self._kept(state, group)
        rows = [r for r in state["rows"] if r["group"] == group["key"]]
        match = group.get("match") or {}
        index = service.admin_index if service is not None else None

        def thumb(entity_id: str) -> str | None:
            if index is None:
                return None
            return next(iter(index.images.get(entity_id, ())), None)

        target = group.get("target")
        label = group.get("label") or {}
        enrich = group.get("enrich") or {}
        names = index.category_names if index else {}
        return {
            "key": group["key"],
            "name": group["name"],
            "csv_entity_id": group["csv_entity_id"],
            "kind": match.get("kind"),
            "score": match.get("score"),
            "candidates": [
                {
                    **c,
                    "thumb": thumb(c["entity_id"]),
                    "images": len(index.images.get(c["entity_id"], ())) if index else 0,
                }
                for c in match.get("candidates") or []
            ],
            "decision": {k: v for k, v in (group.get("decision") or {}).items() if k != "actor"}
            or None,
            "status": self._group_status(state, group, service),
            "target": {
                "id": target,
                "name": index.name(target)
                if index is not None and target in index.graph_entities
                else group["name"],
                "live": bool(index is not None and target in index.graph_entities),
            }
            if target
            else None,
            "rows": len(rows),
            "images": len(kept),
            "duplicates": sum(r.get("status") == "duplicate" for r in rows),
            "failed": sum(r.get("status") == "failed" for r in rows),
            "published": len(group.get("published") or ()),
            "thumbs": kept[:THUMBS],
            "label": {
                "category": label.get("category"),
                "category_name": names.get(label.get("category"), (None,))[0],
                "product_type": label.get("product_type"),
                "basis": label.get("basis"),
                "confidence": label.get("confidence"),
                "model": label.get("model"),
            }
            if label
            else None,
            "enrich": {
                k: enrich.get(k)
                for k in (
                    "brand",
                    "treats",
                    "ingredients",
                    "fits",
                    "origin",
                    "material",
                    "form_factor",
                    "target_audience",
                )
            }
            if enrich
            else None,
            "error": group.get("error"),
            "phase": group.get("phase") if state["status"] == "running" else None,
            "verify": _verify_view(group["verify"], names) if group.get("verify") else None,
            "graph": group.get("graph"),
        }

    # ---------------------------------------------------------------- the job

    def _set(self, state: dict, **fields) -> None:
        with self.lock:
            state.update(fields)
            self._save(state)

    def _set_running(self, state: dict, running: set[str], active: list, progress: dict) -> bool:
        """Record what runs now and keep each running stage's time; True when that changed."""
        now = time.time()
        with self.lock:
            timeline = state.setdefault("timeline", {})
            for stage in TIMED_STAGES:
                if stage in running:
                    entry = timeline.setdefault(stage, {"seconds": 0.0})
                    entry.setdefault("since", now)
                elif stage in timeline:
                    _clock_off(timeline[stage], now)
            ordered = [s for s in import_progress.STAGES if s in running]
            changed = state.get("running") != ordered
            state.update(running=ordered, active=active, progress=progress)
        return changed

    def _event(self, state: dict, step: str, text: str, level: str = "info") -> None:
        """A line of the import's log; saved with the next save of the state."""
        with self.lock:
            events = state.setdefault("events", [])
            events.append({"at": _now(), "step": step, "level": level, "text": text})
            del events[:-EVENT_LIMIT]

    def _run(self, import_id: str) -> None:
        with self.lock:
            self.queued.discard(import_id)
            state = self.states[import_id]
            for entry in [*(state.get("timeline") or {}).values(), state.get("clock") or {}]:
                entry.pop("since", None)  # left by a run that the process did not survive
            for group in state["groups"]:
                group["phase"] = None
            state.update(active=[], running=[], failed_stage=None)
            state.setdefault("clock", {"seconds": 0.0})["since"] = time.time()
        self._set(state, status="running", step="run", error=None)
        run = None
        try:
            service = self.get_service()
            if service is None:
                raise RuntimeError("search service is not loaded")
            run = ImportRun(self, state, service)
            run.run()
            service = self.get_service()
            statuses = [self._group_status(state, g, service) for g in state["groups"]]
            if "waiting_match" in statuses:
                status = "waiting_match"
            elif set(WAITING_RELEASE) & set(statuses):
                status = "waiting_release"
            elif "label_failed" in statuses:
                status = "label_failed"
            else:
                status = "done"
            with self.lock:
                _stop_clocks(state, time.time())
                state.update(active=[], running=[])
            self._set(state, status=status, step="done")
        except Exception as error:  # the import shows the error; a retry runs the job again
            logger.exception("import_failed", import_id=import_id)
            message = str(error)[:300] or type(error).__name__
            stage = run.failed_stage if run is not None else None
            with self.lock:
                _stop_clocks(state, time.time())
                for group in state["groups"]:
                    group["phase"] = None
                state.update(active=[], running=[], failed_stage=stage)
                self._event(state, stage or "queued", f"Dừng vì lỗi: {message}", "error")
            self._set(state, status="failed", error=message)

    # step 1: download images and pages -----------------------------------------------------

    def _downloader(
        self, known: set[str], folder: Path, keep: Callable[[str, Path, bytes], None]
    ) -> Callable[[dict], dict]:
        """download(row) for the fetch threads: the image and its source page. A new image goes
        to ``keep``; the state is left to _apply_download."""
        from visualseek_retrieval import page_context
        from visualseek_retrieval.csv_import import page_summary

        polite = page_context.Polite(HOST_INTERVAL)
        pages: dict[str, dict] = {}
        page_locks: dict[str, threading.Lock] = {}
        guard = threading.Lock()

        def page_of(url: str) -> dict | None:
            if not url:
                return None
            with guard:
                lock = page_locks.setdefault(url, threading.Lock())
            with lock:  # rows of one product often share a page: fetch and cache it once
                if url not in pages:
                    try:
                        pages[url] = page_context.fetch_page(url, polite, retries=1)
                    except Exception as error:  # a parser bug must not fail the image
                        pages[url] = {"status": "failed", "error": str(error)[:200]}
                return pages[url]

        def download(row: dict) -> dict:
            try:
                host = page_context.check_public(row["image_url"])
                polite.wait(host)
                body, final_url, _ = page_context.fetch_image(
                    row["image_url"], MAX_IMAGE_BYTES, referer=row["page_url"] or None
                )
            except Exception as error:
                return {"status": "failed", "reason": f"tải ảnh lỗi: {str(error)[:160]}"}
            raw_id = hashlib.sha256(body).hexdigest()
            try:
                data, extension, size = _normalise_image(body)
            except ValueError as error:
                return {"status": "failed", "reason": str(error)}
            asset_id = hashlib.sha256(data).hexdigest()
            if asset_id not in known and raw_id not in known:
                keep(asset_id, folder / f"{asset_id}.{extension}", data)
            page = page_of(row["page_url"])
            return {
                "raw_id": raw_id,
                "asset_id": asset_id,
                "extension": extension,
                "size": size,
                "final_url": final_url,
                "page": page_summary(page, row["image_url"]) if page else None,
            }

        return download

    def _apply_download(
        self, state: dict, row: dict, result: dict, known: set[str], seen: dict[str, int]
    ) -> bool:
        """Record what a download gave a row; True when the row keeps its image."""
        with self.lock:
            if result.get("status") == "failed":
                row.update(status="failed", reason=result["reason"])
                return False
            asset_id = result["asset_id"]
            if asset_id in known or result["raw_id"] in known:
                row.update(status="duplicate", reason="ảnh đã có trong kho", asset_id=asset_id)
                return False
            if asset_id in seen:
                row.update(
                    status="duplicate",
                    reason=f"trùng ảnh dòng {seen[asset_id]}",
                    asset_id=asset_id,
                    dup_of=asset_id,
                )
                return False
            file_name = f"{asset_id}.{result['extension']}"
            domain = urlsplit(row["page_url"] or row["image_url"]).hostname or ""
            self._write_item(
                state,
                {
                    "asset_id": asset_id,
                    "file": file_name,
                    "width": result["size"][0],
                    "height": result["size"][1],
                    "image_url": row["image_url"],
                    "page_url": row["page_url"] or None,
                    "page_title": row["page_title"],
                    "domain": domain.lower(),
                    "page": result["page"],
                    "ocr": None,
                },
            )
            row.update(status="ok", asset_id=asset_id, file=file_name)
            seen[asset_id] = row["line"]
            self.staged[asset_id] = self.root / state["id"] / "images" / file_name
            return True

    # step 3: OCR -------------------------------------------------------------------------

    @property
    def ocr_pool(self) -> ThreadPoolExecutor:
        with self.lock:
            if self._ocr_pool is None:
                self._ocr_pool = ThreadPoolExecutor(
                    self.settings.admin_ocr_workers, thread_name_prefix="import-ocr"
                )
            return self._ocr_pool

    def _read_text(self, path: Path) -> tuple[list[dict], bool]:
        """(text boxes, whether the image could not be read), for an OCR thread."""
        try:
            return self._ocr_file(path), False
        except Exception as error:  # OCR is extra evidence; the image stays
            logger.warning("import_ocr_failed", file=path.name, error=str(error)[:200])
            return [], True

    def _store_text(self, state: dict, row: dict, boxes: list[dict]) -> None:
        item = self._item(state, row["asset_id"])
        item["ocr"] = boxes
        self._write_item(state, item)
        with self.lock:
            row["ocr"] = True

    def _ocr_file(self, path: Path) -> list[dict]:
        """scripts/backfill_ocr.ocr_file: longest side 960 px, no angle classifier."""
        from PIL import Image, ImageOps

        engine = getattr(self._ocr_engines, "engine", None)
        if engine is None:
            from rapidocr_onnxruntime import RapidOCR

            # One ONNX thread each: several images are read at once instead (same boxes).
            engine = RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1)
            self._ocr_engines.engine = engine
        image = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
        image.thumbnail((OCR_MAX_SIDE, OCR_MAX_SIDE))
        width, height = image.size
        result, _ = engine(np.asarray(image)[:, :, ::-1], use_cls=False)
        boxes = []
        for quad, text, score in result or []:
            xs, ys = [p[0] for p in quad], [p[1] for p in quad]
            boxes.append(
                {
                    "box": [
                        round(min(xs) / width, 3),
                        round(min(ys) / height, 3),
                        round((max(xs) - min(xs)) / width, 3),
                        round((max(ys) - min(ys)) / height, 3),
                    ],
                    "text": str(text)[:OCR_MAX_TEXT],
                    "score": round(float(score), 2),
                }
            )
        return boxes

    # step 4: match -----------------------------------------------------------------------

    def _matcher(self, service):
        from visualseek_retrieval.csv_import import EntityMatcher

        index = service.admin_index
        names = {e: index.name(e) for e in index.entities}
        strings = {
            e: [
                *(
                    index.graph_entities[m]["name"]
                    for m in index.members(e)
                    if m in index.graph_entities
                ),
                *index.aliases(e),
            ]
            for e in index.entities
        }
        return EntityMatcher(names, strings, service.pipeline.review.canonical)

    def _match(self, state: dict, service) -> None:
        todo = [g for g in state["groups"] if g.get("match") is None]
        if not todo:
            return
        matcher = self._matcher(service)
        for group in todo:
            match = matcher.match(group["name"], group["csv_entity_id"]).as_dict()
            with self.lock:
                group["match"] = match
                if match["kind"] == "existing":
                    group["decision"] = {
                        "type": "existing",
                        "entity_id": match["entity_id"],
                        "at": _now(),
                        "auto": True,
                    }
                    group["target"] = match["entity_id"]
                elif match["kind"] == "new":
                    group["decision"] = {
                        "type": "new",
                        "entity_id": None,
                        "at": _now(),
                        "auto": True,
                    }
        kinds = [g["match"]["kind"] for g in todo]
        self._event(
            state,
            "match",
            f"So khớp {len(todo)} tên: {kinds.count('existing')} sản phẩm có sẵn, "
            f"{kinds.count('near')} tên gần giống chờ bạn chọn, {kinds.count('new')} sản phẩm mới",
            "warn" if "near" in kinds else "info",
        )
        self._set(state)

    # step 2b: near duplicates --------------------------------------------------------------

    def _near_module(self):
        if self._near is None:
            self._near = _load_script("find_near_duplicates")
        return self._near

    def _feature(self, key: str, path: Path | None):
        """(phash, 16x16 thumb int16, width, height, 64x64 fine int16) or None."""
        if key in self._features:
            return self._features[key]
        near = self._near_module()
        value = None
        if path is not None and path.exists():
            try:
                from PIL import Image

                with Image.open(path) as probe:
                    width, height = probe.size
                image = near.load_rgb(path)
                thumb = np.asarray(
                    image.resize((near.THUMB, near.THUMB), Image.LANCZOS), dtype=np.int16
                )
                fine = np.asarray(
                    image.resize((near.FINE, near.FINE), Image.LANCZOS), dtype=np.int16
                )
                value = (near.phash(image), thumb, width, height, fine)
            except Exception:
                value = None
        self._features[key] = value
        return value

    def _same_picture(self, a, b) -> bool:
        if a is None or b is None:
            return False
        if bin(a[0] ^ b[0]).count("1") > NEAR_MAX_HAMMING:
            return False
        aspect = abs(np.log((a[2] / a[3]) / (b[2] / b[3])))
        if aspect > NEAR_MAX_ASPECT:
            return False
        if float(np.abs(a[1] - b[1]).mean()) > NEAR_MAX_MAE:
            return False
        return float(np.percentile(np.abs(a[4] - b[4]).max(axis=2), 99)) <= NEAR_MAX_P99

    def _dedupe_group(self, state: dict, service, group: dict) -> tuple[int, int]:
        """Within a decided group: drop an image that is the same picture (another size or
        quality) as an image the target entity already has, or as an earlier image of the group.
        Returns (images checked, images dropped)."""
        index = service.admin_index
        decision = group.get("decision")
        kept = self._kept(state, group)
        todo = set(kept) - set(group.get("near_checked") or ())
        if decision is None or not todo:
            return 0, 0
        references: list[tuple[str, object]] = []
        if decision["type"] == "existing" and group.get("target"):
            for asset_id in index.images.get(group["target"], ()):
                references.append((asset_id, self._feature(asset_id, service.image_file(asset_id))))
        folder = self.root / state["id"] / "images"
        rows = {
            r["asset_id"]: r
            for r in state["rows"]
            if r["group"] == group["key"] and r.get("status") == "ok"
        }
        same_as: dict[str, str] = {}
        for asset_id in kept:
            feature = self._feature(asset_id, folder / rows[asset_id]["file"])
            if asset_id in todo:
                same = next((r for r, f in references if self._same_picture(feature, f)), None)
                if same is not None:
                    same_as[asset_id] = same
                    continue
            references.append((asset_id, feature))
        with self.lock:
            if group.get("decision") is not decision:
                return 0, 0  # decided again meanwhile: check against the new target
            for asset_id, same in same_as.items():
                rows[asset_id].update(
                    status="duplicate", reason="gần trùng một ảnh đã có", dup_of=same
                )
            group["near_checked"] = sorted(set(group.get("near_checked") or ()) | todo)
        return len(todo), len(same_as)

    # step 4b / 6: publish images ---------------------------------------------------------------

    def _new_images(self, state: dict, group: dict) -> list:
        from PIL import Image

        from visualseek_api.application.admin import NewImage
        from visualseek_retrieval.doc_text import ocr_lines, page_lines

        published = set(group.get("published") or ())
        out = []
        for asset_id in self._kept(state, group):
            if asset_id in published:
                continue
            item = self._item(state, asset_id)
            data = (self.root / state["id"] / "images" / item["file"]).read_bytes()
            image = Image.open(io.BytesIO(data))
            image.load()
            source = {"page_title": item["page_title"], "page": item["page"]}
            context = {"pages": page_lines([source]), "ocr": ocr_lines(item["ocr"])}
            out.append(
                NewImage(
                    asset_id=asset_id,
                    data=data,
                    image=image,
                    file_name=item["file"],
                    context=context,
                    page_url=item["page_url"],
                    page_title=item["page_title"] or (item.get("page") or {}).get("title") or "",
                    domain=item["domain"] or None,
                    origin=f"csv:{state['id']}",
                )
            )
        return out

    def _publish_group(self, state: dict, group: dict, service, saved: Callable[[], None]) -> int:
        """Upsert the images the group has not published yet, 16 at a time; how many."""
        uploads = self.admin.store.uploads()
        published = set(group.get("published") or ())
        # Upserted by a run that stopped before it saved the import state.
        already = {a for a in self._kept(state, group) if a not in published and a in uploads}
        if already:
            with self.lock:
                group["published"] = sorted(published | already)
            self._save(state)
        entries = self._new_images(state, group)
        actor = (group.get("decision") or {}).get("actor") or state.get("actor") or {}
        for start in range(0, len(entries), 16):
            chunk = entries[start : start + 16]
            self.admin.add_images(service, group["target"], chunk, actor)
            with self.lock:
                group["published"] = sorted(
                    set(group.get("published") or ()) | {e.asset_id for e in chunk}
                )
            self._save(state)
            saved()
        if entries:
            logger.info(
                "import_published",
                import_id=state["id"],
                entity_id=group["target"],
                images=len(entries),
            )
        return len(entries)

    # step 5: new entities ----------------------------------------------------------------

    def _set_phase(self, rows: list[tuple[dict, dict, str]], phase: str | None) -> None:
        with self.lock:
            for group, decision, _ in rows:
                if group.get("decision") is decision:
                    group["phase"] = phase

    def _ask_labels(self, packs: list[dict], names: dict, unavailable: str | None) -> dict:
        """Classify and enrich a batch, for a model thread: {labels, relations, error,
        seconds}."""
        labels, relations, error = {}, {}, unavailable
        started = time.monotonic()
        if not unavailable:
            try:
                labels = self.labeller.classify(packs)
                relations = self.labeller.enrich(packs, labels, names)
            except Exception as exc:  # the product is still registered, with what there is
                logger.warning("import_label_failed", error=str(exc)[:300])
                error = str(exc)[:300]
        seconds = time.monotonic() - started
        return {"labels": labels, "relations": relations, "error": error, "seconds": seconds}

    def _apply_labels(self, state: dict, rows: list, answer: dict, model: str | None) -> None:
        """Keep a batch's labels in each group's ``draft`` until the review is done, so a
        restart does not ask the model again."""
        labels, relations, error = answer["labels"], answer["relations"], answer["error"]
        with self.lock:  # decide() takes it too
            for group, decision, entity_id in rows:
                if group.get("decision") is not decision:
                    continue
                label, extra = labels.get(entity_id), relations.get(entity_id)
                problem = None
                if label is None:
                    problem = error or "LLM không trả nhãn cho sản phẩm này"
                elif extra is None:
                    problem = error or "LLM không trả quan hệ cho sản phẩm này"
                group["draft"] = {"label": label, "enrich": extra, "error": problem}
        if error:
            self._event(state, "enrich", f"Làm giàu lỗi ({len(rows)} sản phẩm): {error}", "error")
        else:
            self._event(
                state,
                "enrich",
                f"{_model_label(model)} làm giàu {len(labels)}/{len(rows)} sản phẩm "
                f"({answer['seconds']:.0f} giây)",
                "info" if len(labels) == len(rows) else "warn",
            )

    def _ask_review(self, items: list[dict], names: dict) -> dict:
        """The second model's review of a batch, for a model thread: {results, model, error,
        seconds}."""
        model = self.labeller.models()["verify"]
        started = time.monotonic()
        try:
            results, model, error = self.labeller.verify(items, names)
        except Exception as exc:
            logger.warning("import_verify_failed", error=str(exc)[:300])
            results, error = {}, str(exc)[:300]
        seconds = time.monotonic() - started
        return {"results": results, "model": model, "error": error, "seconds": seconds}

    def _reviews(self, state: dict, rows: list, answer: dict, requested: str | None) -> dict:
        """entity id -> {"report", "label", "enrich"} of a reviewed batch. A product the model
        did not review gets a "failed" report."""
        results, error = answer["results"], answer["error"]
        model = answer["model"] or requested
        reviews, checks = {}, []
        for _, _, entity_id in rows:
            result = results.get(entity_id)
            if result is None:
                reviews[entity_id] = {
                    "report": {"status": "failed", "model": model, "error": error}
                }
                continue
            checks += result["checks"]
            passed = all(c["verdict"] == "confirmed" for c in result["checks"])
            report = {
                "status": "passed" if passed else "changed",
                "model": model,
                "prompt_version": verification.PROMPT_VERSION,
                "checks": result["checks"],
                "tally": verification.tally(result["checks"]),
            }
            reviews[entity_id] = {**result, "report": report}
        if results:
            counts = verification.tally(checks)
            self._event(
                state,
                "verify",
                f"{_model_label(model)} kiểm {len(results)}/{len(rows)} sản phẩm "
                f"({answer['seconds']:.0f} giây): "
                f"{counts['confirmed']} xác nhận, {counts['rejected']} bác bỏ, "
                f"{counts['unsure']} chưa chắc",
                "warn" if counts["rejected"] or counts["unsure"] else "info",
            )
        if error:
            self._event(
                state,
                "verify",
                f"Chưa kiểm chứng được {len(rows) - len(results)} sản phẩm: {error}",
                "error",
            )
        return reviews

    def _register_batch(
        self, state: dict, service, chunk: list, packs: dict, reviews: dict
    ) -> None:
        built = relations = 0
        for group, decision, entity_id in chunk:
            draft = group.get("draft")
            if draft is None or group.get("decision") is not decision:
                continue
            label, extra = draft["label"], draft["enrich"]
            review = reviews.get(entity_id) or {}
            report = review.get("report")
            if report is None and label and self.labeller.verifies:
                # Whatever path led here, nothing enters the graph without the second check.
                report = {
                    "status": "failed",
                    "model": self.labeller.models()["verify"],
                    "error": "chưa được kiểm chứng",
                }
            held = None
            if report and report["status"] == "failed":
                held = {"label": label, "enrich": extra, "error": None}
                extra = None  # relations nothing verified do not enter the graph
            elif report:
                label, extra = review["label"], review["enrich"]
            pack = _reviewed_pack(packs[entity_id], report)
            graph = self._graph_draft(service, entity_id, group["name"], label, extra, pack)
            with self.lock:  # decide() takes it too
                if group.get("decision") is not decision:
                    continue  # decided again while the models ran; that queued a new run
                self._register(
                    state,
                    group,
                    pack,
                    label,
                    extra,
                    report,
                    held,
                    draft["error"],
                    graph,
                )
                group.update(label=label, enrich=extra, verify=report, graph=graph)
                group.update(registered=True, error=draft["error"], draft=held, phase=None)
            if graph:
                built += 1
                relations += len(graph["relations"])
        with self.lock:
            for group, _, _ in chunk:
                group["phase"] = None
        if built:
            self._event(
                state,
                "graph",
                f"Sinh đồ thị cho {built} sản phẩm: {relations} quan hệ chờ áp dụng",
            )
        self._set(state)

    def _graph_modules(self):
        if self._graph_code is None:
            self._graph_code = (_load_script("build_graph_lite"), _load_script("graph_apply"))
        return self._graph_code

    def _graph_draft(
        self, service, entity_id: str, name: str, label, enrich, pack: dict
    ) -> dict | None:
        """The relations the next release adds for a new product, built by the release's own
        functions on copies: {"relations": [{rel, label}], "attributes": {...}}."""
        if not label:
            return None
        try:
            builder, apply = self._graph_modules()
            index = service.admin_index
            row = {
                "entity_id": entity_id,
                "name": name,
                "label": label,
                "enrich": enrich,
                "pack": pack,
            }
            graph = {
                "entities": list(index.graph_entities.values()),
                "brands": [dict(brand) for brand in index.brands.values()],
                "edges": [],
            }
            builder.add_admin_entities(graph, [row])
            brand_names = {brand["id"]: brand["name"] for brand in graph["brands"]}
            brand = next((e["dst"] for e in graph["edges"] if e["rel"] == "MADE_BY"), None)
            extra = {}
            if enrich:
                extra = {**enrich, "enrich_source": apply.source_of(enrich.get("model", ""))}
            entry, edges, nodes = apply.category_entry(
                name, apply.imported_label(row), extra, brand, index.category_names, entity_id
            )
        except Exception as error:  # a preview must not fail the import
            logger.warning("import_graph_draft_failed", entity_id=entity_id, error=str(error)[:200])
            return None
        values = {node: text for _, node, text in nodes}
        relations = [{"rel": "IS_A", "label": entry["category_name"]}]
        if brand:
            relations.append({"rel": "MADE_BY", "label": brand_names.get(brand, brand)})
        relations += [
            {"rel": e["rel"], "label": values.get(e["dst"], e["dst"])}
            for e in edges
            if e["rel"] != "IS_A"
        ]
        attributes = {
            field: entry[field]
            for field in ("form_factor", "target_audience", "material")
            if field in entry
        }
        return {"relations": relations, "attributes": attributes}

    def _claim(
        self, state: dict, service, group: dict, waiting: dict, assigned: set[str]
    ) -> str | None:
        """Give an unregistered new group its entity id and return it when it needs labels. A
        product that already waited for a release when the run started (the same dataset id,
        else the same name) keeps its id, and its labels when they are complete. ``assigned``:
        ids this run gave to other groups."""
        from visualseek_retrieval.csv_import import new_entity_id
        from visualseek_retrieval.text import normalize

        with self.lock:
            if not group.get("target"):
                by_name = {normalize(row["name"]): eid for eid, row in waiting.items()}
                taken = {*service.admin_index.graph_entities, *waiting, *assigned}
                for other in self.states.values():
                    taken.update(g["target"] for g in other["groups"] if g.get("registered"))
                known = group["csv_entity_id"] if group["csv_entity_id"] in waiting else None
                group["target"] = (
                    known
                    or by_name.get(normalize(group["name"]))
                    or new_entity_id(group["csv_entity_id"], group["name"], taken)
                )
            row = waiting.get(group["target"]) or {}
            report = row.get("verify") or {}
            complete = not row.get("error") and report.get("status") != "failed"
            if row.get("label") and complete:
                group.update(label=row["label"], enrich=row.get("enrich"))
                group.update(verify=row.get("verify"), registered=True, error=None)
                group.update(draft=None, graph=row.get("graph"))
                return None
            if report.get("status") == "failed" and not group.get("draft"):
                group["draft"] = row.get("draft")  # only the review is missing
            return group["target"]

    def _register(
        self, state: dict, group: dict, pack: dict, label, enrich, report, held, error, graph
    ) -> None:
        """One row of graph/admin/new_entities.jsonl. ``report``: the second model's review;
        ``held``: labels kept for another review; ``error``: what is missing."""
        actor = (group.get("decision") or {}).get("actor") or state.get("actor") or {}
        row = {
            "at": _now(),
            "actor": actor,
            "import_id": state["id"],
            "entity_id": group["target"],
            "name": group["name"],
            "op": "add",
            "pack": pack,
            "label": label,
            "enrich": enrich,
        }
        extras = {"verify": report, "draft": held, "error": error, "graph": graph}
        row.update({key: value for key, value in extras.items() if value})
        self._append_new_entity(row)

    def _drop_new_entity(self, state: dict, group: dict, actor: dict) -> None:
        self._append_new_entity(
            {
                "at": _now(),
                "actor": actor,
                "import_id": state["id"],
                "entity_id": group["target"],
                "name": group["name"],
                "op": "drop",
            }
        )

    def _append_new_entity(self, row: dict) -> None:
        from visualseek_retrieval.admin_overlay import NEW_ENTITIES_FILE

        path = Path(self.settings.admin_dir) / NEW_ENTITIES_FILE
        with self.admin.store.lock:
            row = {**row, "actor": self.admin.store.actors.public(row.get("actor"))}
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def _reviewed_pack(pack: dict, report: dict | None) -> dict:
    """The evidence to register. The release also takes a brand from the pack's JSON-LD brand
    snippets (build_graph_lite.add_admin_entities), so after a failed review none is left, and
    after a review none that names a brand it did not confirm."""
    from visualseek_retrieval.text import normalize

    if not report:
        return pack
    failed = report["status"] == "failed"
    refused = {
        normalize(check["value"])
        for check in report.get("checks") or ()
        if check["field"] == "brand" and check["outcome"] != "kept"
    }
    snippets = [
        s
        for s in pack["snippets"]
        if s["kind"] != "brand" or not (failed or normalize(s["text"]) in refused)
    ]
    return {**pack, "snippets": snippets}


def _verify_view(report: dict, names: dict) -> dict:
    """A review as the pages show it: category ids with their names."""

    def named(value: str) -> str:
        return names[value][0] if value in names else value

    checks = []
    for check in report.get("checks") or []:
        if check["field"] == "category":
            check = {**check, "value": named(check["value"])}
            if check.get("fix"):
                check["fix"] = named(check["fix"])
        checks.append(check)
    return {
        "status": report.get("status"),
        "model": report.get("model"),
        "error": report.get("error"),
        "tally": report.get("tally"),
        "checks": checks,
    }


def _normalise_image(body: bytes) -> tuple[bytes, str, tuple[int, int]]:
    """(bytes to store, extension, size). JPEG/PNG/WebP are kept as downloaded; other formats
    (GIF first frame, BMP, TIFF ...) become PNG."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(body)) as probe:
            probe.verify()
        image = Image.open(io.BytesIO(body))
        image.load()
    except Image.DecompressionBombError as error:  # not an OSError: it would end the import
        raise ValueError("ảnh quá lớn") from error
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as error:
        raise ValueError("không đọc được ảnh") from error
    if min(image.size) < MIN_IMAGE_SIDE:
        raise ValueError("ảnh quá nhỏ")
    extension = KEEP_FORMATS.get(image.format or "")
    if extension:
        return body, extension, image.size
    image.seek(0)
    frame = ImageOps.exif_transpose(image).convert("RGBA" if "A" in image.getbands() else "RGB")
    out = io.BytesIO()
    frame.save(out, format="PNG", optimize=True)
    return out.getvalue(), "png", frame.size
