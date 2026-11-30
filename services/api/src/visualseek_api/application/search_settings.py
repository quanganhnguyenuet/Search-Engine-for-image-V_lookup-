"""Runtime-tunable search settings for /admin/settings.

Overrides are stored in ``<admin_dir>/search_settings.json`` (only fields differing from the
calibrated defaults) and applied live to ``SearchService`` on its dedicated executor thread
without restarting the API.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import structlog

from visualseek_api.core.auth import AuthUser
from visualseek_api.core.errors import ApplicationError

logger = structlog.get_logger(__name__)

GroupName = Literal["text", "fusion", "image", "composed"]
GROUPS: tuple[GroupName, ...] = ("text", "fusion", "image", "composed")
HISTORY_LIMIT = 20


@dataclass(frozen=True)
class FieldSpec:
    kind: Literal["int", "float", "bool"]
    min_value: float | None = None
    max_value: float | None = None


FIELD_SPECS: dict[GroupName, dict[str, FieldSpec]] = {
    "text": {
        "top_k": FieldSpec("int", 1, 50),
        "depth": FieldSpec("int", 20, 500),
        "out_of_scope_max": FieldSpec("float", 0.2, 0.8),
        "dense_seed_min": FieldSpec("float", 0.5, 0.98),
        "dense_seed_margin": FieldSpec("float", 0.0, 0.2),
        "w_seed": FieldSpec("float", 0.0, 5.0),
        "w_dense_seed": FieldSpec("float", 0.0, 5.0),
        "w_hop": FieldSpec("float", 0.0, 5.0),
        "w_anchor": FieldSpec("float", 0.0, 5.0),
        "w_category": FieldSpec("float", 0.0, 2.0),
        "w_tier": FieldSpec("float", 0.0, 2.0),
        "visual_fusion": FieldSpec("bool"),
        "graph_prefetch": FieldSpec("bool"),
        "category_prefetch": FieldSpec("bool"),
        "group_prefetch": FieldSpec("bool"),
        "type_filter": FieldSpec("bool"),
        "type_expand": FieldSpec("bool"),
        "fill_related_only": FieldSpec("bool"),
        "condition_search": FieldSpec("bool"),
        "condition_min_targets": FieldSpec("int", 1, 20),
        "condition_supplements": FieldSpec("bool"),
    },
    "fusion": {
        "text_candidates": FieldSpec("int", 10, 300),
        "img_candidates": FieldSpec("int", 5, 200),
        "alpha_attribute": FieldSpec("float", 0.0, 1.0),
        "alpha_plain": FieldSpec("float", 0.0, 1.0),
    },
    "image": {
        "top_k": FieldSpec("int", 1, 50),
        "depth": FieldSpec("int", 20, 500),
        "group_by_product": FieldSpec("bool"),
        "group_images": FieldSpec("int", 1, 10),
        "products": FieldSpec("int", 1, 20),
        "lead_slots": FieldSpec("int", 1, 20),
        "other_slots": FieldSpec("int", 1, 10),
        "confident_margin": FieldSpec("float", 0.0, 0.2),
        "weak_match": FieldSpec("float", 0.4, 0.95),
        "similar_copy": FieldSpec("float", 0.8, 1.0),
    },
    "composed": {
        "text_weight": FieldSpec("float", 0.0, 3.0),
        "clip_share": FieldSpec("float", 0.0, 1.0),
        "target_bonus": FieldSpec("float", 0.0, 3.0),
    },
}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def default_values() -> dict[GroupName, dict[str, Any]]:
    """Calibrated defaults straight from the retrieval dataclasses."""
    from visualseek_api.application.search import SIMILAR_COPY
    from visualseek_retrieval.composed_search import ComposedSettings
    from visualseek_retrieval.fusion import TUNED
    from visualseek_retrieval.image_search import ImageSearchSettings
    from visualseek_retrieval.pipeline import Settings as TextSettings

    text_defaults = dataclasses.asdict(TextSettings())
    fusion_defaults = dataclasses.asdict(TUNED)
    image_defaults = dataclasses.asdict(ImageSearchSettings())
    image_defaults["similar_copy"] = SIMILAR_COPY
    composed_defaults = dataclasses.asdict(ComposedSettings())
    return {
        "text": {k: text_defaults[k] for k in FIELD_SPECS["text"]},
        "fusion": {k: fusion_defaults[k] for k in FIELD_SPECS["fusion"]},
        "image": {k: image_defaults[k] for k in FIELD_SPECS["image"]},
        "composed": {k: composed_defaults[k] for k in FIELD_SPECS["composed"]},
    }


def _coerce(group: GroupName, name: str, raw: Any) -> Any:
    spec = FIELD_SPECS[group][name]
    if spec.kind == "bool":
        if not isinstance(raw, bool):
            raise ApplicationError(
                f"Tham số {group}.{name} phải là kiểu bật/tắt (boolean).",
                code="invalid_search_setting",
            )
        return raw
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        raise ApplicationError(
            f"Tham số {group}.{name} phải là số.",
            code="invalid_search_setting",
        )
    if spec.kind == "int":
        if isinstance(raw, float) and not raw.is_integer():
            raise ApplicationError(
                f"Tham số {group}.{name} phải là số nguyên.",
                code="invalid_search_setting",
            )
        value: int | float = int(raw)
    else:
        value = round(float(raw), 4)
    if spec.min_value is not None and value < spec.min_value:
        raise ApplicationError(
            f"Tham số {group}.{name} tối thiểu là {spec.min_value}.",
            code="invalid_search_setting",
        )
    if spec.max_value is not None and value > spec.max_value:
        raise ApplicationError(
            f"Tham số {group}.{name} tối đa là {spec.max_value}.",
            code="invalid_search_setting",
        )
    return value


def validate_patch(patch: dict[str, Any]) -> dict[GroupName, dict[str, Any]]:
    """Validate a partial nested dict ``{group: {field: value}}``."""
    if not isinstance(patch, dict):
        raise ApplicationError("Dữ liệu cấu hình không hợp lệ.", code="invalid_search_setting")
    clean: dict[GroupName, dict[str, Any]] = {}
    for group, fields in patch.items():
        if group not in FIELD_SPECS:
            raise ApplicationError(
                f"Nhóm tham số không hợp lệ: {group}", code="invalid_search_setting"
            )
        if not isinstance(fields, dict):
            raise ApplicationError(f"Nhóm {group} phải là object.", code="invalid_search_setting")
        clean_group: dict[str, Any] = {}
        for name, value in fields.items():
            if name not in FIELD_SPECS[group]:
                raise ApplicationError(
                    f"Tham số không hỗ trợ: {group}.{name}", code="invalid_search_setting"
                )
            clean_group[name] = _coerce(group, name, value)
        if clean_group:
            clean[group] = clean_group
    return clean


def merge_effective(
    defaults: dict[GroupName, dict[str, Any]],
    overrides: dict[str, dict[str, Any]],
) -> dict[GroupName, dict[str, Any]]:
    effective = copy.deepcopy(defaults)
    for group in GROUPS:
        for key, value in (overrides.get(group) or {}).items():
            if key in effective[group]:
                effective[group][key] = value
    return effective


def diff_overrides(
    defaults: dict[GroupName, dict[str, Any]],
    effective: dict[GroupName, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Keep only fields that differ from defaults so the JSON stays minimal."""
    out: dict[str, dict[str, Any]] = {}
    for group in GROUPS:
        changed = {k: v for k, v in effective[group].items() if v != defaults[group][k]}
        if changed:
            out[group] = changed
    return out


def _apply_on_executor(service, effective: dict[GroupName, dict[str, Any]]) -> None:
    """Mutate runtime settings on the search executor thread (serialised with queries)."""
    from visualseek_retrieval.composed_search import ComposedSettings
    from visualseek_retrieval.fusion import FusionSettings
    from visualseek_retrieval.image_search import ImageSearchSettings

    pipeline = service.pipeline
    if pipeline is not None and hasattr(pipeline, "settings"):
        for key, value in effective["text"].items():
            if hasattr(pipeline.settings, key):
                setattr(pipeline.settings, key, value)
        if getattr(pipeline, "fusion", None) is not None and hasattr(pipeline.fusion, "settings"):
            pipeline.fusion.settings = FusionSettings(**effective["fusion"])
        if isinstance(getattr(service, "info", None), dict):
            service.info["settings"] = dict(pipeline.settings.__dict__)

    image_fields = {k: v for k, v in effective["image"].items() if k != "similar_copy"}
    service.image_settings = ImageSearchSettings(**image_fields)
    service.similar_copy = float(effective["image"]["similar_copy"])
    service.composed_settings = ComposedSettings(**effective["composed"])


class SearchSettingsStore:
    """Thread-safe JSON store for runtime search parameter overrides."""

    def __init__(self, admin_dir: Path, lock: threading.RLock) -> None:
        self.path = admin_dir / "search_settings.json"
        self.lock = lock

    def _read_raw(self) -> dict[str, Any]:
        with self.lock:
            if not self.path.exists():
                return {"overrides": {}, "updated_at": None, "updated_by": None, "history": []}
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception as error:
                logger.warning("search_settings_read_failed", path=str(self.path), error=str(error))
                return {"overrides": {}, "updated_at": None, "updated_by": None, "history": []}
            return {
                "overrides": data.get("overrides")
                if isinstance(data.get("overrides"), dict)
                else {},
                "updated_at": data.get("updated_at"),
                "updated_by": data.get("updated_by"),
                "history": data.get("history") if isinstance(data.get("history"), list) else [],
            }

    def _write_raw(self, payload: dict[str, Any]) -> None:
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            tmp.replace(self.path)

    def state(self) -> dict[str, Any]:
        defaults = default_values()
        raw = self._read_raw()
        # Filter out any stale/unknown keys safely when reading from disk.
        clean_overrides: dict[str, dict[str, Any]] = {}
        for group in GROUPS:
            saved_group = raw["overrides"].get(group)
            if not isinstance(saved_group, dict):
                continue
            valid_fields = {}
            for key, value in saved_group.items():
                if key in FIELD_SPECS[group]:
                    try:
                        valid_fields[key] = _coerce(group, key, value)
                    except ApplicationError:
                        continue
            if valid_fields:
                clean_overrides[group] = valid_fields
        current = merge_effective(defaults, clean_overrides)
        overrides = diff_overrides(defaults, current)
        return {
            "defaults": defaults,
            "current": current,
            "overrides": overrides,
            "updated_at": raw["updated_at"],
            "updated_by": raw["updated_by"],
            "history": raw["history"][:HISTORY_LIMIT],
        }

    def apply_saved(self, service) -> dict[str, Any]:
        snapshot = self.state()
        service.executor.submit(_apply_on_executor, service, snapshot["current"]).result()
        return snapshot

    def update(
        self,
        service,
        patch: dict[str, Any],
        user: AuthUser,
        note: str = "",
    ) -> dict[str, Any]:
        clean = validate_patch(patch)
        defaults = default_values()
        with self.lock:
            raw = self._read_raw()
            before = merge_effective(defaults, raw["overrides"])
            after = copy.deepcopy(before)
            changed: list[dict[str, Any]] = []
            for group, fields in clean.items():
                for key, value in fields.items():
                    if after[group][key] != value:
                        changed.append(
                            {
                                "group": group,
                                "field": key,
                                "before": after[group][key],
                                "after": value,
                            }
                        )
                        after[group][key] = value
            if not changed:
                return self.state()
            overrides = diff_overrides(defaults, after)
            now = _now()
            actor = {"id": user.id, "email": user.email}
            entry = {
                "at": now,
                "actor": actor,
                "note": note.strip()[:200],
                "changes": changed,
            }
            history = [entry, *raw["history"]][:HISTORY_LIMIT]
            self._write_raw(
                {
                    "overrides": overrides,
                    "updated_at": now,
                    "updated_by": actor,
                    "history": history,
                }
            )
        service.executor.submit(_apply_on_executor, service, after).result()
        logger.info("search_settings_updated", actor=user.email, changed=len(changed))
        return self.state()

    def reset(
        self,
        service,
        group: GroupName | None,
        user: AuthUser,
    ) -> dict[str, Any]:
        if group is not None and group not in FIELD_SPECS:
            raise ApplicationError(
                f"Nhóm tham số không hợp lệ: {group}", code="invalid_search_setting"
            )
        defaults = default_values()
        with self.lock:
            raw = self._read_raw()
            before = merge_effective(defaults, raw["overrides"])
            after = copy.deepcopy(before)
            target_groups: tuple[GroupName, ...] = (group,) if group else GROUPS
            changed: list[dict[str, Any]] = []
            for g in target_groups:
                for key, default_val in defaults[g].items():
                    if after[g][key] != default_val:
                        changed.append(
                            {
                                "group": g,
                                "field": key,
                                "before": after[g][key],
                                "after": default_val,
                            }
                        )
                        after[g][key] = default_val
            if not changed:
                return self.state()
            overrides = diff_overrides(defaults, after)
            now = _now()
            actor = {"id": user.id, "email": user.email}
            entry = {
                "at": now,
                "actor": actor,
                "note": f"Khôi phục mặc định ({group})" if group else "Khôi phục toàn bộ mặc định",
                "changes": changed,
            }
            history = [entry, *raw["history"]][:HISTORY_LIMIT]
            self._write_raw(
                {
                    "overrides": overrides,
                    "updated_at": now,
                    "updated_by": actor,
                    "history": history,
                }
            )
        service.executor.submit(_apply_on_executor, service, after).result()
        logger.info("search_settings_reset", actor=user.email, group=group or "all")
        return self.state()

    def preview_text(
        self,
        service,
        query: str,
        draft_patch: dict[str, Any] | None = None,
        brand_id: str | None = None,
    ) -> dict[str, Any]:
        """Run a text search with temporary draft settings on the single-threaded executor."""
        clean = validate_patch(draft_patch) if draft_patch else {}
        current_state = self.state()
        draft_effective = copy.deepcopy(current_state["current"])
        for group, fields in clean.items():
            draft_effective[group].update(fields)

        def run() -> dict[str, Any]:
            from visualseek_retrieval.fusion import FusionSettings

            previous_text = copy.deepcopy(service.pipeline.settings)
            previous_fusion = (
                copy.deepcopy(service.pipeline.fusion.settings)
                if getattr(service.pipeline, "fusion", None) is not None
                else None
            )
            try:
                for key, value in draft_effective["text"].items():
                    if hasattr(service.pipeline.settings, key):
                        setattr(service.pipeline.settings, key, value)
                if getattr(service.pipeline, "fusion", None) is not None and hasattr(
                    service.pipeline.fusion, "settings"
                ):
                    service.pipeline.fusion.settings = FusionSettings(**draft_effective["fusion"])
                raw = service.search(query, brand_id=brand_id, branch_scores=True)
            finally:
                service.pipeline.settings = previous_text
                if (
                    previous_fusion is not None
                    and getattr(service.pipeline, "fusion", None) is not None
                ):
                    service.pipeline.fusion.settings = previous_fusion
            return raw

        raw = service.executor.submit(run).result()
        entities = getattr(service.pipeline, "entities", {}) or {}
        hits = []
        for hit in raw.get("results", []):
            entity_ids = hit.get("entity_ids") or []
            names = [entities[e]["name"] for e in entity_ids if e in entities]
            hits.append(
                {
                    "asset_id": hit["asset_id"],
                    "score": round(float(hit.get("score") or 0.0), 4),
                    "scores": hit.get("scores") or {},
                    "entity_ids": entity_ids,
                    "product_names": names,
                    "categories": hit.get("categories") or [],
                }
            )
        return {
            "query": query,
            "total": len(hits),
            "out_of_scope": bool(raw.get("out_of_scope")),
            "timings": raw.get("timings") or {},
            "channels": raw.get("channels") or {},
            "results": hits,
        }
