"""Drug queries by condition: "thuốc đau dạ dày", "thuốc trị cao huyết áp".

The words after "thuốc" name a complaint; the graph's TREATS purposes say which drugs are
labelled for it. This module only finds the purpose nodes; the pipeline keeps the drugs among
their products. It is deliberately strict: when in doubt it returns nothing and the query is
answered by content search.
"""

from __future__ import annotations

import re

from visualseek_retrieval.enrichment import PURPOSE_RULES, purpose_buckets
from visualseek_retrieval.text import normalize, surface

# "thuốc" that is not a medicine for people, so human drugs must not answer it.
NOT_HUMAN_MEDICINE = (
    "thuốc lá", "thuốc lào", "thuốc nổ", "thuốc súng", "thuốc phóng", "thuốc trừ",
    "thuốc diệt", "thuốc nhuộm", "thuốc bảo vệ thực vật", "thuốc tẩy rửa", "thuốc thử",
    "thú y", "cho chó", "cho mèo", "cho lợn", "cho heo", "cho gà", "cho vịt", "cho bò",
    "cho cá", "cho tôm", "cho cây", "cho lúa", "cho hoa",
)  # fmt: skip
# Who the medicine is for. The graph does not know which drugs these people may take
# (a cough syrup with codeine is not for a child), so such a query is never filtered by
# complaint: a list headed by the complaint would look like an answer for them.
AUDIENCE = (
    "trẻ", "em bé", "bé", "sơ sinh", "bà bầu", "mẹ bầu", "mang thai", "có thai", "thai kỳ",
    "cho con bú", "người già", "người cao tuổi", "người lớn",
)  # fmt: skip
# The people a drug page must warn about, and the words that name them: accented, and the
# unmistakable ones typed without accents. Wider than AUDIENCE on purpose: a warning too many
# costs little, a missed one lets a list pass for advice. "người lớn" needs no warning.
AUDIENCE_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("children", ("trẻ", "em bé", "bé", "sơ sinh", "tre em", "em be", "so sinh")),
    (
        "pregnancy",
        (
            "bà bầu", "mẹ bầu", "đang bầu", "có bầu", "mang bầu", "mang thai", "có thai",
            "thai kỳ", "ba bau", "me bau", "co thai", "thai ky",
        ),
    ),
    ("lactation", ("cho con bú", "cho bú", "cho con bu")),
    ("elderly", ("người già", "người cao tuổi", "nguoi gia", "nguoi cao tuoi")),
)  # fmt: skip
# "Trẻ" that is about looks and "bé" that means small name nobody.
NOT_AUDIENCE = ("trẻ hóa", "trẻ hoá", "tươi trẻ", "trẻ trung", "trẻ đẹp", "nhỏ bé")
AGE = re.compile(r"\b(\d{1,3}) (tháng |thang )?(?:tuổi|tuoi)\b")
CHILD_BELOW, ELDERLY_FROM = 16, 60
# The words around an audience that leave with it (strip_audience).
AUDIENCE_LEAD = r"(?:(?:dành cho|cho|khi|lúc|đang|với|ở|của|người|phụ nữ|mẹ|bà|con|bé|em|trẻ) )*"
AGE_WORDS = r"(?:(?:dưới|trên|từ) )?\d{1,3} (?:(?:tháng|thang) )?(?:tuổi|tuoi)"
AUDIENCE_TAIL = rf"(?: (?:em|nhỏ|sơ sinh|gái|trai))*(?: {AGE_WORDS})?"
# A dosage form asked for ("dạng viên", "bôi", "siro"). The purposes say nothing about forms,
# so filtering by the complaint would drop that half of the query.
FORMS = (
    "dạng", "viên", "siro", "si rô", "tiêm", "truyền", "bôi", "gel", "kem", "xịt", "dán",
    "nhỏ", "gói", "bột", "ngậm", "đặt",
)  # fmt: skip
# Names of the shared buckets ("giảm đau hạ sốt"). A bucket holds more than any phrase inside
# its name, so it counts as an exact purpose only when the query says the whole name.
BUCKET_NAMES = frozenset(surface(name) for name, _ in PURPOSE_RULES)
# Buckets a complaint also reaches although its words alone put no product there: whoever asks
# for a painkiller is served by the pain-and-fever drugs, while a drug that only eases pain
# must not be filed under a name that says it lowers fever. Regional/colloquial synonyms
# ("đau bao tử" -> "dạ dày", "máu nhiễm mỡ" -> "hạ mỡ máu") also bridge here at query time.
QUERY_BUCKETS = {
    "giảm đau": "giảm đau hạ sốt",
    "đau bao tử": "dạ dày",
    "viêm bao tử": "dạ dày",
    "loét bao tử": "dạ dày",
    "bao tử": "dạ dày",
    "viêm dạ dày": "dạ dày",
    "trào ngược": "dạ dày",
    "ợ chua": "dạ dày",
    "máu nhiễm mỡ": "hạ mỡ máu",
    "mỡ trong máu": "hạ mỡ máu",
    "huyết áp cao": "hạ huyết áp",
    "ổn định huyết áp": "hạ huyết áp",
    "huyết áp": "hạ huyết áp",
    "đường huyết cao": "tiểu đường",
    "ổn định đường huyết": "tiểu đường",
    "khó ngủ": "an thần",
    "đau nhức xương khớp": "xương khớp",
    "đau khớp": "xương khớp",
    "thoái hóa cột sống": "xương khớp",
    "suy giảm trí nhớ": "bổ não",
    "thiểu năng tuần hoàn não": "bổ não",
    "nóng gan": "bổ gan",
    "men gan cao": "bổ gan",
    "gan nhiễm mỡ": "bổ gan",
    "nổi mề đay": "dị ứng",
    "ngứa dị ứng": "dị ứng",
    "đau họng": "viêm họng",
    "rát họng": "viêm họng",
    "sổ mũi": "cảm cúm",
    "nghẹt mũi": "cảm cúm",
    "táo bón": "nhuận tràng",
}
# Words between "thuốc" and the complaint. Stripped one at a time, and only while the phrase
# still does not match, so "giảm đau" stays whole.
LEADING_WORDS = (
    "có công dụng", "công dụng", "có tác dụng", "tác dụng", "có chỉ định", "chỉ định",
    "dùng để điều trị", "dùng để trị", "dùng để chữa",
    "đặc trị", "điều trị", "chuyên trị", "hỗ trợ", "ngăn ngừa", "làm giảm", "cải thiện",
    "trị", "chữa", "giảm", "chống", "phòng", "ngừa", "dùng", "uống", "dành cho", "cho",
    "ở", "người", "bị", "mắc", "bệnh", "chứng", "hội chứng", "triệu chứng", "cơn",
    "khi", "để", "giúp",
)  # fmt: skip
TRAILING_WORDS = (
    "loại nào", "nào", "gì", "tốt nhất", "nhanh nhất", "tốt", "nhanh", "hiệu quả",
    "an toàn", "hiện nay", "không", "vậy", "ạ", "nhỉ",
)  # fmt: skip
# Purpose buckets that name a dosage form, not a complaint: filtering by them would drop every
# product of that form whose label happens not to say it.
FORM_BUCKETS = frozenset({"nhỏ mắt"})
# A one-word complaint this short or vague matches too much to act on.
TOO_VAGUE = frozenset({"đau", "viêm", "bệnh", "trị", "chữa", "uống", "bổ", "mới", "tốt"})


def _strip(phrase: str, words: tuple[str, ...], leading: bool) -> str | None:
    """``phrase`` without the first of ``words`` it starts (or ends) with; None if none does."""
    for word in sorted(words, key=len, reverse=True):
        if leading and (phrase == word or phrase.startswith(word + " ")):
            return phrase[len(word) :].strip()
        if not leading and phrase.endswith(" " + word):
            return phrase[: -len(word)].strip()
    return None


def audiences(query: str) -> list[str]:
    """The groups of people the query asks a medicine for, in AUDIENCE_GROUPS order. The
    catalogue does not record which of its drugs they may take, so the caller must warn."""
    text = surface(query)
    for phrase in NOT_AUDIENCE:
        text = re.sub(rf"\b{re.escape(phrase)}\b", " ", text)
    found = {
        group
        for group, terms in AUDIENCE_GROUPS
        if any(re.search(rf"\b{re.escape(term)}\b", text) for term in terms)
    }
    for number, months in AGE.findall(text):
        if months or int(number) < CHILD_BELOW:
            found.add("children")
        elif int(number) >= ELDERLY_FROM:
            found.add("elderly")
    return [group for group, _ in AUDIENCE_GROUPS if group in found]


def strip_audience(query: str) -> str:
    """``query`` without the words that say who it is for ("cho phụ nữ đang cho con bú",
    "cho bé 3 tuổi"), leaving the complaint; unchanged when it names nobody."""
    if not audiences(query):
        return query
    terms = sorted((t for _, group in AUDIENCE_GROUPS for t in group), key=len, reverse=True)
    named = rf"\b{AUDIENCE_LEAD}(?:{'|'.join(map(re.escape, terms))}){AUDIENCE_TAIL}\b"
    text = re.sub(named, " ", surface(query))
    text = re.sub(rf"\b{AUDIENCE_LEAD}{AGE_WORDS}\b", " ", text)  # "cho con 18 tháng tuổi"
    return " ".join(text.split())


def audience_medicine_query(query: str) -> list[str]:
    """Audiences of a query asking about human medicine ("thuốc ... cho bà bầu/trẻ em/người già").

    Used on the general search page to route sensitive medicine queries to ``/thuoc`` where
    active-ingredient cautions are evaluated and displayed."""
    auds = audiences(query)
    if not auds:
        return []
    text = surface(query)
    if any(re.search(rf"\b{re.escape(term)}\b", text) for term in NOT_HUMAN_MEDICINE):
        return []
    if re.search(r"\b(?:thuốc|dược phẩm|đông dược|siro|si rô)\b", text):
        return auds
    if text == normalize(query) and re.search(r"\b(?:thuoc|duoc pham|dong duoc|siro)\b", text):
        return auds
    return []


def condition_phrase(query: str) -> str | None:
    """What follows "thuốc" (or an explicit purpose cue) in a query about medicine for people,
    else None. None too when the query says who it is for or which dosage form it wants.

    Only accented queries are read: without accents "thuoc" is also "thuộc", and complaints
    such as "ho" cannot be told apart from other words.
    """
    text = surface(query)
    excluded = (*NOT_HUMAN_MEDICINE, *AUDIENCE, *FORMS)
    if audiences(query) or any(re.search(rf"\b{re.escape(term)}\b", text) for term in excluded):
        return None
    found = re.search(
        r"\b(?:thuốc|dược phẩm|đông dược|"
        r"(?:sản phẩm|mặt hàng|loại thuốc)\s+(?:có\s+(?:công dụng|tác dụng|chỉ định)|"
        r"dùng\s+để\s+(?:điều trị|trị|chữa)|điều trị|hỗ trợ\s+điều trị))\b(.*)$",
        text,
    )
    if not found:
        return None
    phrase = found.group(1).strip()
    while (shorter := _strip(phrase, TRAILING_WORDS, leading=False)) is not None:
        phrase = shorter
    return phrase or None


def siro_condition_phrase(query: str) -> str | None:
    """Complaint of a syrup query ("siro ho", "siro trị cảm cúm"); None otherwise."""
    text = surface(query)
    other_forms = tuple(f for f in FORMS if f not in ("siro", "si rô"))
    excluded = (*NOT_HUMAN_MEDICINE, *AUDIENCE, *other_forms)
    if audiences(query) or any(re.search(rf"\b{re.escape(term)}\b", text) for term in excluded):
        return None
    found = re.match(r"^(?:tìm\s+|mua\s+|các\s+|loại\s+)?(?:thuốc\s+)?(?:siro|si rô)\s+(.+)$", text)
    if not found:
        return None
    phrase = found.group(1).strip()
    while (shorter := _strip(phrase, TRAILING_WORDS, leading=False)) is not None:
        phrase = shorter
    return phrase or None


def match_purposes(phrase: str, purposes: dict[str, str]) -> list[list[str]]:
    """Purpose node ids of a complaint, narrowest first. ``purposes``: node id -> label.

    The first set holds the nodes whose label is the complaint or contains it as whole words
    ("ho" -> "chữa ho"). The last one adds its shared bucket ("trào ngược dạ dày" ->
    "dạ dày"), which is wider ("mất ngủ" -> "an thần" also holds antidepressants): the caller
    uses it only when the first has too few products. A shorter label found inside the
    complaint never matches on its own: "đau" in "đau dạ dày" must not bring in the
    painkillers. A phrase that names a dosage form matches nothing.
    """
    variants: list[str] = []
    while phrase:
        variants.append(phrase)
        phrase = _strip(phrase, LEADING_WORDS, leading=True)
    if any(variant in FORM_BUCKETS for variant in variants):
        return []

    def bucket_of(variant: str) -> set[str]:
        names = [*purpose_buckets([variant]), *filter(None, [QUERY_BUCKETS.get(variant)])]
        wanted = {surface(bucket) for bucket in names} - FORM_BUCKETS
        return {n for n, label in purposes.items() if surface(label) in wanted}

    # The complaint without its leading verbs first: "trị ho" and "chống dị ứng" must find
    # what "ho" and "dị ứng" find. A verb is kept when what is left is too vague ("giảm đau").
    wider: set[str] = set()
    for variant in variants:
        wider |= bucket_of(variant)
    for variant in reversed(variants):
        if variant in TOO_VAGUE or len(normalize(variant)) < 2:
            continue
        whole = re.compile(rf"(?<!\w){re.escape(variant)}(?!\w)")
        exact = {
            n
            for n, label in purposes.items()
            if (name := surface(label)) == variant
            or (
                name not in BUCKET_NAMES
                and whole.search(name)
                # "thuốc dạ dày" must not bring in the drugs for stomach cancer.
                and ("ung thư" not in name or "ung thư" in variant)
            )
        }
        if exact:
            if wider <= exact:
                return [sorted(exact)]
            return [sorted(exact), sorted(exact | wider)]
    return [sorted(wider)] if wider else []
