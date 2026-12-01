import json

from visualseek_retrieval.cautions import CAUTIONS_FILE, box_text, caution_table

AUDIENCES = {"children", "pregnancy", "lactation"}


def flagged(parts: list[str], audience: str) -> set[str]:
    return {flag["rule"] for flag in caution_table().flags(parts, [audience])}


def test_every_flag_names_a_source_that_quotes_a_page() -> None:
    data = json.loads(CAUTIONS_FILE.read_text("utf-8"))
    assert data["reviewed_by_pharmacist"] is False
    for source_id, source in data["sources"].items():
        assert source["url"].startswith("https://") and source["quotes"], source_id
    for rule in data["rules"]:
        assert rule["audiences"] and set(rule["audiences"]) <= AUDIENCES, rule["id"]
        for entry in rule["audiences"].values():
            assert entry["reason"] and entry["sources"], rule["id"]
            assert set(entry["sources"]) <= set(data["sources"]), rule["id"]


def test_a_product_is_flagged_by_its_name_or_ingredient() -> None:
    assert flagged(["Aspirin pH8 500mg", "Acid acetylsalicylic"], "children") == {"salicylate"}
    assert flagged(["Aspegic 250mg", "Acetylsalicylate de dl lysin"], "children") == {"salicylate"}
    assert flagged(["Terpin Codein - F"], "children") == {"codeine"}
    assert flagged(["Frecoxia 60", "Etoricoxib"], "pregnancy") == {"nsaid", "etoricoxib"}
    assert flagged(["SaVi Telmisartan 80"], "pregnancy") == {"arb"}
    assert flagged(["Colflox 0.3%", "Ofloxacin"], "lactation") == {"fluoroquinolone"}


def test_a_flag_carries_its_reason_and_source() -> None:
    [flag] = caution_table().flags(["Terpin Codein"], ["lactation"])

    assert flag["audience"] == "lactation" and flag["label"] == "Codein"
    assert "cho con bú" in flag["reason"]
    assert flag["sources"][0]["url"].startswith("https://www.nhs.uk/medicines/codeine")


def test_only_the_asked_audiences_are_flagged() -> None:
    assert flagged(["SaVi Telmisartan 80"], "children") == set()
    assert caution_table().flags(["Aspirin"], []) == []
    # No table for elderly people.
    assert caution_table().flags(["Aspirin"], ["elderly"]) == []


def test_lookalike_names_are_not_flagged() -> None:
    # Nystatin is an antifungal, not a statin; 500 mg paracetamol only flags children.
    assert flagged(["Nystatin 500000 IU"], "pregnancy") == set()
    assert flagged(["Paracetamol TW3 500 mg"], "children") == {"paracetamol_500mg"}
    assert flagged(["Hapacol 250 mg", "Paracetamol"], "children") == set()
    for audience in ("pregnancy", "lactation"):
        assert flagged(["Paracetamol TW3 500 mg", "Paracetamol"], audience) == set()


def test_only_the_text_read_off_the_pictures_counts_not_the_web_page() -> None:
    doc = (
        "Sản phẩm: Effer Paralmax Trang: Thuốc Feparac gồm Paracetamol và Ibuprofen"
        " Chữ trên ảnh: Effer-Paralmax Paracetamol 500mg Codein phosphat 10mg"
    )

    assert "Ibuprofen" not in box_text(doc)
    found = flagged(["Effer Paralmax", box_text(doc)], "children")
    assert "codeine" in found and found <= {"codeine", "paracetamol_500mg"}
    assert flagged(["Effer Paralmax", box_text(doc)], "pregnancy") == {"codeine"}
    assert box_text("Sản phẩm: x Trang: y") == "" and box_text(None) == ""
