"""Regression tests for Section 4 safety risks and search bugs."""

from __future__ import annotations

from visualseek_retrieval import condition, type_request
from visualseek_retrieval.cautions import caution_table
from visualseek_retrieval.drug_search import infer_query_filters


def test_audience_cautions_added_with_checked_sources():
    table = caution_table()

    def rules(parts: list[str], audience: str) -> set[str]:
        return {flag["rule"] for flag in table.flags(parts, [audience])}

    assert "paracetamol_500mg" in rules(["Paracetamol TW3 500 mg", "Paracetamol"], "children")
    assert rules(["Hapacol 250 mg", "Paracetamol"], "children") == set()
    assert "indapamide" in rules(["Indapamid DWP 2,5mg", "Indapamide"], "pregnancy")
    assert {"indapamide", "amlodipine"} <= rules(
        ["Natrixam", "Indapamide", "Amlodipin"], "pregnancy"
    )
    # No sourced rule for elderly people: nothing may be flagged for them.
    assert table.flags(["Diclofenac 75", "Aspirin", "Codein", "Indapamide"], ["elderly"]) == []


def test_audience_medicine_redirect_detection():
    assert condition.audience_medicine_query("thuốc cao huyết áp cho bà bầu") == ["pregnancy"]
    assert condition.audience_medicine_query("thuốc hạ sốt cho trẻ em") == ["children"]
    assert condition.audience_medicine_query("thuốc đau khớp cho người già") == ["elderly"]
    assert condition.audience_medicine_query("siro ho cho bé 2 tuổi") == ["children"]
    # Non-medicine queries naming an audience stay on the general search page
    assert condition.audience_medicine_query("bỉm cho bé") == []
    assert condition.audience_medicine_query("sữa cho bà bầu") == []
    assert condition.audience_medicine_query("thuốc trừ sâu") == []


def test_condition_phrases_and_siro():
    assert condition.condition_phrase("sản phẩm có công dụng hạ huyết áp") == "hạ huyết áp"
    assert condition.siro_condition_phrase("siro ho") == "ho"
    assert condition.QUERY_BUCKETS["táo bón"] == "nhuận tràng"


def test_bare_hang_not_treated_as_product_type():
    from visualseek_retrieval.pipeline import RELATION_ACCENTED

    words = ["hàng", "thương", "hiệu", "mobil"]
    req = type_request.extract(words, [(3, 4)], [], accented=True, relation=RELATION_ACCENTED)
    assert req.include == []

    # Multi-word product types containing "hàng" stay intact
    words2 = ["xe", "nâng", "hàng", "toyota"]
    req2 = type_request.extract(words2, [(3, 4)], [], accented=True, relation=None)
    assert req2.include == [("xe", "nâng", "hàng")]


def test_infer_drug_query_filters():
    g1, f1, p1, pure1 = infer_query_filters("thuốc đông y dạng siro")
    assert g1 == ["traditional"]
    assert f1 == ["oral_liquid"]
    assert pure1 is True
    assert p1 is not None and p1({"form_factor": "siro", "name": "Bổ thận thủy"})

    g2, f2, p2, pure2 = infer_query_filters("thuốc bột pha hỗn dịch uống")
    assert f2 == ["powder", "oral_liquid"]
    assert pure2 is True
    assert p2 is not None
    assert p2({"category": "drug.oral", "form_factor": "bột pha hỗn dịch uống"})
    assert not p2({"category": "drug.injection", "form_factor": "thuốc bột pha tiêm"})
