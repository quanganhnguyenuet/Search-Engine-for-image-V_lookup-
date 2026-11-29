"""Drug groups and dosage-form groups, derived from the labels the catalogue already has.

Nothing here guesses: a product whose category or form is not recognised gets None, and the
caller shows it as unknown. The labels themselves come from a model unless a person checked
them, so a screen built on these groups has to say they are the system's classification.
"""

from __future__ import annotations

import re

from visualseek_retrieval.text import surface

SUPPLEMENT = "drug.supplement"
VETERINARY = "drug.veterinary"

# Taxonomy L2 category -> filter group. Veterinary products have none: they are not offered to
# people looking for medicine.
DRUG_GROUPS = {
    "drug.oral": "western",
    "drug.injection": "western",
    "drug.topical": "western",
    "drug.traditional": "traditional",
    "drug.supplement": "supplement",
    "drug.vaccine_bio": "vaccine",
}
GROUP_LABELS = {
    "western": "Tân dược",
    "traditional": "Đông dược, dược liệu",
    "supplement": "Thực phẩm chức năng",
    "vaccine": "Vắc-xin, sinh phẩm",
}

# Checked in order, on accented words: "bột pha tiêm" is an injection, "bột pha hỗn dịch
# uống" a powder, "hỗn dịch nhỏ mắt" eye drops. A form that does not say how it is taken
# ("dung dịch", "hỗn dịch") stays in "other".
FORM_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("injection", ("tiêm", "truyền")),
    ("eye_nose", ("nhỏ mắt", "tra mắt", "nhỏ mũi")),
    ("spray", ("xịt",)),
    ("topical", ("bôi", "xoa", "dán", "dùng ngoài", "kem", "gel", "thuốc mỡ")),
    ("powder", ("bột", "cốm")),
    (
        "oral_liquid",
        ("siro", "si rô", "dung dịch uống", "hỗn dịch uống", "nhũ dịch uống", "cao lỏng"),
    ),
    ("tablet", ("viên",)),
)
FORM_LABELS = {
    "tablet": "Viên",
    "oral_liquid": "Siro, dung dịch uống",
    "powder": "Bột, cốm",
    "injection": "Tiêm, truyền",
    "topical": "Dùng ngoài",
    "eye_nose": "Nhỏ mắt, mũi",
    "spray": "Xịt",
    "other": "Dạng khác",
}


def drug_group(category: str | None) -> str | None:
    return DRUG_GROUPS.get(category or "")


def form_group(form_factor: str | None) -> str | None:
    """The filter group of a dosage form; None when the product has no form recorded."""
    text = surface(form_factor or "")
    if not text:
        return None
    for group, terms in FORM_RULES:
        if any(re.search(rf"\b{re.escape(term)}\b", text) for term in terms):
            return group
    return "other"
