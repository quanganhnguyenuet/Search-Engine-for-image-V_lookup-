import dataclasses

import numpy as np

from visualseek_retrieval.condition import (
    audiences,
    condition_phrase,
    match_purposes,
    strip_audience,
)
from visualseek_retrieval.pipeline import SearchPipeline, Settings

PURPOSES = {
    "p:stomach": "dạ dày",
    "p:stomach-pain": "đau dạ dày",
    "p:pain": "giảm đau hạ sốt",
    "p:ache": "đau",
    "p:sleep": "mất ngủ",
    "p:calm": "an thần",
    "p:cough": "chữa ho",
    "p:phlegm": "ho long đờm",
    "p:eye": "nhỏ mắt",
}


def test_only_medicine_for_people_has_a_condition() -> None:
    assert condition_phrase("thuốc đau dạ dày") == "đau dạ dày"
    assert condition_phrase("thuốc ho loại nào tốt") == "ho"
    for query in ("thuốc lá điện tử", "thuốc trừ sâu", "thuốc tẩy giun cho chó", "tủ gỗ"):
        assert condition_phrase(query) is None
    # Without accents "thuoc" is also "thuộc": such a query is left to content search.
    assert condition_phrase("thuoc dau da day") is None


def test_a_query_that_says_who_the_medicine_is_for_is_not_filtered() -> None:
    for query in (
        "thuốc ho cho trẻ em",
        "thuốc hạ sốt cho bé",
        "thuốc dị ứng cho bà bầu",
        "thuốc táo bón khi mang thai",
        "thuốc mất ngủ cho người già",
    ):
        assert condition_phrase(query) is None


def test_the_people_a_query_asks_for_are_named() -> None:
    cases = {
        "thuốc trị ho cho trẻ em": ["children"],
        "thuốc hạ sốt cho bé 3 tuổi": ["children"],
        "siro cho con 18 tháng tuổi": ["children"],
        "thuốc cho người 72 tuổi": ["elderly"],
        "thuốc dị ứng cho bà bầu": ["pregnancy"],
        "đang bầu uống thuốc cảm được không": ["pregnancy"],
        "thuốc cho phụ nữ đang cho con bú": ["lactation"],
        "thuốc xương khớp cho người cao tuổi": ["elderly"],
        "thuốc cho mẹ bầu và trẻ sơ sinh": ["children", "pregnancy"],
        # Typed without accents, or with only some of them.
        "thuoc ho cho tre em": ["children"],
        "thuốc dị ứng cho ba bau": ["pregnancy"],
    }
    for query, expected in cases.items():
        assert audiences(query) == expected, query


def test_words_that_only_look_like_an_audience_are_not_one() -> None:
    for query in (
        "viên uống trẻ hóa da",
        "kem giúp da tươi trẻ",
        "viên nang nhỏ bé dễ uống",
        "thuốc ho người lớn",
        "thuốc đau dạ dày",
        "Hapacol 650",
        "thuốc bổ cho người 35 tuổi",
    ):
        assert audiences(query) == [], query


def test_any_named_audience_keeps_the_complaint_filter_off() -> None:
    assert condition_phrase("thuốc ho khi đang cho bú") is None
    assert condition_phrase("thuốc ho cho con 18 tháng tuổi") is None


def test_a_query_for_a_dosage_form_is_not_filtered() -> None:
    for query in ("thuốc giảm đau dạng viên", "thuốc ho siro", "thuốc bôi ngoài da"):
        assert condition_phrase(query) is None
    assert condition_phrase("thuốc viêm họng") == "viêm họng"


def test_a_bucket_does_not_count_as_exact_for_part_of_its_name() -> None:
    purposes = {"p:fever": "hạ sốt", "p:pain-fever": "giảm đau hạ sốt"}

    assert match_purposes("hạ sốt", purposes)[0] == ["p:fever"]
    assert match_purposes("giảm đau hạ sốt", purposes)[0] == ["p:pain-fever"]


def test_a_shorter_label_inside_the_complaint_does_not_match() -> None:
    tiers = match_purposes("đau dạ dày", PURPOSES)

    assert tiers == [["p:stomach-pain"], ["p:stomach", "p:stomach-pain"]]
    assert all("p:ache" not in tier and "p:pain" not in tier for tier in tiers)


def test_a_cancer_of_an_organ_does_not_answer_a_complaint_of_it() -> None:
    purposes = {"p:stomach": "dạ dày", "p:cancer": "ung thư dạ dày"}

    assert match_purposes("dạ dày", purposes) == [["p:stomach"]]
    assert match_purposes("ung thư dạ dày", purposes)[0] == ["p:cancer"]


def test_the_wider_bucket_comes_after_the_exact_purpose() -> None:
    assert match_purposes("mất ngủ", PURPOSES)[0] == ["p:sleep"]
    assert match_purposes("mất ngủ", PURPOSES)[-1] == ["p:calm", "p:sleep"]
    assert match_purposes("ho", PURPOSES)[0] == ["p:cough"]  # "ho long đờm" names a bucket


def test_leading_verbs_do_not_change_what_is_found() -> None:
    for phrase in ("trị mất ngủ", "chữa mất ngủ", "hỗ trợ điều trị mất ngủ"):
        assert match_purposes(phrase, PURPOSES) == match_purposes("mất ngủ", PURPOSES)
    assert match_purposes("trị ho", PURPOSES)[0] == match_purposes("ho", PURPOSES)[0]
    # "đau" alone is too vague, so the verb stays and the painkillers are found.
    assert match_purposes("giảm đau", PURPOSES)[0] == ["p:pain"]


def test_asking_for_a_painkiller_reaches_the_pain_and_fever_drugs() -> None:
    purposes = {"p:pain": "giảm đau", "p:pain-fever": "giảm đau hạ sốt"}

    assert match_purposes("giảm đau", purposes) == [["p:pain"], ["p:pain", "p:pain-fever"]]


def test_dosage_forms_and_vague_words_match_nothing() -> None:
    for phrase in ("nhỏ mắt", "đau", "bổ", "dạng viên", "màu xanh"):
        assert match_purposes(phrase, PURPOSES) == []


DRUGS = ["famo", "nexi", "omic"]
GRAPH = {
    "fingerprint": "g",
    "brands": [],
    "edges": [],
    "entities": [
        {
            "id": i,
            "name": n,
            "core": n,
            "aliases": [n.lower()],
            "brand_id": None,
            "asset_count": 1,
        }
        for i, n in [
            ("famo", "Famotidin"),
            ("nexi", "Nexium"),
            ("omic", "Omicap"),
            ("syrup", "Bổ phế"),
            ("soap", "Xà phòng"),
        ]
    ],
}


def categories(stomach: list[str]) -> dict:
    labels = {
        e["id"]: {
            "category": "drug.oral",
            "category_l1": "drug",
            "name": e["name"],
            "product_type": "Thuốc",
        }
        for e in GRAPH["entities"]
    }
    labels["soap"] = {
        "category": "beauty.skincare",
        "category_l1": "beauty",
        "name": "Xà phòng",
        "product_type": "Xà phòng",
    }
    return {
        "category_names": {"drug.oral": "Tân dược dạng uống"},
        "entities": labels,
        "purposes": {"purpose:da-day": "dạ dày"},
        "edges": [{"src": s, "rel": "TREATS", "dst": "purpose:da-day"} for s in stomach],
    }


def plan(query: str, stomach: list[str], veterinary: str | None = None, **settings):
    labels = categories(stomach)
    if veterinary:
        labels["entities"][veterinary]["category"] = "drug.veterinary"
    pipeline = SearchPipeline(
        GRAPH,
        np.eye(5, 4, dtype=np.float32),
        encoder=None,
        client=None,
        categories=labels,
        settings=Settings(**settings),
    )
    return pipeline.plan(query, pipeline.spotter.spot(query, None))


def test_drugs_labelled_with_the_complaint_become_the_targets() -> None:
    result = plan("thuốc đau dạ dày", [*DRUGS, "soap"])

    # The soap carries the same purpose but is not a medicine.
    assert sorted(result.hops) == sorted(DRUGS)
    assert (result.relation_name, result.value_ids) == ("TREATS", ["purpose:da-day"])


def test_too_few_drugs_or_the_switch_off_leave_content_search() -> None:
    assert plan("thuốc đau dạ dày", DRUGS[:2]).hops == []
    assert plan("thuốc đau dạ dày", DRUGS, condition_search=False).hops == []
    assert plan("thuốc đau dạ dày và thuốc ho", DRUGS).hops == []


def test_veterinary_drugs_never_answer_a_complaint() -> None:
    result = plan("thuốc đau dạ dày", [*DRUGS, "syrup"], veterinary="syrup")

    assert sorted(result.hops) == sorted(DRUGS)


def test_the_audience_can_be_taken_out_of_a_query() -> None:
    cases = {
        "thuốc hạ sốt cho trẻ em": "thuốc hạ sốt",
        "thuốc trị ho cho bé 3 tuổi": "thuốc trị ho",
        "thuốc dị ứng cho bà bầu": "thuốc dị ứng",
        "thuốc táo bón khi mang thai": "thuốc táo bón",
        "thuốc dị ứng cho phụ nữ đang cho con bú": "thuốc dị ứng",
        "thuốc ho cho con 18 tháng tuổi": "thuốc ho",
        "thuốc tiêu chảy cho trẻ sơ sinh": "thuốc tiêu chảy",
        "thuốc mất ngủ cho người cao tuổi": "thuốc mất ngủ",
        "thuốc cảm cho trẻ nhỏ dưới 6 tuổi": "thuốc cảm",
        "thuốc cho bà bầu": "thuốc",
        # Nobody named: left as typed.
        "viên uống trẻ hóa da": "viên uống trẻ hóa da",
        "thuốc đau dạ dày": "thuốc đau dạ dày",
    }
    for query, expected in cases.items():
        assert strip_audience(query) == expected, query


def scoped_plan(query: str, stomach: list[str]):
    pipeline = SearchPipeline(
        GRAPH,
        np.eye(5, 4, dtype=np.float32),
        encoder=None,
        client=None,
        categories=categories(stomach),
    )
    return pipeline.plan(query, pipeline.spotter.spot(query, None), frozenset(stomach))


def test_a_section_search_for_an_audience_still_finds_the_complaint() -> None:
    # The drug section shows which drugs are not for these people, so it can search by
    # the complaint; the general search shows no such thing and stays unfiltered.
    result = scoped_plan("thuốc đau dạ dày cho trẻ em", DRUGS)

    assert sorted(result.hops) == sorted(DRUGS)
    assert result.relation_name == "TREATS" and result.relation_cue == "đau dạ dày"
    assert plan("thuốc đau dạ dày cho trẻ em", DRUGS).hops == []
    # With no complaint besides the audience there is nothing to search by.
    assert scoped_plan("thuốc cho bà bầu", DRUGS).hops == []


def test_the_complaint_lifts_the_gate_the_audience_words_closed() -> None:
    pipeline = SearchPipeline(
        GRAPH,
        np.eye(5, 4, dtype=np.float32),
        encoder=None,
        client=None,
        categories=categories(DRUGS),
    )

    def gated(query: str, scope: frozenset[str] | None):
        # The whole sentence is close to no product: the out-of-scope gate fires.
        spotting = dataclasses.replace(
            pipeline.spotter.spot(query, None), dense_top=[("famo", 0.0), ("nexi", 0.0)]
        )
        return pipeline.plan(query, spotting, scope)

    result = gated("thuốc đau dạ dày cho bà bầu", frozenset(DRUGS))
    assert sorted(result.hops) == sorted(DRUGS) and not result.out_of_scope
    # No complaint the catalogue knows, or no drug section: the gate holds.
    assert gated("thuốc chóng mặt cho bà bầu", frozenset(DRUGS)).out_of_scope
    assert gated("thuốc đau dạ dày cho bà bầu", None).out_of_scope
    assert gated("thuốc đau dạ dày", frozenset(DRUGS)).out_of_scope


def test_regional_complaint_synonyms_and_condition_exclusions() -> None:
    # Southern/colloquial synonyms ("đau bao tử" -> "dạ dày") with leading treatment verbs.
    assert sorted(plan("thuốc trị đau bao tử", DRUGS).hops) == sorted(DRUGS)
    assert sorted(plan("dược phẩm điều trị trào ngược", DRUGS).hops) == sorted(DRUGS)

    # Condition hop combined with exclusion ("khác ngoài X", "ngoài X ra còn ...").
    excluded = plan("thuốc đau dạ dày khác ngoài Famotidin", DRUGS)
    assert excluded.relation_name == "TREATS"
    assert excluded.anchors == ["famo"]
    assert sorted(excluded.hops) == ["nexi", "omic"]

    flipped = plan("ngoài Nexium ra còn thuốc đau dạ dày nào khác", DRUGS)
    assert flipped.relation_name == "TREATS"
    assert flipped.anchors == ["nexi"]
    assert sorted(flipped.hops) == ["famo", "omic"]
