"""CSV import job, end to end on a fake search service (no network, no GPU, no LLM)."""

import io
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from visualseek_api.application import import_runner
from visualseek_api.application import imports as imports_module
from visualseek_api.application.admin import AdminService
from visualseek_api.application.graph_view import GraphView
from visualseek_api.core.config import Settings
from visualseek_retrieval import verification
from visualseek_retrieval.entity_review import EntityReview

A1 = "a" * 64


def png(color: tuple[int, int, int], size: int = 64, mark: int = 0) -> bytes:
    image = Image.new("RGB", (size, size), color)
    for x in range(mark):  # a few pixels make another picture with the same colour
        image.putpixel((x, x), (255 - color[0], 0, 0))
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


IMAGES = {
    "https://shop.vn/siro-1.png": png((200, 30, 30)),
    "https://shop.vn/siro-1-copy.png": png((200, 30, 30)),  # same bytes
    "https://shop.vn/dua.png": png((30, 200, 30)),
    "https://shop.vn/pia-1.png": png((30, 30, 200), mark=40),
    "https://shop.vn/pia-2.png": png((220, 220, 30), mark=40),
}


class FakeEncoder:
    def __init__(self) -> None:
        self.model = SimpleNamespace(max_seq_length=64)

    def encode(self, texts, batch_size: int = 16):
        return np.ones((len(texts), 4), np.float32)


class FakeImages:
    def encode_images(self, images):
        return np.ones((len(images), 3), np.float32)


class FakeFusion:
    def __init__(self) -> None:
        self.ids: list[str] = []

    def extend(self, ids, doc, img) -> None:
        self.ids += ids


class FakeQdrant:
    def __init__(self) -> None:
        self.points: list = []

    def upsert(self, collection, points, wait=True) -> None:
        self.points += points


def fake_service() -> SimpleNamespace:
    graph = {
        "entities": [
            {"id": "e1", "name": "Siro ho Bảo Thanh", "aliases": ["siro ho bao thanh"],
             "notes": [], "brand_id": None},
            {"id": "e2", "name": "Nước dừa", "aliases": ["nuoc dua"], "notes": [],
             "brand_id": None},
        ],
        "brands": [],
        "edges": [],
        "fingerprint": "f",
    }  # fmt: skip
    categories = {"taxonomy_sha256": "t", "category_names": {"food.drink": "Đồ uống"},
                  "entities": {}, "edges": []}  # fmt: skip
    review = EntityReview()
    pipeline = SimpleNamespace(
        graph=graph,
        review=review,
        payloads={},
        fusion=FakeFusion(),
        image_encoder=FakeImages(),
        encoder=FakeEncoder(),
        client=FakeQdrant(),
        collection="c",
    )
    service = SimpleNamespace(
        pipeline=pipeline,
        graph_view=GraphView(graph, categories, review),
        categories=categories,
        asset_entities={A1: ["e1"]},
        image_paths={A1: "x.jpg"},
        details={},
        base_blocked=[],
        upload_paths={},
        info={"graph_fingerprint": "f", "doc_texts_sha256": "d"},
        executor=ThreadPoolExecutor(max_workers=1),
        avg_doc_tokens=10.0,
    )
    service.image_file = lambda asset_id: None
    return service


def reviewer(decide: dict, calls: list | None = None):
    """A fake second model: ``decide`` maps a field to its verdict, any other is confirmed."""

    def verify(self, items, names):
        if calls is not None:
            calls.append([item["pack"]["name"] for item in items])
        results = {}
        for item in items:
            claims = verification.claims_of(item["label"], item["enrich"])
            verdicts = {
                c["id"]: {"verdict": decide.get(c["field"], "confirmed"), "reason": "", "fix": ""}
                for c in claims
            }
            label, enrich, checks = verification.apply_verdicts(
                item["label"], item["enrich"], claims, verdicts, ["food.drink"]
            )
            results[item["pack"]["entity_id"]] = {
                "label": label,
                "enrich": enrich,
                "checks": checks,
            }
        return results, "9router:ag/test", None

    return verify


@pytest.fixture
def setup(tmp_path, monkeypatch: pytest.MonkeyPatch):
    from visualseek_retrieval import page_context

    def fetch_image(url, max_bytes=0, referer=None):
        if url not in IMAGES:
            raise ValueError("HTTP 404")
        return IMAGES[url], url, "image/png"

    def fetch_page(url, polite, retries=2):
        return {"status": "ok", "title": "Bánh pía Sóc Trăng chính hãng", "h1": [],
                "og_title": "", "description": "Đặc sản Sóc Trăng", "products": []}  # fmt: skip

    monkeypatch.setattr(page_context, "fetch_image", fetch_image)
    monkeypatch.setattr(page_context, "fetch_page", fetch_page)
    monkeypatch.setattr(page_context, "check_public", lambda url: "shop.vn")
    monkeypatch.setattr(imports_module, "HOST_INTERVAL", 0.0)
    monkeypatch.setattr(imports_module.ImportService, "_ocr_file", lambda self, path: [])
    labeller = imports_module.Labeller
    monkeypatch.setattr(labeller, "available", lambda self: None)
    monkeypatch.setattr(
        labeller,
        "classify",
        lambda self, packs: {
            p["entity_id"]: {"category": "food.drink", "product_type": "Bánh", "market_tier":
                             "not_applicable", "evidence": ["n1"], "basis": "evidence",
                             "confidence": "high", "model": "agy:test", "prompt_version": "v"}
            for p in packs
        },
    )  # fmt: skip
    monkeypatch.setattr(
        labeller, "enrich", lambda self, packs, labels, names: {
            p["entity_id"]: {"brand": "", "treats": [], "origin": "Sóc Trăng", "model": "agy:t"}
            for p in packs
        },
    )  # fmt: skip
    monkeypatch.setattr(labeller, "verify", reviewer({}))
    settings = Settings(
        _env_file=None, admin_dir=str(tmp_path / "admin"), admin_data_dir=str(tmp_path / "data")
    )
    service = fake_service()
    admin = AdminService(settings)
    admin.prepare(service)
    imports = admin.imports
    imports.get_service = lambda: service
    monkeypatch.setattr(imports, "enqueue", lambda import_id: None)  # run by hand below
    return admin, imports, service, tmp_path


CSV = (
    "Tên entity,URL ảnh,URL trang nguồn,Tiêu đề nguồn\n"
    "Siro ho Bảo Thanh,https://shop.vn/siro-1.png,https://shop.vn/p1,Siro ho Bảo Thanh 125ml\n"
    "Siro ho Bảo Thanh,https://shop.vn/siro-1-copy.png,,\n"
    "Siro ho Bảo Thanh,https://shop.vn/missing.png,,\n"
    "Nước dừa xiêm Bến Tre,https://shop.vn/dua.png,,\n"
    "Bánh pía Sóc Trăng,https://shop.vn/pia-1.png,https://shop.vn/p2,Bánh pía\n"
    "Bánh pía Sóc Trăng,https://shop.vn/pia-2.png,https://shop.vn/p2,Bánh pía\n"
)
ACTOR = {"id": "admin-1", "email": "admin@example.com"}


def by_name(view: dict) -> dict:
    return {g["name"]: g for g in view["groups"]}


def test_an_import_adds_existing_waits_for_near_and_registers_new(setup) -> None:
    admin, imports, service, tmp_path = setup

    created = imports.create("batch.csv", CSV.encode("utf-8"), ACTOR)
    imports._run(created["id"])
    view = imports.view(created["id"])
    groups = by_name(view)

    assert view["status"] == "waiting_match"
    siro = groups["Siro ho Bảo Thanh"]
    assert (siro["status"], siro["published"], siro["duplicates"], siro["failed"]) == (
        "published",
        1,
        1,
        1,
    )
    upload = next(iter(admin.store.uploads().values()))
    assert upload["entity_id"] == "e1"
    assert upload["origin"] == f"csv:{created['id']}"
    assert upload["payload"]["page_url"] == "https://shop.vn/p1"
    assert "Trang: Siro ho Bảo Thanh 125ml" in upload["doc_text"]

    dua = groups["Nước dừa xiêm Bến Tre"]
    assert (dua["status"], dua["candidates"][0]["entity_id"]) == ("waiting_match", "e2")

    pia = groups["Bánh pía Sóc Trăng"]
    assert pia["status"] == "ready"
    assert pia["label"]["category"] == "food.drink"
    registered = [
        json.loads(line)
        for line in (tmp_path / "admin/new_entities.jsonl").read_text("utf-8").splitlines()
    ]
    assert [(r["name"], r["op"], r["enrich"]["origin"]) for r in registered] == [
        ("Bánh pía Sóc Trăng", "add", "Sóc Trăng")
    ]
    pack_kinds = {s["kind"] for s in registered[0]["pack"]["snippets"]}
    assert pack_kinds == {"name", "title", "desc"}
    assert [n["name"] for n in imports.pending_new_entities(service)] == ["Bánh pía Sóc Trăng"]

    # The admin says the near name is the existing "Nước dừa".
    imports.decide(created["id"], dua["key"], "e2", False, ACTOR)
    imports._run(created["id"])
    assert by_name(imports.view(created["id"]))["Nước dừa xiêm Bến Tre"]["status"] == "published"

    # A release adds the new entity to the graph; the next run publishes its images.
    new_id = pia["target"]["id"]
    index = service.admin_index
    index.graph_entities[new_id] = {"id": new_id, "name": "Bánh pía Sóc Trăng", "aliases": [],
                                    "notes": [], "brand_id": None}  # fmt: skip
    index.entities.append(new_id)
    imports._run(created["id"])
    view = imports.view(created["id"])
    assert by_name(view)["Bánh pía Sóc Trăng"]["status"] == "released"
    assert view["status"] == "done"
    assert len(admin.store.uploads()) == 4
    assert {p.payload["entity_ids"][0] for p in service.pipeline.client.points} == {
        "e1",
        "e2",
        new_id,
    }


def test_choosing_an_existing_entity_drops_a_registered_new_one(setup) -> None:
    _, imports, service, tmp_path = setup
    created = imports.create("b.csv", CSV.encode("utf-8"), ACTOR)
    imports._run(created["id"])
    pia = by_name(imports.view(created["id"]))["Bánh pía Sóc Trăng"]

    imports.decide(created["id"], pia["key"], "e2", False, ACTOR)

    assert imports.pending_new_entities(service) == []
    ops = [
        json.loads(line)["op"]
        for line in (tmp_path / "admin/new_entities.jsonl").read_text("utf-8").splitlines()
    ]
    assert ops == ["add", "drop"]


def test_an_image_already_in_the_collection_is_a_duplicate(setup) -> None:
    _, imports, service, _ = setup
    import hashlib

    service.image_paths[hashlib.sha256(IMAGES["https://shop.vn/dua.png"]).hexdigest()] = "d.png"
    created = imports.create("c.csv", CSV.encode("utf-8"), ACTOR)
    imports._run(created["id"])

    issues = imports.view(created["id"])["issues"]
    assert {"line": 5, "status": "duplicate", "reason": "ảnh đã có trong kho"}.items() <= next(
        i for i in issues if i["line"] == 5
    ).items()


def test_a_csv_without_the_needed_columns_is_refused(setup) -> None:
    from visualseek_api.core.errors import ApplicationError

    _, imports, _, _ = setup
    with pytest.raises(ApplicationError) as error:
        imports.create("x.csv", b"name_only\nabc\n", ACTOR)
    assert error.value.code == "invalid_csv"


def test_staged_images_are_served_until_published(setup) -> None:
    _, imports, _, _ = setup
    created = imports.create("d.csv", CSV.encode("utf-8"), ACTOR)
    imports._run(created["id"])
    dua = by_name(imports.view(created["id"]))["Nước dừa xiêm Bến Tre"]

    assert imports.staged_file(dua["thumbs"][0]) is not None


def test_the_same_picture_at_another_size_is_a_near_duplicate(setup) -> None:
    _, imports, _, _ = setup
    IMAGES["https://shop.vn/siro-big.png"] = png((200, 30, 30), size=96)
    csv = (
        "Tên entity,URL ảnh\n"
        "Siro ho Bảo Thanh,https://shop.vn/siro-1.png\n"
        "Siro ho Bảo Thanh,https://shop.vn/siro-big.png\n"
    )
    created = imports.create("e.csv", csv.encode("utf-8"), ACTOR)
    imports._run(created["id"])

    view = imports.view(created["id"])
    assert [(i["line"], i["reason"]) for i in view["issues"]] == [(3, "gần trùng một ảnh đã có")]
    assert by_name(view)["Siro ho Bảo Thanh"]["published"] == 1


def registry(tmp_path) -> list[dict]:
    path = tmp_path / "admin/new_entities.jsonl"
    return [json.loads(x) for x in path.read_text("utf-8").splitlines()] if path.exists() else []


def run(imports, text: str) -> dict:
    created = imports.create("f.csv", text.encode("utf-8"), ACTOR)
    imports._run(created["id"])
    return imports.view(created["id"])


def release(service, entity_id: str, name: str) -> None:
    index = service.admin_index
    index.graph_entities[entity_id] = {"id": entity_id, "name": name, "aliases": [],
                                       "notes": [], "brand_id": None}  # fmt: skip
    index.entities.append(entity_id)


PIA = "Bánh pía Sóc Trăng"
PIA_ONE = f"Tên entity,URL ảnh\n{PIA},https://shop.vn/pia-1.png\n"
PIA_TWO = f"Tên entity,URL ảnh\n{PIA},https://shop.vn/pia-2.png\n"


def test_a_picture_with_too_many_pixels_fails_only_its_row(setup, monkeypatch) -> None:
    _, imports, _, _ = setup
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 5000)  # 64x64 passes, 128x128 is refused
    monkeypatch.setitem(IMAGES, "https://shop.vn/bomb.png", png((9, 9, 9), size=128))

    view = run(
        imports,
        "Tên entity,URL ảnh\n"
        "Siro ho Bảo Thanh,https://shop.vn/siro-1.png\n"
        "Siro ho Bảo Thanh,https://shop.vn/bomb.png\n",
    )

    assert (view["status"], view["error"]) == ("done", None)
    assert [(i["line"], i["status"], i["reason"]) for i in view["issues"]] == [
        (3, "failed", "ảnh quá lớn")
    ]
    assert by_name(view)["Siro ho Bảo Thanh"]["published"] == 1


@pytest.mark.parametrize("second", [PIA_ONE, PIA_TWO], ids=["same file", "other picture"])
def test_a_new_product_waiting_for_a_release_is_registered_once(setup, monkeypatch, second) -> None:
    admin, imports, service, _ = setup
    classify, asked = imports_module.Labeller.classify, []

    def counting(self, packs):
        asked.append(len(packs))
        return classify(self, packs)

    monkeypatch.setattr(imports_module.Labeller, "classify", counting)
    one, two = run(imports, PIA_ONE), run(imports, second)

    target = by_name(one)[PIA]["target"]["id"]
    assert by_name(two)[PIA]["target"]["id"] == target
    assert by_name(two)[PIA]["status"] == "ready"
    assert by_name(two)[PIA]["label"]["category"] == "food.drink"
    assert [n["entity_id"] for n in imports.pending_new_entities(service)] == [target]
    assert asked == [1]

    release(service, target, PIA)
    for view in (one, two):
        imports._run(view["id"])
        assert imports.view(view["id"])["status"] == "done"
    assert len(admin.store.uploads()) == (1 if second == PIA_ONE else 2)


def test_leaving_a_shared_new_entity_keeps_it_for_the_other_import(setup) -> None:
    _, imports, service, tmp_path = setup
    one, two = run(imports, PIA_ONE), run(imports, PIA_TWO)
    key = by_name(one)[PIA]["key"]

    imports.decide(two["id"], key, "e2", False, ACTOR)
    assert [n["name"] for n in imports.pending_new_entities(service)] == [PIA]
    assert [r["op"] for r in registry(tmp_path)] == ["add"]

    imports.decide(one["id"], key, "e2", False, ACTOR)
    assert imports.pending_new_entities(service) == []
    assert [r["op"] for r in registry(tmp_path)] == ["add", "drop"]


def test_an_unlabelled_pending_entity_is_labelled_under_the_same_id(setup, monkeypatch) -> None:
    _, imports, service, _ = setup
    available = imports_module.Labeller.available
    monkeypatch.setattr(imports_module.Labeller, "available", lambda self: "off")
    one = run(imports, PIA_ONE)
    assert by_name(one)[PIA]["status"] == "ready_unlabelled"

    monkeypatch.setattr(imports_module.Labeller, "available", available)
    two = run(imports, PIA_TWO)

    assert by_name(two)[PIA]["target"]["id"] == by_name(one)[PIA]["target"]["id"]
    assert [(n["name"], n["labelled"]) for n in imports.pending_new_entities(service)] == [
        (PIA, True)
    ]


@pytest.mark.parametrize("choice", ["existing", "new"])
def test_a_decision_made_while_labelling_wins(setup, monkeypatch, choice) -> None:
    """The admin may change a group while the labeller runs: the old answer is dropped and the
    run going on applies the new decision."""
    _, imports, _, tmp_path = setup
    created = imports.create("batch.csv", CSV.encode("utf-8"), ACTOR)
    classify, decided = imports_module.Labeller.classify, []

    def decide_during_labelling(self, packs):
        if not decided:
            pia = by_name(imports.view(created["id"]))[PIA]
            assert pia["status"] == "labelling"
            entity_id = "e2" if choice == "existing" else None
            imports.decide(created["id"], pia["key"], entity_id, choice == "new", ACTOR)
            decided.append(pia["key"])
        return classify(self, packs)

    monkeypatch.setattr(imports_module.Labeller, "classify", decide_during_labelling)
    imports._run(created["id"])

    def outcome():
        pia = by_name(imports.view(created["id"]))[PIA]
        rows = [(r["op"], r["entity_id"]) for r in registry(tmp_path)]
        return pia["status"], pia["target"]["id"], rows

    first = outcome()
    status, target, rows = first
    if choice == "existing":
        assert (status, target, rows) == ("published", "e2", [])
    else:
        assert status == "ready"
        assert target not in (None, "e2")
        assert rows == [("add", target)]  # only the answer to the new decision

    imports._run(created["id"])  # decide() queued the job again: nothing is left to do
    assert outcome() == first


# ---- the second model's review and the stage counts ------------------------------------------


def stages(view: dict) -> dict:
    return {s["id"]: s for s in view["pipeline"]["stages"]}


def test_only_what_the_reviewer_confirms_enters_the_graph(setup, monkeypatch) -> None:
    _, imports, _, tmp_path = setup
    monkeypatch.setattr(imports_module.Labeller, "verify", reviewer({"origin": "rejected"}))

    view = run(imports, PIA_ONE)

    pia = by_name(view)[PIA]
    assert (pia["status"], pia["verify"]["status"]) == ("ready", "changed")
    assert [(c["field"], c["outcome"]) for c in pia["verify"]["checks"]] == [
        ("category", "kept"),
        ("product_type", "kept"),
        ("origin", "removed"),
    ]
    assert pia["enrich"]["origin"] == ""
    assert [r["rel"] for r in pia["graph"]["relations"]] == ["IS_A"]
    assert registry(tmp_path)[0]["enrich"]["origin"] == ""
    assert stages(view)["verify"]["counts"]["rejected"] == 1


@pytest.mark.parametrize("review", ["rejected", "failed"])
def test_a_refused_brand_does_not_come_back_from_the_source_page(
    setup, monkeypatch, review
) -> None:
    """The release also reads brands from the pages' JSON-LD, so the registered evidence must
    not offer a brand the review did not confirm."""
    from visualseek_retrieval import page_context

    _, imports, _, tmp_path = setup
    page = {"status": "ok", "title": "Bánh pía", "h1": [], "og_title": "", "description": "",
            "products": [{"type": "Product", "name": PIA, "brand": "Sóc Trăng"}]}  # fmt: skip
    monkeypatch.setattr(page_context, "fetch_page", lambda url, polite, retries=2: page)
    monkeypatch.setattr(
        imports_module.Labeller,
        "enrich",
        lambda self, packs, labels, names: {
            p["entity_id"]: {"brand": "Sóc Trăng", "model": "9router:cx/t"} for p in packs
        },
    )
    verify = reviewer({"brand": "rejected"})
    if review == "failed":
        verify = lambda self, items, names: ({}, "9router:ag/test", "quota")  # noqa: E731
    monkeypatch.setattr(imports_module.Labeller, "verify", verify)

    view = run(imports, f"Tên entity,URL ảnh,URL trang nguồn\n{PIA},https://shop.vn/pia-1.png,"
               "https://shop.vn/p2\n")  # fmt: skip

    assert [r["rel"] for r in by_name(view)[PIA]["graph"]["relations"]] == ["IS_A"]
    kinds = [s["kind"] for s in registry(tmp_path)[-1]["pack"]["snippets"]]
    assert "brand" not in kinds


def test_a_failed_review_holds_the_relations_and_a_retry_only_reviews(setup, monkeypatch) -> None:
    _, imports, service, tmp_path = setup
    classify, asked = imports_module.Labeller.classify, []

    def counting(self, packs):
        asked.append(len(packs))
        return classify(self, packs)

    monkeypatch.setattr(imports_module.Labeller, "classify", counting)
    monkeypatch.setattr(
        imports_module.Labeller,
        "verify",
        lambda self, items, names: ({}, "9router:ag/test", "quota"),
    )
    view = run(imports, PIA_ONE)

    pia = by_name(view)[PIA]
    assert (view["status"], pia["status"]) == ("waiting_release", "verify_failed")
    assert (pia["enrich"], pia["verify"]["error"]) == (None, "quota")
    assert stages(view)["verify"]["status"] == "failed"
    assert registry(tmp_path)[-1]["enrich"] is None
    assert imports.pending_new_entities(service)[0]["unverified"] is True

    monkeypatch.setattr(imports_module.Labeller, "verify", reviewer({}))
    imports.retry(view["id"], pia["key"])
    imports._run(view["id"])
    pia = by_name(imports.view(view["id"]))[PIA]

    assert asked == [1]  # the labels were kept; only the review ran again
    assert (pia["status"], pia["verify"]["status"]) == ("ready", "passed")
    category = service.admin_index.category_names["food.drink"][0]
    assert [(r["rel"], r["label"]) for r in pia["graph"]["relations"]] == [
        ("IS_A", category),
        ("ORIGIN", "Sóc Trăng"),
    ]
    assert registry(tmp_path)[-1]["enrich"]["origin"] == "Sóc Trăng"
    assert "draft" not in registry(tmp_path)[-1]


def test_a_run_that_stopped_after_labelling_does_not_ask_again_unless_it_failed(
    setup, monkeypatch
) -> None:
    _, imports, _, _ = setup
    classify, asked = imports_module.Labeller.classify, []

    def counting(self, packs):
        asked.append(len(packs))
        return classify(self, packs)

    register = imports_module.ImportService._register_batch

    def crash(self, *args):
        raise RuntimeError("stopped")

    monkeypatch.setattr(imports_module.Labeller, "classify", counting)
    monkeypatch.setattr(imports_module.ImportService, "_register_batch", crash)
    view = run(imports, PIA_ONE)
    assert (view["status"], view["pipeline"]["active"]) == ("failed", [])
    assert by_name(view)[PIA]["phase"] is None
    assert view["pipeline"]["events"][-1]["level"] == "error"

    monkeypatch.setattr(imports_module.ImportService, "_register_batch", register)
    imports.retry(view["id"])
    imports._run(view["id"])
    assert (by_name(imports.view(view["id"]))[PIA]["status"], asked) == ("ready", [1])

    group = imports.states[view["id"]]["groups"][0]
    group.update(registered=False, draft={"label": None, "enrich": None, "error": "quota"})
    imports.retry(view["id"])
    assert group["draft"] is None


def test_an_engine_without_a_second_model_skips_the_review(setup, monkeypatch) -> None:
    _, imports, _, _ = setup
    monkeypatch.setattr(imports_module.Labeller, "verifies", property(lambda self: False))

    view = run(imports, PIA_ONE)

    assert by_name(view)[PIA]["verify"] is None
    assert (stages(view)["verify"]["status"], stages(view)["verify"]["total"]) == ("skipped", 0)


def test_the_stages_count_images_and_products_until_the_release(setup) -> None:
    _, imports, service, _ = setup
    created = imports.create("batch.csv", CSV.encode("utf-8"), ACTOR)

    before = stages(imports.view(created["id"]))
    assert (before["read"]["status"], before["fetch"]["status"]) == ("done", "pending")
    assert before["enrich"]["status"] == "pending"
    # names are matched in the run: until then no product is counted as new
    assert before["enrich"]["total"] == 0

    imports._run(created["id"])
    view = imports.view(created["id"])
    now = stages(view)
    assert (now["fetch"]["done"], now["fetch"]["total"]) == (6, 6)
    assert now["fetch"]["counts"] == {"downloaded": 4, "duplicate": 1, "failed": 1}
    assert (now["ocr"]["done"], now["ocr"]["total"]) == (4, 4)
    assert now["match"]["status"] == "waiting"
    assert now["match"]["counts"] == {
        "existing": 1,
        "new": 1,
        "waiting": 1,
        "waiting_images": 1,
    }
    assert (now["dedupe"]["done"], now["dedupe"]["counts"]["held"]) == (3, 1)
    assert (now["publish"]["done"], now["publish"]["total"]) == (1, 1)
    assert (now["enrich"]["done"], now["enrich"]["total"]) == (1, 1)
    assert (now["verify"]["status"], now["verify"]["counts"]["claims"]) == ("done", 3)
    assert (now["graph"]["status"], now["graph"]["counts"]["unreleased"]) == ("waiting", 1)
    assert now["graph"]["counts"]["by_relation"] == {"IS_A": 1, "ORIGIN": 1}
    assert (now["publish_new"]["done"], now["publish_new"]["total"]) == (0, 2)
    assert view["pipeline"]["current"] == "match"
    assert (view["pipeline"]["active"], view["pipeline"]["running"]) == ([], [])
    assert view["pipeline"]["elapsed"] >= 0
    assert [e["step"] for e in view["pipeline"]["events"]] == [
        "read", "match", "fetch", "ocr", "dedupe", "publish", "enrich", "verify", "graph"
    ]  # fmt: skip
    assert [s["id"] for s in view["stages"]] == list(now)

    release(service, by_name(view)[PIA]["target"]["id"], PIA)
    dua = by_name(view)["Nước dừa xiêm Bến Tre"]
    imports.decide(created["id"], dua["key"], "e2", False, ACTOR)
    imports._run(created["id"])
    done = stages(imports.view(created["id"]))
    assert {s["status"] for s in done.values()} == {"done"}
    assert done["graph"]["counts"]["live"] == 1


def test_the_stages_show_the_batch_a_model_is_working_on(setup, monkeypatch) -> None:
    _, imports, _, _ = setup
    created = imports.create("b.csv", PIA_ONE.encode("utf-8"), ACTOR)
    seen: dict = {}

    def watching(self, items, names):
        seen.update(imports.view(created["id"]))
        return reviewer({})(self, items, names)

    monkeypatch.setattr(imports_module.Labeller, "verify", watching)
    imports._run(created["id"])

    assert (seen["pipeline"]["current"], seen["pipeline"]["running"]) == ("verify", ["verify"])
    assert [(b["step"], b["names"]) for b in seen["pipeline"]["active"]] == [("verify", [PIA])]
    assert stages(seen)["verify"]["status"] == "running"
    assert stages(seen)["enrich"]["status"] == "done"
    assert by_name(seen)[PIA]["phase"] == "verifying"


TWO_NEW = PIA_ONE + "Mứt gừng Huế,https://shop.vn/pia-2.png\n"


def test_products_finish_a_batch_at_a_time_while_the_job_runs(setup, monkeypatch) -> None:
    _, imports, _, _ = setup
    monkeypatch.setattr(import_runner, "LABEL_BATCH", 1)
    imports.settings.admin_label_parallel = 1
    created = imports.create("b.csv", TWO_NEW.encode("utf-8"), ACTOR)
    seen: list[dict] = []

    def watching(self, items, names):
        seen.append(imports.view(created["id"]))
        return reviewer({})(self, items, names)

    monkeypatch.setattr(imports_module.Labeller, "verify", watching)
    imports._run(created["id"])

    during = stages(seen[1])  # the second product is being reviewed, the first is finished
    assert (during["verify"]["done"], during["graph"]["done"]) == (1, 1)
    assert during["graph"]["counts"]["unreleased"] == 1
    assert during["graph"]["status"] == "pending"  # applying is not asked for while it runs
    assert [len(b["names"]) for b in seen[1]["pipeline"]["active"]] == [1]
    assert stages(imports.view(created["id"]))["graph"]["status"] == "waiting"


# ---- the pipeline: steps and batches at once -------------------------------------------------


def test_the_models_work_on_several_batches_at_once(setup, monkeypatch) -> None:
    _, imports, _, _ = setup
    monkeypatch.setattr(import_runner, "LABEL_BATCH", 1)
    both = threading.Barrier(2, timeout=10)  # passes only with two calls in flight
    classify, views = imports_module.Labeller.classify, []
    created = imports.create("b.csv", TWO_NEW.encode("utf-8"), ACTOR)

    def meet(self, packs):
        if both.wait() == 0:
            time.sleep(0.2)  # let the other thread leave the barrier before looking
            views.append(imports.view(created["id"]))
        else:
            time.sleep(0.8)
        return classify(self, packs)

    monkeypatch.setattr(imports_module.Labeller, "classify", meet)
    imports._run(created["id"])

    view = imports.view(created["id"])
    assert [by_name(view)[name]["status"] for name in (PIA, "Mứt gừng Huế")] == ["ready"] * 2
    assert [(b["step"], len(b["names"])) for b in views[0]["pipeline"]["active"]] == [
        ("enrich", 1),
        ("enrich", 1),
    ]


def test_every_ready_product_is_queued_before_a_batch_is_filled(setup, monkeypatch) -> None:
    """A product deduplicated in a pass is queued in that pass: otherwise the last batch leaves
    without it and the models are asked more often than needed."""
    _, imports, _, _ = setup
    queued: list[int] = []
    start = import_runner.ImportRun._start_batches

    def watch(self):
        if self._images_read() and not queued:
            queued.append(len(self.to_enrich))
        start(self)

    monkeypatch.setattr(import_runner.ImportRun, "_start_batches", watch)

    run(imports, TWO_NEW)

    assert queued == [2]


def test_images_are_read_and_labelled_while_others_still_download(setup, monkeypatch) -> None:
    from visualseek_retrieval import page_context

    _, imports, _, _ = setup
    monkeypatch.setattr(import_runner, "LABEL_BATCH", 1)
    read, labelled = threading.Event(), threading.Event()
    waits: dict[str, bool] = {}
    fetch, classify = page_context.fetch_image, imports_module.Labeller.classify

    def slow_second(url, max_bytes=0, referer=None):
        if url.endswith("pia-2.png"):  # arrives only after the first product moved on
            waits["read"] = read.wait(10)
            waits["labelled"] = labelled.wait(10)
        return fetch(url, max_bytes, referer)

    def reading(self, path):
        read.set()
        return []

    def labelling(self, packs):
        labelled.set()
        return classify(self, packs)

    monkeypatch.setattr(page_context, "fetch_image", slow_second)
    monkeypatch.setattr(imports_module.ImportService, "_ocr_file", reading)
    monkeypatch.setattr(imports_module.Labeller, "classify", labelling)

    view = run(imports, TWO_NEW)

    assert waits == {"read": True, "labelled": True}
    assert (view["status"], {g["status"] for g in view["groups"]}) == (
        "waiting_release",
        {"ready"},
    )


def test_a_failing_step_stops_the_run_and_names_it(setup, monkeypatch) -> None:
    _, imports, service, _ = setup

    def broken(collection, points, wait=True):
        raise RuntimeError("Qdrant is down")

    monkeypatch.setattr(service.pipeline.client, "upsert", broken)
    view = run(imports, "Tên entity,URL ảnh\nSiro ho Bảo Thanh,https://shop.vn/siro-1.png\n")

    assert (view["status"], view["error"]) == ("failed", "Qdrant is down")
    assert stages(view)["publish"]["status"] == "failed"
    assert (view["pipeline"]["running"], view["pipeline"]["active"]) == ([], [])


def test_a_verifying_engine_never_registers_unreviewed_relations(setup) -> None:
    """Whatever leads to registration, a label without a review goes in without relations."""
    _, imports, service, tmp_path = setup
    view = run(imports, PIA_ONE)
    state = imports.states[view["id"]]
    group = state["groups"][0]
    group.update(registered=False, draft={"label": group["label"], "enrich": group["enrich"],
                                          "error": None})  # fmt: skip
    packs = {group["target"]: {"entity_id": group["target"], "name": PIA, "snippets": []}}

    imports._register_batch(
        state, service, [(group, group["decision"], group["target"])], packs, {}
    )

    assert (group["verify"]["status"], group["enrich"]) == ("failed", None)
    assert registry(tmp_path)[-1]["enrich"] is None


def test_an_import_saved_before_the_stages_still_counts(setup) -> None:
    _, imports, _, _ = setup
    view = run(imports, PIA_ONE)
    state = imports.states[view["id"]]
    for key in ("timeline", "events", "active", "running", "clock", "failed_stage"):
        state.pop(key)
    for row in state["rows"]:
        row.pop("ocr", None)
    for group in state["groups"]:
        for key in ("draft", "verify", "graph", "phase"):
            group.pop(key, None)

    old = stages(imports.view(view["id"]))

    assert (old["ocr"]["status"], old["ocr"]["done"]) == ("done", 1)
    assert (old["enrich"]["status"], old["verify"]["status"]) == ("done", "skipped")
    assert old["graph"]["counts"]["relations"] == 0


# ---- the verifier through 9router, with the model's reply faked ------------------------------


def verify_items() -> list[dict]:
    return [
        {
            "pack": {
                "entity_id": entity_id,
                "name": name,
                "snippets": [{"id": "n1", "kind": "name", "text": name}],
            },
            "label": {"category": "food.dish", "product_type": "Bánh"},
            "enrich": {"origin": "Sóc Trăng", "ingredients": ["Paracetamol"]},
        }
        for entity_id, name in (("x1", "Bánh pía"), ("x2", "Bánh ít"))
    ]


def answer(key: str, ingredient: str) -> dict:
    verdicts = [{"id": f"c{i}", "verdict": "confirmed"} for i in (1, 2, 3)]
    verdicts.append({"id": "c4", "verdict": ingredient, "reason": "không có trong bánh"})
    return {"key": key, "verdicts": verdicts}


def router_labeller(monkeypatch, replies: list[str]):
    from visualseek_api.application.llm_router import RouterClient

    sent: list[str] = []

    def chat(self, model, system, user, schema=None, effort=""):
        sent.append(user)
        return replies[len(sent) - 1], {}

    monkeypatch.setattr(RouterClient, "chat", chat)
    settings = Settings(_env_file=None, nine_router_api="test-key")
    return imports_module.Labeller(settings), sent


def test_the_verifier_reads_a_loose_reply_and_asks_again_for_what_is_missing(monkeypatch) -> None:
    # What Antigravity really does through 9router: a code fence, and the name as the key.
    fence = "`" * 3
    first = f"{fence}json\n{json.dumps({'results': [answer('Bánh pía', 'rejected')]})}\n{fence}"
    second = json.dumps({"results": [answer("e1", "unsure")]})
    labeller, sent = router_labeller(monkeypatch, [first, second])

    results, model, error = labeller.verify(verify_items(), {"food.dish": ("Món ăn", "food")})

    assert (model, error) == (f"9router:{labeller.settings.admin_router_verify_model}", None)
    assert [results[k]["enrich"]["ingredients"] for k in ("x1", "x2")] == [[], []]
    assert [results[k]["enrich"]["origin"] for k in ("x1", "x2")] == ["Sóc Trăng"] * 2
    assert results["x1"]["checks"][-1]["outcome"] == "removed"
    assert results["x2"]["checks"][-1]["outcome"] == "held"
    assert "### e2" in sent[0] and "[c4] ingredients = Paracetamol" in sent[0]
    assert "Bánh pía" not in sent[1] and "Bánh ít" in sent[1]


def test_a_reply_without_json_is_a_failed_review_not_a_stripped_one(monkeypatch) -> None:
    labeller, sent = router_labeller(monkeypatch, ["I cannot help with that.", "still no"])

    results, _, error = labeller.verify(verify_items(), {})

    assert results == {}
    assert "JSON" in error
    assert len(sent) == 2
