import pytest

from visualseek_retrieval.drugs import FORM_LABELS, GROUP_LABELS, drug_group, form_group


@pytest.mark.parametrize(
    ("form", "group"),
    [
        ("viên nén bao phim", "tablet"),
        ("viên ngậm", "tablet"),
        ("viên nén sủi bọt", "tablet"),
        ("viên hoàn", "tablet"),
        ("siro", "oral_liquid"),
        ("cao lỏng", "oral_liquid"),
        ("hỗn dịch uống", "oral_liquid"),
        ("bột", "powder"),
        ("bột pha hỗn dịch uống", "powder"),
        ("thuốc bột pha tiêm", "injection"),
        ("hỗn dịch tiêm truyền", "injection"),
        ("dịch truyền", "injection"),
        ("hỗn dịch nhỏ mắt", "eye_nose"),
        ("dạng xịt", "spray"),
        ("kem bôi", "topical"),
        ("cao dán", "topical"),
        ("dung dịch dùng ngoài", "topical"),
        # The route is not said, so it is not guessed.
        ("dung dịch", "other"),
        ("hỗn dịch", "other"),
        ("cao mềm", "other"),
        ("kẹo dẻo", "other"),
    ],
)
def test_dosage_forms_fall_into_filter_groups(form: str, group: str) -> None:
    assert form_group(form) == group
    assert group in FORM_LABELS


def test_a_missing_form_stays_unknown() -> None:
    assert form_group(None) is None and form_group("  ") is None


def test_veterinary_products_have_no_group() -> None:
    assert drug_group("drug.injection") == "western"
    assert drug_group("drug.supplement") == "supplement"
    assert drug_group("drug.veterinary") is None
    assert drug_group("tech.phone") is None
    assert set(map(drug_group, ("drug.oral", "drug.traditional", "drug.vaccine_bio"))) <= set(
        GROUP_LABELS
    )
