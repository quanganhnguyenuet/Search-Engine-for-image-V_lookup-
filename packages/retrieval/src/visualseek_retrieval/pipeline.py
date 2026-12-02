"""One search path for every query type: S1 spotting -> S2 brand expansion -> S3 Qdrant.

No router and no LLM at query time. Relation and negation cues are a small rule set; the
graph decides which entities they reach. See PLAN_PRODUCTS_V1.md section 4.4.
"""

from __future__ import annotations

import dataclasses
import itertools
import math
import re
import threading
import time
import unicodedata
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from types import SimpleNamespace

import numpy as np
from qdrant_client.http.exceptions import ApiException

from visualseek_retrieval import condition, connectors, lexical, type_request
from visualseek_retrieval.categories import CategoryIntent, CategoryLexicon, knn_votes
from visualseek_retrieval.drugs import SUPPLEMENT, VETERINARY
from visualseek_retrieval.enrichment import (
    INGREDIENT_SPELLING_ALIASES,
    REL_KIND,
    RelationIndex,
    origin_wording_spans,
    query_material,
    strip_origin_wording,
)
from visualseek_retrieval.entity_review import EntityReview
from visualseek_retrieval.fusion import (
    VisualFusion,
    fuse,
    has_visual_attribute,
    starts_with_visual_attribute,
)
from visualseek_retrieval.qdrant_store import (
    COLLECTION,
    RANK_PAYLOAD,
    EntityBoosts,
    branch_scores,
    build_request,
    point_id,
    restrict_request,
    uncut_request,
)
from visualseek_retrieval.spotting import EntitySpotter, Spotting, query_words
from visualseek_retrieval.text import normalize, surface

# Cues are matched on accented words when the query is accented, else on folded words:
# folded "hang" is also "hàng" (goods), "khac" is also "khắc" (carve), "ngoai" "ngoại".
# "chính hãng" means authentic/genuine, not a brand relation.
RELATION_ACCENTED = re.compile(
    r"\b((?<!chính )hãng|thương hiệu|nhà sản xuất|nhãn hiệu|nhãn hàng|cùng hiệu|"
    r"hiệu đó|hiệu này|công ty sản xuất|nsx|brand)\b"
)
RELATION_FOLDED = re.compile(
    r"\b(thuong hieu|nha san xuat|nhan hieu|nhan hang|cung hang|cung hieu|"
    r"hang san xuat|cong ty san xuat|hang lam|hang cua|hang do|hang nay|hang ay|nsx|brand)\b"
)
# Exclusion cues come from connectors.py ("trừ", "không lấy", "ngoài X ra", but not the
# additive "ngoài ra"); "khác" (other) is the multi-hop cue and stays here, as does the
# folded "tru" the folded rule always accepted.
OTHER_ACCENTED = re.compile(
    r"\b(khác|còn\s+(?:bán|có|làm|sản xuất)\s+(?:những\s+|các\s+|mấy\s+)?"
    r"(?:sản phẩm\s+|mặt hàng\s+|món\s+|đồ\s+|mẫu\s+|loại\s+)?(?:gì|nào))\b"
)
OTHER_FOLDED = re.compile(
    r"\b(khac|tru|con\s+(?:ban|co|lam|san xuat)\s+(?:nhung\s+|cac\s+|may\s+)?"
    r"(?:san pham\s+|mat hang\s+|mon\s+|do\s+|mau\s+|loai\s+)?(?:gi|nao))\b"
)

# Direct value-filter cues for HAS_INGREDIENT ("thuốc chứa paracetamol", "kem chứa vitamin e")
# and FITS ("gạt mưa cho xe Honda BR-V", "phụ tùng dành cho Yamaha Exciter").
INGREDIENT_VALUE_ACCENTED = re.compile(
    r"\b(có hoạt chất|hoạt chất|có dược chất|dược chất|có thành phần|thành phần chính|"
    r"thành phần|chứa chất|có chứa|chứa|nguyên liệu từ|có nguyên liệu|nguyên liệu|"
    r"làm từ nguyên liệu|chiết xuất từ|chiết xuất)\b"
)
INGREDIENT_VALUE_FOLDED = re.compile(
    r"\b(co hoat chat|hoat chat|co duoc chat|duoc chat|co thanh phan|thanh phan chinh|"
    r"thanh phan|co chua|nguyen lieu tu|co nguyen lieu|nguyen lieu|chiet xuat tu|chiet xuat)\b"
)
# "chứa" also means "holds" ("bình chứa nước", "tủ chứa rượu"). These cues ask for an
# ingredient only after goods that have one, or with nothing but asking words before them.
HOLDING_CUES = frozenset({"chứa", "có chứa", "chứa chất", "co chua"})
INGREDIENT_GOODS = (
    "thuốc|dược phẩm|dược liệu|đông dược|viên|siro|kem|gel|serum|sữa|dầu|mỹ phẩm|thực phẩm|"
    "sản phẩm|món|đồ ăn|thức ăn|đồ uống|thức uống|nước mắm|nước giải khát|nước uống|"
    "nước súc miệng|nước tẩy trang|nước rửa|nước hoa|đặc sản|bánh|kẹo|trà|mứt|cháo|pate|hạt|"
    "dung dịch|xà phòng|mặt nạ|toner|son|dưỡng|vitamin|phân bón"
)
ASKING_WORDS = "tìm|kiếm|mua|cho|tôi|mình|em|cần|muốn|xem|gợi ý|các|những|loại|một"
# Single words in front of what is asked for ("cho tôi xem ảnh vali").
ASKING_PREFIX_ACCENTED = frozenset(
    (ASKING_WORDS.replace("gợi ý", "gợi|ý") + "|ảnh|hình|giúp").split("|")
)
ASKING_PREFIX_FOLDED = frozenset(normalize(word) for word in ASKING_PREFIX_ACCENTED)
# A pack counts only with its goods: "hộp thuốc chứa X", never "hộp chứa X".
PACK_WORDS = "hộp|lọ|chai|tuýp|vỉ|gói"


def _goods_before(fold: bool) -> re.Pattern:
    asking, packs, goods = (
        normalize_alternatives(words) if fold else words
        for words in (ASKING_WORDS, PACK_WORDS, INGREDIENT_GOODS)
    )
    asked = rf"(?:(?:{asking})(?:\s+|$))*"
    return re.compile(rf"^{asked}(?:$|(?:(?:{packs})\s+)?(?:{goods})(?!\w))")


def normalize_alternatives(words: str) -> str:
    return "|".join(normalize(word) for word in words.split("|"))


GOODS_BEFORE_ACCENTED, GOODS_BEFORE_FOLDED = _goods_before(False), _goods_before(True)
NEGATED_ACCENTED = re.compile(r"(?<!\w)(?:không|chẳng|chả|ko)(?:\s+(?:hề|có))?$")
NEGATED_FOLDED = re.compile(r"(?<!\w)(?:khong|chang|ko)(?:\s+(?:he|co))?$")


def ingredient_cue(text: str, accented: bool) -> re.Match | None:
    """The cue of a query asking for goods that carry an ingredient, if it has one.

    None for "không chứa X": answering it with the goods that carry X would be the opposite
    of what was asked, and a missing ingredient label does not prove its absence."""
    cues = INGREDIENT_VALUE_ACCENTED if accented else INGREDIENT_VALUE_FOLDED
    negated = NEGATED_ACCENTED if accented else NEGATED_FOLDED
    goods = GOODS_BEFORE_ACCENTED if accented else GOODS_BEFORE_FOLDED
    for found in cues.finditer(text):
        before = text[: found.start()].strip()
        if negated.search(before):
            return None
        if found.group() in HOLDING_CUES and not goods.match(before):
            continue
        return found
    return None


# "Thuốc không chứa X". "Không có X" counts only when X is read as an ingredient.
WITHOUT_ACCENTED = re.compile(
    r"(?<!\w)(?:không|ko|chẳng|chả)(?:\s+hề)?\s+(?:(?:(?:có\s+)?chứa|(?:có\s+)?"
    r"(?=thành phần|hoạt chất|dược chất))(?:\s+(?:chất|thành phần|hoạt chất|dược chất))?"
    r"|(?P<bare>có))(?!\w)"
)
WITHOUT_FOLDED = re.compile(
    r"(?<!\w)(?:khong|ko|chang)(?:\s+he)?\s+(?:(?:(?:co\s+)?chua|(?:co\s+)?"
    r"(?=thanh phan|hoat chat|duoc chat))(?:\s+(?:chat|thanh phan|hoat chat|duoc chat))?"
    r"|(?P<bare>co))(?!\w)"
)
# A class of substances or an excipient: the catalogue records neither the members of a class
# nor excipients, so no drug can be shown to be free of one.
UNVERIFIABLE = (
    "penicillin|penicilin|cephalosporin|sulfonamid|sulfamid|sulfa|corticoid|corticosteroid|"
    "steroid|nsaid|nsaids|quinolon|macrolid|opioid|opiat|statin|kháng sinh|kháng histamin|"
    "kháng viêm|đường|cồn|ethanol|alcohol|lactose|gluten|paraben|gelatin|aspartam|saccarose|"
    "sucrose|hương liệu|phẩm màu|chất bảo quản|tá dược"
)
MEDICINE_WORDS = "thuốc|dược phẩm|thực phẩm chức năng|đông dược"
# In "không chứa X trị ho", what the drug is for starts at one of these.
PURPOSE_STARTS = "điều trị|trị|chữa|hỗ trợ|giảm|chống|dành cho|dùng cho|cho"
# Words around the substances named that are not one of them (folded).
WITHOUT_FILLER = frozenset("va hoac hay lan ca cung chat hoat thanh phan duoc nao gi a nhe".split())


def _alternatives(words: str, accented: bool) -> re.Pattern:
    return re.compile(rf"(?<!\w)(?:{words if accented else normalize_alternatives(words)})(?!\w)")


FITS_PREP_ACCENTED = re.compile(
    r"\b(dành cho|dùng cho|dùng được cho|thay cho|thay thế cho xe|thay thế cho|"
    r"gắn cho|gắn trên|lắp cho|lắp vừa|lắp trên|tương thích với|tương thích cho|vừa cho|"
    r"cho xe|cho dòng|của xe)\b"
)
FITS_PREP_FOLDED = re.compile(
    r"\b(danh cho|dung cho|dung duoc cho|thay cho|thay the cho xe|thay the cho|"
    r"gan cho|gan tren|lap cho|lap vua|lap tren|tuong thich voi|tuong thich cho|vua cho|"
    r"cho xe|cho dong|cua xe)\b"
)
FITS_PART_PHRASES = (
    "phu tung", "phu kien", "linh kien", "do choi", "bo phan", "loc dau", "loc gio",
    "loc nhot", "gat mua", "ma phanh", "bo thang", "bugi", "dau nhot", "nhot",
    "nuoc lam mat", "ac quy", "lop", "vo xe", "sam", "mam", "piston", "xec mang",
    "bo noi", "day curoa", "rotuyn", "guong", "ca lang", "cum den", "den pha",
    "tay bien", "baga", "op lung", "cu sac", "cap sac", "gia do", "muc in", "hop muc",
)  # fmt: skip
# Part phrases that name the whole family; every other one names a kind of part.
FITS_GENERIC_PHRASES = frozenset({"phu tung", "phu kien", "linh kien", "do choi", "bo phan"})
# What a shopper says about a part without naming its kind (matched on folded words).
SELLING_WORDS = re.compile(
    r"\b(?:chinh hang|gia re|gia tot|chat luong|hang xin|xin|zin|tot nhat|tot|loai)\b"
)
GENERIC_LINE_STOP = frozenset(
    {
        "lite",
        "note",
        "pro",
        "max",
        "plus",
        "mini",
        "ultra",
        "air",
        "super",
        "neo",
        "smart",
        "dual",
        "power",
        "active",
        "classic",
        "standard",
        "premium",
        "genuine",
        "series",
        "new",
        "all",
        "one",
        "set",
        "kit",
        "box",
        "pack",
        "type",
        "model",
    }
)
KIND_TO_REL = {kind: rel for rel, kind in REL_KIND.items()}

# Class nouns that name one or more top-level categories outright; the category lexicon is
# built from product types and does not know them ("đặc sản"), or reads them wrongly
# ("mỹ phẩm", "thực phẩm").
RELATION_SCOPE_WORDS: dict[str, frozenset[str]] = {
    "dac san": frozenset({"food"}),
    "am thuc": frozenset({"food"}),
    "mon an": frozenset({"food"}),
    "banh keo": frozenset({"food"}),
    "nuoc mam": frozenset({"food"}),
    "ca phe": frozenset({"food"}),
    "hai san": frozenset({"food"}),
    "nong san": frozenset({"food", "agri"}),
    "mon": frozenset({"food"}),
    "banh": frozenset({"food"}),
    "keo": frozenset({"food"}),
    "tra": frozenset({"food"}),
    "che": frozenset({"food"}),
    "ruou": frozenset({"food"}),
    "bun": frozenset({"food"}),
    "pho": frozenset({"food"}),
    "nem": frozenset({"food"}),
    "mam": frozenset({"food"}),
    "do an": frozenset({"food"}),
    "thuc an": frozenset({"food"}),
    "do uong": frozenset({"food"}),
    "thuc uong": frozenset({"food"}),
    "thuc pham chuc nang": frozenset({"drug"}),
    "duoc pham": frozenset({"drug"}),
    "duoc lieu": frozenset({"drug"}),
    "dong duoc": frozenset({"drug"}),
    "thuoc": frozenset({"drug"}),
    "my pham": frozenset({"beauty"}),
    "thu cong my nghe": frozenset({"culture"}),
    "do thu cong": frozenset({"culture"}),
    "my nghe": frozenset({"culture"}),
    "gom su": frozenset({"culture", "household"}),
    "gom": frozenset({"culture"}),
    "tranh": frozenset({"culture", "home"}),
    "tuong": frozenset({"culture"}),
    "do tho": frozenset({"culture"}),
    "co vat": frozenset({"culture"}),
    "do co": frozenset({"culture"}),
    "thiet bi y te": frozenset({"medical"}),
    "vat tu y te": frozenset({"medical"}),
    "phu tung": frozenset({"car", "moto", "bike"}),
    "thoi trang": frozenset({"fashion"}),
    "trang suc": frozenset({"fashion"}),
    "do gia dung": frozenset({"household", "home"}),
    "do cong nghe": frozenset({"tech", "phone"}),
}

# Words around a place in a place query that say nothing about the goods ("đặc sản nổi tiếng ở
# Bến Tre", "sản phẩm của Bến Tre").
PLACE_FILLER = frozenset(
    normalize(word)
    for word in ("của", "ở", "tại", "từ", "vùng", "xứ", "đất", "làng", "nghề", "các", "những",
                 "nổi", "tiếng", "truyền", "thống", "sản", "phẩm", "hàng", "đồ", "ngon", "đặc",
                 "trưng", "nào", "gì", "có", "còn")
)  # fmt: skip
# "X xuất xứ ở đâu": what may close a question about origin, and questions that ask it without
# an origin wording. Matched on accented words when the query is accented, else folded.
ORIGIN_ASKS = (
    "ở đâu|từ đâu|đâu|ở nước nào|nước nào|vùng nào|tỉnh nào|miền nào|nơi nào|là gì|là ở đâu|"
    "là nước nào|của nước nào|gì|nào"
)
ORIGIN_QUESTIONS = (
    r"(sản xuất|làm ra|được làm) (ở |tại |từ )?(đâu|nước nào|vùng nào|tỉnh nào|nơi nào)$",
    r"(là )?đặc sản (của |ở )?(đâu|vùng nào|tỉnh nào|miền nào|nơi nào)$",
    r"(là )?(hàng|đồ) của nước nào$",
    r"của nước nào$",
)
ORIGIN_ANSWER_PRODUCTS = 3


def asks_origin(query: str) -> bool:
    """Whether the query asks where something comes from: it opens with an origin wording
    ("nguồn gốc của X"), ends with one ("X xuất xứ"), or ends with a question after one or in
    one of ORIGIN_QUESTIONS. Stating an origin ("X xuất xứ Nhật Bản") asks nothing."""
    text = surface(query)
    folded = text == normalize(query)

    def written(pattern: str) -> str:
        return normalize_pattern(pattern) if folded else pattern

    if any(re.search(r"\b(" + written(p) + ")", text) for p in ORIGIN_QUESTIONS):
        return True
    words = text.split()
    spans = origin_wording_spans(words)
    if not spans:
        return False
    if spans[0][0] == 0 or spans[-1][1] == len(words):
        return True
    tail = " ".join(words[spans[-1][1] :])
    return re.fullmatch(r"(" + written(ORIGIN_ASKS) + ")", tail) is not None


def normalize_pattern(pattern: str) -> str:
    """An accented regex of words folded letter by letter; its operators are ASCII already."""
    return "".join("d" if c == "đ" else unicodedata.normalize("NFD", c)[0] for c in pattern)


# What S1 found in a query that names no product: nothing.
_NO_SPOTTING = SimpleNamespace(matches=[], ambiguous=[])

UNSUPPORTED_CUES: tuple[tuple[str, re.Pattern, re.Pattern], ...] = tuple(
    (relation, re.compile(rf"\b({accented})\b"), re.compile(rf"\b({folded})\b"))
    for relation, accented, folded in (
        (
            "TREATS",
            "cùng bệnh|cùng công dụng|cùng tác dụng|cùng chỉ định|cùng nhóm điều trị|"
            "cùng mục đích|cùng chức năng|điều trị cùng|trị cùng|chữa cùng|chữa bệnh giống|"
            "trị bệnh giống|công dụng giống|tác dụng giống|công dụng tương tự|"
            "tác dụng tương tự|chỉ định giống",
            "cung benh|cung cong dung|cung tac dung|cung chi dinh|cung nhom dieu tri|"
            "cung muc dich|cung chuc nang|dieu tri cung|tri cung|chua cung|chua benh giong|"
            "tri benh giong|cong dung giong|tac dung giong|cong dung tuong tu|"
            "tac dung tuong tu|chi dinh giong",
        ),
        (
            "HAS_INGREDIENT",
            "cùng hoạt chất|cùng thành phần|cùng dược chất|cùng nguyên liệu|chung hoạt chất|"
            "chung thành phần|chung dược chất|chung nguyên liệu|hoạt chất giống|"
            "thành phần giống|chứa cùng hoạt chất|chứa cùng thành phần|biệt dược khác của|"
            "thuốc generic của",
            "cung hoat chat|cung thanh phan|cung duoc chat|cung nguyen lieu|chung hoat chat|"
            "chung thanh phan|chung duoc chat|chung nguyen lieu|hoat chat giong|"
            "thanh phan giong|chua cung hoat chat|chua cung thanh phan|biet duoc khac cua|"
            "thuoc generic cua",
        ),
        (
            "FITS",
            "lắp cùng|lắp cho cùng|lắp chung|dùng chung xe|cùng dòng xe|cùng đời xe|"
            "cùng dòng máy|tương thích với|tương thích cho|lắp được cho|lắp vừa cho|"
            "lắp cho xe|gắn được cho|gắn cho xe",
            "lap cung|lap cho cung|lap chung|dung chung xe|cung dong xe|cung doi xe|"
            "cung dong may|tuong thich voi|tuong thich cho|lap duoc cho|lap vua cho|"
            "lap cho xe|gan duoc cho|gan cho xe",
        ),
        (
            "ORIGIN",
            "cùng vùng|cùng xuất xứ|cùng nguồn gốc|cùng quê|cùng nơi sản xuất|"
            "cùng làng nghề|cùng địa phương|cùng tỉnh|cùng miền|cùng nước sản xuất|"
            "xuất xứ giống|nguồn gốc giống",
            "cung vung|cung xuat xu|cung nguon goc|cung que|cung noi san xuat|"
            "cung lang nghe|cung dia phuong|cung tinh|cung mien|cung nuoc san xuat|"
            "xuat xu giong|nguon goc giong",
        ),
        (
            "IS_A",
            "cùng loại|cùng dòng sản phẩm|cùng kiểu|tương tự như|tương tự với|tương tự|"
            "giống với|thay thế được cho|thay thế cho|dùng thay cho|đổi sang từ",
            "cung loai|cung dong san pham|cung kieu|tuong tu nhu|tuong tu voi|tuong tu|"
            "giong voi|thay the duoc cho|thay the cho|dung thay cho|doi sang tu",
        ),
    )
)


@dataclass
class Settings:
    top_k: int = 10
    depth: int = 100
    dense_seed_min: float = 0.80
    dense_seed_margin: float = 0.03
    # Calibrated on dev no_answer (21) vs 20 in-domain descriptive probes: 0.48 separates them.
    out_of_scope_max: float = 0.48
    # The gate compares the query with whole entity names, which a bare goods word ("vali",
    # "son lì") is far from. A query written as such in a product type or name is in scope.
    scope_by_name: bool = True
    w_seed: float = 1.0
    w_dense_seed: float = 0.3
    w_hop: float = 0.5
    w_anchor: float = 2.0
    min_group_size: int = 2
    # Grouped rankings (brand, hop and multi-part queries) fetch the ranked candidates in one
    # flat query and group them here. Qdrant's query_points_groups re-runs the prefetches per
    # round: 90-130 ms of server time on the on-disk Bizfly collection against 3-8 ms flat.
    # False: the earlier Qdrant-side grouping, kept for A/B runs.
    flat_groups: bool = True
    # B2 category intent. A prior, not a filter: labels are ~98 % accurate. Weight chosen with
    # scripts/evaluate_category.py: eval/category-v1 P@10 0.72 -> 0.81, descriptive-v1 nDCG flat.
    w_category: float = 0.2
    w_tier: float = 0.2
    knn_min_share: float = 0.6
    knn_min_sim: float = 0.45
    lexicon_min_share: float = 0.15
    # A category-filtered dense channel raised category precision but lowered nDCG on the
    # human-judged descriptive set (-0.012): it adds candidates the text channels rank low.
    category_prefetch: bool = False
    segment_categories: bool = True
    graph_prefetch: bool = True  # the "dense theo tập đích" channel; off only for ablations
    # P1: a brand query keeps the brand's products of the type the query asks for.
    type_filter: bool = True
    # Extend a requested type to the categories of the products it names ("túi" -> bags).
    # Off: on hops-v1 it added no correct product to multi_hop and pulled wrong ones into
    # multi_intent ("vợt tennis Yonex" -> shuttlecocks, "bugi Bosch" -> batteries).
    type_expand: bool = False
    # When the query has target entities, fewer than top k images are shown rather than
    # unrelated ones: a brand/relation query shows only its targets, a query naming products
    # fills with images of their categories ("lốp Michelin Pro4 và săm xe đạp").
    fill_related_only: bool = True
    # A query of >= 2 category groups gets one category-filtered dense channel per group.
    group_prefetch: bool = True
    # P6: S4 visual fusion (bge-m3 doc + SigLIP2 img) for descriptive/category queries.
    visual_fusion: bool = True
    # A query naming no colour, material or shape is fused only when at least this share of
    # the image channel's best images is of a category the text channel's first page also
    # holds: SigLIP2 reads many Vietnamese goods words poorly ("máy trạm" gave drilling
    # rigs), and then 90 % of the score came from it. 0: always fuse. Chosen on dev,
    # scripts/tune_text_search.py.
    fusion_agreement: float = 0.9
    # S4 inside a section (``scope``), for queries naming a colour, material or shape. Off:
    # no graded query reaches it (drug-v2 has none), and the weights were tuned unscoped.
    scoped_fusion: bool = False
    # "thuốc đau dạ dày": show the drugs whose TREATS purposes match the complaint. With
    # fewer matching products than this, the query is answered by content search.
    condition_search: bool = True
    condition_min_targets: int = 3
    # A supplement is not a medicine: it is no target of "thuốc <bệnh>" outside its own section.
    # True only to reproduce the earlier behaviour in an evaluation.
    condition_supplements: bool = False


def _part_phrases(words: list[str]) -> list[tuple[str, ...]]:
    """The words of each phrase that names a kind of part, the longest phrase first."""
    folded = [normalize(word) for word in words]
    taken = [False] * len(words)
    runs: list[tuple[str, ...]] = []
    specific = sorted(
        (p.split() for p in FITS_PART_PHRASES if p not in FITS_GENERIC_PHRASES),
        key=len,
        reverse=True,
    )
    for parts in specific:
        for start in range(len(words) - len(parts) + 1):
            span = slice(start, start + len(parts))
            if folded[span] == parts and not any(taken[span]):
                taken[span] = [True] * len(parts)
                runs.append(tuple(words[span]))
    return runs


def _without_selling_words(words: list[str]) -> list[str]:
    folded = " ".join(normalize(word) for word in words)
    dropped: set[int] = set()
    for found in SELLING_WORDS.finditer(folded):
        first = folded[: found.start()].count(" ")
        dropped.update(range(first, first + len(found.group().split())))
    return [word for index, word in enumerate(words) if index not in dropped]


def _substance_pattern(labels: list[str]) -> re.Pattern:
    """Matches any spelling of the substances in text without marks ("acetaminophen" for
    paracetamol, "codeine" for codein)."""
    names = {normalize(label) for label in labels}
    names |= {INGREDIENT_SPELLING_ALIASES[n] for n in names if n in INGREDIENT_SPELLING_ALIASES}
    names |= {a for a, target in INGREDIENT_SPELLING_ALIASES.items() if target in names}
    stems = {n[:-1] if n.endswith("e") and len(n) > 5 else n for n in names}
    return re.compile(r"\b(?:" + "|".join(map(re.escape, sorted(stems))) + r")e?\b")


@dataclass(frozen=True)
class Exclusion:
    """One thing an exclusion names: the products it links to and its type words."""

    text: str
    ids: tuple[str, ...] = ()
    runs: tuple[tuple[str, ...], ...] = ()


def _list_breaks(query: str) -> set[int]:
    """Word positions (``query_words``) where a list comma starts a new item; the comma of a
    decimal ("2,5mg") is none."""
    pieces = re.split(r"[;,](?!\d)", unicodedata.normalize("NFC", query))
    counts = [len(query_words(piece)) for piece in pieces]
    if sum(counts) != len(query_words(query)):
        return set()
    return set(itertools.accumulate(counts[:-1]))


@dataclass
class Plan:
    seeds: list[str] = field(default_factory=list)
    hops: list[str] = field(default_factory=list)
    anchors: list[str] = field(default_factory=list)
    intents: int = 0
    relation: bool = False
    negation: bool = False
    dense_seed: bool = False
    out_of_scope: bool = False
    clarification: list[dict] | None = None
    relation_cue: str | None = None
    relation_name: str | None = None
    # A relation was asked and its value found, but no other entity carries it: answering
    # with content search would return unrelated images, so the search returns none.
    no_target: bool = False
    negation_cue: str | None = None
    unsupported_cues: list[dict] = field(default_factory=list)
    origin_ids: list[str] = field(default_factory=list)
    value_ids: list[str] = field(default_factory=list)
    category: CategoryIntent | None = None
    category_source: str | None = None  # "lexicon" | "knn" | "mixed"
    # One category per query segment ("lốp xe máy, dầu nhớt và vali"): results are shared
    # between them like the entity intents of a multi-intent query.
    category_groups: list[str] = field(default_factory=list)
    category_segments: list[dict] = field(default_factory=list)
    # One entry per brand whose products were looked at for the requested type.
    type_requests: list[dict] = field(default_factory=list)
    # Entities matched by a generic product-type clause in a mixed multi-intent query.
    generic_hits: list[str] = field(default_factory=list)
    # Items of an exclusion that matched no target, so nothing was left out for them.
    unapplied_exclusions: list[str] = field(default_factory=list)
    # "Thuốc không chứa X": {"ingredients": [labels], "verified": bool, "unlisted": int}.
    # Not verified: the condition cannot be checked, and no result is shown. ``unlisted``
    # counts the drugs left out because the catalogue records none of their ingredients.
    without: dict | None = None
    # A part was asked for a vehicle model and none of the parts that fit it is of that kind.
    # The query is then answered by its content alone: the vehicle's and its maker's other
    # products are not what was asked.
    part_not_fitted: bool = False
    # True when every segment of the query names a pure lexicon category with no extra modifiers.
    pure_category: bool = False
    # Set on the general search page when a medicine query names a sensitive audience (/thuoc).
    drug_redirect: dict | None = None


class SearchPipeline:
    def __init__(
        self,
        graph: dict,
        entity_dense: np.ndarray,
        encoder,
        client,
        collection: str = COLLECTION,
        settings: Settings | None = None,
        review: EntityReview | None = None,
        short_aliases: dict[str, list[str]] | None = None,
        suppressed_aliases: dict[str, list[str]] | None = None,
        categories: dict | None = None,
        image_encoder=None,
        fusion: VisualFusion | None = None,
        payloads: dict[str, dict] | None = None,
        category_descriptions: dict[str, str] | None = None,
        asset_texts: dict[str, str] | None = None,
    ) -> None:
        self.graph = graph
        self.settings = settings or Settings()
        self.encoder = encoder
        self.client = client
        self.collection = collection
        self.review = review or EntityReview()
        self.image_encoder = image_encoder
        self.fusion = fusion
        self.payloads = payloads or {}
        self.spotter = EntitySpotter(
            graph, entity_dense, self.review, short_aliases, suppressed_aliases
        )
        # Everything written about each product, for "không chứa": the description of each of
        # its pictures (with the text read off it) and its ingredients as labelled. None
        # without the descriptions: nothing can then be shown to be free of a substance.
        self.product_texts: dict[str, list[str]] | None = None
        if asset_texts is not None:
            self.product_texts = defaultdict(list)
            for asset_id, text in asset_texts.items():
                for entity_id in (self.payloads.get(asset_id) or {}).get("entity_ids") or []:
                    self.product_texts[self.review.canonical(entity_id)].append(text or "")
            for entity_id, info in (categories or {}).get("entities", {}).items():
                self.product_texts[self.review.canonical(entity_id)].extend(
                    info.get("ingredients") or ()
                )
        self.entities = {entity["id"]: entity for entity in graph["entities"]}
        self.short_aliases = short_aliases or {}
        self.brands = {brand["id"]: brand for brand in graph["brands"]}
        self.enrichment = RelationIndex.build(graph, categories, self.review)
        # B2 categories: lexicon cues + the category of every entity-card row for the kNN vote.
        self.category_names: dict[str, str] = {}
        self.lexicon: CategoryLexicon | None = None
        self.entity_category: list[str | None] = []
        if categories:
            self.category_names = categories["category_names"]
            self.lexicon = CategoryLexicon.build(
                categories["entities"], self.category_names, category_descriptions
            )
            self.entity_category = [
                (categories["entities"].get(self.review.canonical(e["id"])) or {}).get("category")
                for e in graph["entities"]
            ]
        # canonical entity id -> category and product_type words, for the type request (P1).
        self.product_types: dict[str, dict] = {}
        for entity_id, info in (categories or {}).get("entities", {}).items():
            words = surface(info.get("product_type") or "").split()
            self.product_types[entity_id] = {
                "category": info.get("category"),
                "form_factor": info.get("form_factor"),
                "accented": tuple(words),
                "folded": tuple(normalize(word) for word in words),
                "name_accented": tuple(surface(info.get("name") or "").split()),
                "name_folded": tuple(normalize(info.get("name") or "").split()),
            }
        # Every product type of the catalogue, per script: is a phrase a product noun?
        self.catalogue_types = {
            key: {p: info[key] for p, info in self.product_types.items()}
            for key in ("accented", "folded")
        }
        # Every run of words of every product type and name, per script.
        self.goods_phrases: dict[bool, set[tuple[str, ...]]] = {True: set(), False: set()}
        for info in self.product_types.values():
            for accented, key in ((True, "accented"), (False, "folded")):
                for words in (info[key], info["name_" + key]):
                    self.goods_phrases[accented].update(
                        words[start:end]
                        for start in range(len(words))
                        for end in range(start + 1, len(words) + 1)
                    )
        self._corpus_bigrams: set[tuple[str, str]] | None = None
        if asset_texts is not None:
            bigrams: set[tuple[str, str]] = {
                pair for pair in self.goods_phrases[False] if len(pair) == 2
            }
            for raw_text in asset_texts.values():
                if raw_text:
                    bigrams.update(itertools.pairwise(normalize(raw_text).split()))
            self._corpus_bigrams = bigrams
        self._head_nouns: dict[tuple[tuple[str, ...], bool], bool] = {}
        self._head_nouns_lock = threading.Lock()
        self.by_brand: dict[str, list[str]] = defaultdict(list)
        self.brand_edges: dict[tuple[str, str], dict] = {}
        for edge in graph["edges"]:
            if edge["rel"] == "MADE_BY":
                self.by_brand[edge["dst"]].append(edge["src"])
                self.brand_edges[edge["src"], edge["dst"]] = edge
        # Product lines ("Redmi" under Xiaomi, "Ultegra" under Shimano, "Soundcore" under Anker)
        # that appear after stripping leading product-type and brand words on >= 2 canonical
        # entities of one brand.
        type_words = {word for info in self.product_types.values() for word in info["folded"]}
        brand_words = {
            brand["id"]: {
                word
                for name in (brand["name"], *brand.get("aliases", ()))
                for word in normalize(name).split()
            }
            for brand in graph["brands"]
        }
        all_brand_words = {word for words in brand_words.values() for word in words}
        line_brands: dict[str, set[str]] = defaultdict(set)
        line_entities: dict[tuple[str, str], set[str]] = defaultdict(set)
        for entity in graph["entities"]:
            bid = entity.get("brand_id")
            canon_id = self.review.canonical(entity["id"])
            core_words = normalize(entity.get("core") or entity.get("name") or "").split()
            if not (bid and core_words):
                continue
            ptype_words = set((self.product_types.get(canon_id) or {}).get("folded") or ())
            own_brand_words = brand_words.get(bid, set())
            pos = 0
            while pos < len(core_words) and (
                core_words[pos] in own_brand_words
                or core_words[pos] in ptype_words
                or core_words[pos] in type_request.FILLER_FOLDED
            ):
                pos += 1
            if pos < len(core_words):
                first = core_words[pos]
                if (
                    len(first) >= 3
                    and first.isascii()
                    and any(c.isalpha() for c in first)
                    and not first.isdigit()
                    and first not in GENERIC_LINE_STOP
                    and first not in type_request.FILLER_FOLDED
                    and first not in type_words
                    and first not in all_brand_words
                ):
                    line_brands[first].add(bid)
                    line_entities[first, bid].add(canon_id)
        self.product_lines: dict[str, str] = {
            word: next(iter(bids))
            for word, bids in line_brands.items()
            if len(bids) == 1 and len(line_entities[word, next(iter(bids))]) >= 2
        }

    def _exclusion_items(
        self, words: list[str], accented: bool, breaks: frozenset[int] | set[int] = frozenset()
    ) -> list[Exclusion]:
        """The things an exclusion names, one by one: the words of the clause cut at "và",
        "hoặc" and at ``breaks`` (list commas). Read as one piece, the words before a spotted
        name pass for its description ("vali" in "vali Roncato Box") and would be lost."""
        if not words:
            return []
        whole = self.spotter.spot(" ".join(words), None)
        names = [(m.start, m.end) for m in [*whole.matches, *whole.ambiguous]]
        joiners = {"và", "hoặc", "lẫn"} if accented else {"va", "hoac", "lan"}
        pieces: list[list[str]] = [[]]
        for index, word in enumerate(words):
            if index in breaks and not any(a < index < b for a, b in names):
                pieces.append([])
            key = word if accented else normalize(word)
            if key in joiners and not any(a <= index < b for a, b in names):
                pieces.append([])
                continue
            pieces[-1].append(word)
        items: list[Exclusion] = []
        for piece in filter(None, pieces):
            text = " ".join(piece)
            spotted = self.spotter.spot(text, None)
            ids = [self.review.canonical(e) for e in spotted.entities]
            request = type_request.extract(
                piece,
                [(m.start, m.end) for m in spotted.matches],
                [(m.start, m.end) for m in spotted.matches if m.kind == "entity"],
                accented,
            )
            if ids or request.include or self.enrichment.resolve_origins_from_query(text):
                items.append(Exclusion(text, tuple(dict.fromkeys(ids)), tuple(request.include)))
        return items

    def _split_exclusion_clause(
        self,
        query: str,
        spotting: Spotting,
        ignored_brands: set[str] | None = None,
    ) -> tuple[str, list[Exclusion], bool] | None:
        """Split a value-filter query with negation ('đặc sản Bến Tre ngoài Kẹo gừng',
        'thuốc đau dạ dày khác ngoài Famotidin') into (positive_text, exclusions, accented),
        or None when spotted matches sit outside the exclusion."""
        words = query_words(query)
        if not words:
            return None
        ignored = ignored_brands or set()
        relevant_matches = [
            m for m in spotting.matches if not (m.kind == "brand" and set(m.ids) <= ignored)
        ]
        accented = surface(query) != normalize(query)
        keys = words if accented else [normalize(w) for w in words]
        text = " ".join(keys)
        cue = connectors.has_negation(text)
        if cue is None:
            pos_words = [w for w in words if normalize(w) != "khac"]
            if relevant_matches:
                return None
            return " ".join(pos_words), [], accented
        cue_start = text[: cue.start].count(" ")
        begin = text[: cue.end].count(" ") + 1
        end = len(keys)
        if cue.kind == "besides":
            end = next(
                (
                    i
                    for i in range(begin, len(keys))
                    if normalize(keys[i]) in type_request.EXCLUSION_END
                ),
                len(keys),
            )
        consume_end = end
        while (
            consume_end < len(keys) and normalize(keys[consume_end]) in type_request.EXCLUSION_END
        ):
            consume_end += 1
        if not all(cue_start <= m.start and m.end <= consume_end for m in relevant_matches):
            return None
        breaks = {at - begin for at in _list_breaks(query) if begin < at < end}
        exclusions = self._exclusion_items(words[begin:end], accented, breaks)
        pos_words = [
            words[i]
            for i in range(len(words))
            if not (cue_start <= i < consume_end) and normalize(words[i]) != "khac"
        ]
        return " ".join(pos_words), exclusions, accented

    def _named_exclusions(self, query: str, relation_cue: str) -> tuple[list[Exclusion], bool]:
        """(what the query's exclusion names, accented), read up to the relation cue when the
        cue comes after it ("trừ X thì thuốc nào cùng bệnh với Y")."""
        words = query_words(query)
        accented = surface(query) != normalize(query)
        keys = words if accented else [normalize(w) for w in words]
        text = " ".join(keys)
        cue = connectors.has_negation(text)
        if cue is None:
            return [], accented
        begin = text[: cue.end].count(" ") + 1
        end = len(keys)
        if cue.kind == "besides":
            end = next(
                (
                    i
                    for i in range(begin, len(keys))
                    if normalize(keys[i]) in type_request.EXCLUSION_END
                ),
                len(keys),
            )
        folded = " ".join(normalize(w) for w in keys[begin:end])
        at = folded.find(normalize(relation_cue))
        if at >= 0:
            end = begin + folded[:at].count(" ")
        breaks = {b - begin for b in _list_breaks(query) if begin < b < end}
        return self._exclusion_items(words[begin:end], accented, breaks), accented

    def _matching_products(
        self, targets: list[str], run: tuple[str, ...], accented: bool, names: bool
    ) -> set[str]:
        """Targets whose product type (or, with ``names``, else whose name) holds the phrase.
        One shared word of a longer phrase is not a match: "thuốc tiêm" is not every "thuốc"."""
        key = "accented" if accented else "folded"
        typed = {t: self.product_types[t][key] for t in targets if t in self.product_types}
        found = type_request.phrase_hits(typed, run, accented, head_word=False)
        if found or not names:
            return found
        named = {t: self.product_types[t]["name_" + key] for t in typed}
        return type_request.phrase_hits(named, run, accented, head_word=False)

    def _excluded_by(self, targets: list[str], item: Exclusion, accented: bool) -> set[str]:
        hits = set(item.ids) & set(targets)
        for run in item.runs:
            # One plain word of a name is too weak to identify a product.
            names = (
                len(run) >= 2
                or any(c.isdigit() for c in "".join(run))
                or any(normalize(w) in self.product_lines for w in run)
            )
            found = self._matching_products(targets, run, accented, names)
            if not found and self.lexicon is not None:
                # Only a cue that is the whole phrase: "thuốc" in "thuốc tiêm" is not enough.
                phrase = normalize(" ".join(run))
                detected = self.lexicon.detect(" ".join(run))
                categories = {
                    m["category"]
                    for m in detected.matches
                    if normalize(m["text"]) == phrase and m["category"] in detected.categories
                }
                found = {t for t in targets if self._entity_category(t) in categories}
            hits |= found
        if not hits and not item.ids:
            # An ingredient or a shortened trade name ("trừ Famotidin"). Only when the item
            # matched nothing as it is: "kẹo gừng" must not also exclude all that has ginger.
            resolved = self.enrichment.resolve_origins_from_query(item.text)
            hits = {self.review.canonical(e) for e in resolved} & set(targets)
        return hits

    def _exclude_from_targets(
        self, targets: list[str], exclusions: list[Exclusion], accented: bool
    ) -> tuple[list[str], list[str], list[str]]:
        """(targets left, anchors, texts of the exclusions that matched nothing).

        No target may be left: showing what was excluded is worse than showing nothing."""
        out: set[str] = set()
        named: list[str] = []
        unapplied: list[str] = []
        for item in exclusions:
            hits = self._excluded_by(targets, item, accented)
            if not hits and not item.ids:
                unapplied.append(item.text)
            out |= hits
            named.extend(item.ids)
        dropped = [t for t in targets if t in out]
        anchors = list(dict.fromkeys([*named, *dropped]))
        return [t for t in targets if t not in out], anchors, unapplied

    def names_goods(self, query: str) -> bool:
        """Whether the query, without the asking words in front of it, is written as such in
        a product type or name. The whole of it: "lời bài hát Nối vòng tay lớn" holds a goods
        word ("vòng tay") and is no search for goods."""
        accented = surface(query) != normalize(query)
        words = (surface(query) if accented else normalize(query)).split()
        asking = ASKING_PREFIX_ACCENTED if accented else ASKING_PREFIX_FOLDED
        start = 0
        while start < len(words) - 1 and words[start] in asking:
            start += 1
        return tuple(words[start:]) in self.goods_phrases[accented]

    # ---- S1 + S2 -------------------------------------------------------------------------
    def plan(self, query: str, spotting: Spotting, scope: frozenset[str] | None = None) -> Plan:
        s = self.settings
        accented = surface(query) != normalize(query)
        text = surface(query) if accented else normalize(query)
        cue = (RELATION_ACCENTED if accented else RELATION_FOLDED).search(text)
        exclusion = connectors.has_negation(query)
        other = (OTHER_ACCENTED if accented else OTHER_FOLDED).search(text)
        found = [(exclusion.start, exclusion.text)] if exclusion else []
        found += [(other.start(), other.group())] if other else []
        negation = min(found) if found else None
        plan = Plan(
            relation=cue is not None,
            relation_cue=cue.group() if cue else None,
            negation=negation is not None,
            negation_cue=negation[1] if negation else None,
            unsupported_cues=[
                {"relation": relation, "cue": found.group()}
                for relation, accented_cue, folded_cue in UNSUPPORTED_CUES
                if (found := (accented_cue if accented else folded_cue).search(text))
            ],
        )
        # First, so that no other path answers "không chứa X" with products that carry X.
        if self._expand_without(plan, text, accented, scope):
            return plan
        entities, brands = list(spotting.entities), list(spotting.brands)
        ing_cue = ingredient_cue(text, accented)
        if ing_cue and brands and not plan.relation and not plan.unsupported_cues:
            # Drop phantom brands whose name is actually an active ingredient ("brand:metformin"
            # on "thuốc chứa metformin") so HAS_INGREDIENT reaches every product carrying it.
            brands = [
                b
                for b in brands
                if normalize(self.brands.get(b, {}).get("name") or "")
                not in self.enrichment.ingredient_lookup
            ]
        if not entities and plan.unsupported_cues:
            primary = plan.unsupported_cues[0]
            entities = self.enrichment.resolve_origins_from_query(
                query,
                None if primary["relation"] == "IS_A" else primary["relation"],
                primary["cue"],
            )
        if not entities and not brands and spotting.ambiguous:
            plan.clarification = [
                {
                    "text": match.text,
                    "options": [
                        {"entity_id": i, "name": self.entities[i]["name"]} for i in match.ids
                    ],
                }
                for match in spotting.ambiguous
            ]
            return plan
        has_line = bool(
            self.product_lines
            and any(normalize(w) in self.product_lines for w in query_words(query))
        )
        if (
            not plan.relation
            and not plan.unsupported_cues
            and not self._confident_dense_entity(spotting)
        ):
            if self._expand_place(plan, query, spotting):
                return plan
            if self._expand_fits_model(plan, query, spotting):
                return plan
        if plan.part_not_fitted:
            entities, brands, has_line = [], [], False
        if not entities and not brands and spotting.dense_top:
            best, score = spotting.dense_top[0]
            runner = spotting.dense_top[1][1] if len(spotting.dense_top) > 1 else -1.0
            if score >= s.dense_seed_min and score - runner >= s.dense_seed_margin:
                if not ing_cue and not has_line and not plan.part_not_fitted:
                    entities, plan.dense_seed = [best], True
            elif (
                score < s.out_of_scope_max
                and not plan.unsupported_cues
                and not plan.part_not_fitted
                and not (s.scope_by_name and self.names_goods(query))
            ):
                plan.out_of_scope = True
        if plan.unsupported_cues and self._expand_enriched_relation(
            plan, query, entities, spotting
        ):
            return plan
        if plan.part_not_fitted:
            entities, brands, has_line, plan.dense_seed = [], [], False, False
        if not entities and not brands and not has_line and self.lexicon is not None:
            self._category_intent(plan, query, spotting)
        if (
            not plan.out_of_scope
            and scope is None
            and not entities
            and not brands
            and not has_line
            and not plan.unsupported_cues
            and not plan.part_not_fitted
            and plan.category is None
            and spotting.dense_top
            and spotting.dense_top[0][1] < s.out_of_scope_max + 0.015
            and not has_visual_attribute(query)
            and not self.names_goods(query)
            and self._corpus_bigrams is not None
        ):
            q_norm_words = [w for w in normalize(query).split() if w not in ASKING_PREFIX_FOLDED]
            if len(q_norm_words) >= 2 and all(
                pair not in self._corpus_bigrams for pair in itertools.pairwise(q_norm_words)
            ):
                plan.out_of_scope = True
        if plan.out_of_scope:
            # In a drug section, the words naming who it is for can push a drug question under
            # this gate; a complaint the catalogue knows says it is in scope after all.
            if (
                s.condition_search
                and scope is not None
                and condition.audiences(query)
                and not plan.relation
                and not plan.negation
                and not plan.unsupported_cues
                and self._expand_condition(plan, query, spotting, scope)
            ):
                plan.out_of_scope = False
            elif (
                scope is None
                and (auds := condition.audience_medicine_query(query))
                and spotting.dense_top
                and spotting.dense_top[0][1] > 0.25
                and self._expand_condition(Plan(), query, spotting, frozenset(self.product_types))
            ):
                plan.out_of_scope = False
                plan.drug_redirect = {"audiences": auds, "query": query}
                plan.no_target = True
            return plan
        # On the general search page, human medicine queries naming a sensitive audience
        # (children, pregnancy, lactation, elderly) are routed to /thuoc where cautions exist.
        if scope is None and (auds := condition.audience_medicine_query(query)):
            plan.drug_redirect = {"audiences": auds, "query": query}
            plan.no_target = True
            return plan
        if not plan.relation and not plan.unsupported_cues:
            if ing_cue and self._expand_ingredient(plan, query, spotting, scope, ing_cue.group()):
                return plan
            if s.condition_search and self._expand_condition(plan, query, spotting, scope):
                return plan
            if not plan.negation and self._expand_multi_segment_hops(plan, query, spotting, scope):
                return plan
            if not plan.negation and not entities and not brands:
                exact_type = self._exact_product_type_hits(query, accented, scope)
                if exact_type:
                    plan.generic_hits = exact_type
                    plan.intents = len(exact_type)
                    return plan

        if plan.relation and entities:
            # "sản phẩm khác của hãng làm X": X is the anchor, the targets are X's brand siblings.
            anchor_brands = {
                self.entities[e]["brand_id"] for e in self.review.indexed_ids(entities)
            } - {None}
            plan.origin_ids = entities
            plan.value_ids = sorted(anchor_brands)
            plan.relation_name = "MADE_BY"
            if any(self.by_brand[b] for b in anchor_brands):
                request, request_accented = self._query_request(query, spotting, accented)
                siblings: list[str] = []
                dropped: list[str] = []
                for brand in sorted(anchor_brands):
                    brand_siblings = sorted(
                        {self.review.canonical(o) for o in self.by_brand[brand]}
                    )
                    if not brand_siblings:
                        continue
                    kept_b, gone_b = self._narrow(
                        plan, brand, brand_siblings, request, request_accented
                    )
                    siblings.extend(kept_b)
                    dropped.extend(gone_b)
                siblings = list(dict.fromkeys(siblings))
                plan.anchors = list(dict.fromkeys([*(entities if plan.negation else []), *dropped]))
                plan.hops = (
                    [o for o in siblings if o not in entities] if plan.negation else siblings
                )
                plan.intents = len(anchor_brands)
                # e.g. the brand's only other product was merged into the anchor (SAME_AS).
                plan.no_target = not plan.hops
                return plan
        plan.seeds = entities
        plan.value_ids = sorted(set(plan.value_ids) | set(brands))
        requests, unlinked = (
            self._brand_requests(query, bool(entities or brands or has_line))
            if s.type_filter and (brands or entities or has_line)
            else ({}, [])
        )
        for brand in requests:
            if brand not in brands:
                brands.append(brand)
                plan.value_ids = sorted(set(plan.value_ids) | {brand})
        dropped: list[str] = []
        for brand in brands:
            products = [self.review.canonical(o) for o in self.by_brand.get(brand, ())]
            products = list(dict.fromkeys(products))
            if brand in requests:
                products, gone = self._narrow(plan, brand, products, *requests[brand])
                dropped.extend(gone)
            plan.hops.extend(products)
        plan.hops = list(dict.fromkeys(plan.hops))
        if plan.negation and plan.seeds and plan.hops:
            # "Shimano trừ BB-9000": the spotted entity is excluded from its brand's results.
            plan.anchors, plan.seeds = plan.seeds, []
            plan.hops = [o for o in plan.hops if o not in plan.anchors]
        plan.anchors = list(dict.fromkeys([*plan.anchors, *dropped]))
        if not plan.relation and not plan.negation and (plan.seeds or brands):
            self._generic_intents(plan, query, spotting, unlinked)
        if (
            not plan.hops
            and not plan.seeds
            and not plan.generic_hits
            and any(t["status"] == "absent" for t in plan.type_requests)
        ):
            # Every brand asked for lacks the type: content search would show other brands'
            # products or the brand's other ones, so the search shows none.
            plan.no_target = True
        plan.intents = len(plan.seeds) + len(brands) + (1 if plan.generic_hits else 0)
        return plan

    # ---- "thuốc không chứa X" --------------------------------------------------------------
    def _expand_without(
        self, plan: Plan, text: str, accented: bool, scope: frozenset[str] | None
    ) -> bool:
        """A question for medicine without a substance. True once the query is one: it is then
        answered with the drugs the catalogue records without it, or with nothing.

        It errs towards leaving a drug out. A drug is shown only when ingredients are recorded
        for it and nothing written about it names the substance. That is not proof that it is
        free of it, and the pages must say so."""
        found = (WITHOUT_ACCENTED if accented else WITHOUT_FOLDED).search(text)
        if found is None:
            return False
        if scope is None and not _alternatives(MEDICINE_WORDS, accented).search(text):
            return False
        before, after = text[: found.start()].strip(), text[found.end() :].strip()
        purpose = _alternatives(PURPOSE_STARTS, accented).search(after)
        named = after[: purpose.start()].strip() if purpose else after
        purpose_part = after[purpose.start() :] if purpose else ""
        value_ids, rest = self.enrichment.resolve_ingredients_from_query(named)
        unverifiable = _alternatives(UNVERIFIABLE, accented).search(named) is not None
        if found.group("bare") and not unverifiable:
            # "không có tác dụng phụ" is no question about an ingredient.
            if not value_ids or rest.split()[:1] == surface(named).split()[:1]:
                return False
        labels = [self.enrichment.nodes[v]["label"] for v in value_ids]
        plan.without = {"ingredients": labels, "verified": False, "unlisted": 0}
        plan.no_target = True
        left = [w for w in rest.split() if normalize(w) not in WITHOUT_FILLER]
        if unverifiable or not value_ids or left or self.product_texts is None:
            return True
        pool = self._medicines_asked(text, accented, scope)
        targets = self._for_the_complaint(f"{before} {purpose_part}", accented, scope, pool)
        if targets is None:
            return True
        pattern = _substance_pattern(labels)
        carriers = [e for e in targets if pattern.search(self._everything_written(e))]
        listed = [e for e in targets if self.enrichment.values_of("HAS_INGREDIENT", [e])]
        plan.hops = [e for e in listed if e not in carriers]
        plan.anchors = carriers
        plan.intents = 1
        plan.no_target = not plan.hops
        plan.without = {
            "ingredients": labels,
            "verified": True,
            "unlisted": len(set(targets) - set(listed) - set(carriers)),
        }
        return True

    def _medicines_asked(
        self, text: str, accented: bool, scope: frozenset[str] | None
    ) -> list[str]:
        supplements = scope is None and bool(
            _alternatives("thực phẩm chức năng", accented).search(text)
        )
        ids = scope if scope is not None else self.product_types
        products = dict.fromkeys(self.review.canonical(e) for e in sorted(ids))
        return [
            e
            for e in products
            if e in self.entities
            and (
                self._entity_category(e) == SUPPLEMENT
                if supplements
                else self._answers_complaint(e, scope)
            )
        ]

    def _for_the_complaint(
        self, asked: str, accented: bool, scope: frozenset[str] | None, pool: list[str]
    ) -> list[str] | None:
        """The drugs of ``pool`` for what the query asks besides the substance: all of them
        when it only says "thuốc", None when it says something that cannot be applied."""
        if scope is not None and condition.audiences(asked):
            asked = condition.strip_audience(asked)  # the section sets flagged drugs apart
        core = _alternatives(MEDICINE_WORDS, accented).sub(" ", asked)
        core = _alternatives(ASKING_WORDS + "|có|nào|gì", accented).sub(" ", core)
        if not core.split():
            return pool
        if not _alternatives(MEDICINE_WORDS, accented).search(asked):
            asked = f"{'thuốc' if accented else 'thuoc'} {asked}"
        phrase = condition.condition_phrase(" ".join(asked.split()))
        if phrase is None:
            return None
        purposes = {
            node_id: node["label"]
            for node_id, node in self.enrichment.nodes.items()
            if node["kind"] == REL_KIND["TREATS"]
        }
        allowed = set(pool)
        for value_ids in condition.match_purposes(phrase, purposes):
            drugs = dict.fromkeys(
                self.review.canonical(o) for o in self.enrichment.entities_of("TREATS", value_ids)
            )
            if targets := [d for d in drugs if d in allowed]:
                return targets
        return None

    def _everything_written(self, entity_id: str) -> str:
        """Name, ingredient labels and picture descriptions of a product, without marks."""
        labels = [
            self.enrichment.nodes[v]["label"]
            for v in self.enrichment.values_of("HAS_INGREDIENT", [entity_id])
        ]
        texts = (self.product_texts or {}).get(entity_id, [])
        return normalize(" ; ".join([self.entities[entity_id]["name"], *labels, *texts]))

    def _answers_complaint(self, entity_id: str, scope: frozenset[str] | None) -> bool:
        category = self._entity_category(entity_id)
        if category.split(".")[0] != "drug" or category == VETERINARY:
            return False
        if scope is not None:  # the caller chose the section, supplements included or not
            return entity_id in scope
        return category != SUPPLEMENT or self.settings.condition_supplements

    def _expand_condition(
        self, plan: Plan, query: str, spotting: Spotting, scope: frozenset[str] | None = None
    ) -> bool:
        """A query for medicine by complaint: the drugs labelled with it are the targets.

        Supports optional exclusion ('thuốc đau dạ dày khác ngoài Famotidin'). It never lifts
        the out-of-scope gate on its own, and steps back (False) for a multi-part query, for
        another kind of goods, or when too few drugs carry the purpose."""
        named = scope is not None and bool(condition.audiences(query))
        if not named and condition.audiences(query):
            return False
        base_query = condition.strip_audience(query) if named else query
        if plan.negation:
            if named:
                return False
            split = self._split_exclusion_clause(base_query, spotting)
            if split is None:
                return False
            text, exclusions, accented = split
        else:
            if spotting.entities or spotting.brands:
                return False
            text, exclusions, accented = base_query, [], True
        phrase = condition.condition_phrase(text)
        siro_only = False
        if phrase is None and not plan.negation and not named:
            phrase = condition.siro_condition_phrase(text)
            siro_only = phrase is not None
        if phrase is None:
            return False
        spans = (
            []
            if (named or plan.negation or siro_only)
            else [(m.start, m.end) for m in [*spotting.matches, *spotting.ambiguous]]
        )
        if len(connectors.segments(text, spans)) >= 2:
            return False
        asked = {c.split(".")[0] for c in plan.category.categories} if plan.category else set()
        if asked and "drug" not in asked and not named and not plan.negation and not siro_only:
            return False
        from visualseek_retrieval.drugs import form_group

        purposes = {
            node_id: node["label"]
            for node_id, node in self.enrichment.nodes.items()
            if node["kind"] == REL_KIND["TREATS"]
        }
        core_phrase = phrase
        while (shorter := condition._strip(core_phrase, condition.LEADING_WORDS, True)) is not None:
            if shorter not in condition.TOO_VAGUE:
                core_phrase = shorter
            else:
                break
        tiers = condition.match_purposes(phrase, purposes)
        for idx, value_ids in enumerate(tiers):
            found: dict[str, list[str]] = {}
            for value_id in value_ids:
                drugs = []
                for product in dict.fromkeys(
                    self.review.canonical(o)
                    for o in self.enrichment.entities_of("TREATS", [value_id])
                ):
                    if not self._answers_complaint(product, scope):
                        continue
                    if siro_only:
                        pinfo = self.product_types.get(product) or {}
                        ename = surface(self.entities.get(product, {}).get("name") or "")
                        ff = surface(pinfo.get("form_factor") or "")
                        if (
                            form_group(ff) != "oral_liquid"
                            and "siro" not in ename
                            and "si rô" not in ename
                        ):
                            continue
                    drugs.append(product)
                if drugs:
                    found[value_id] = drugs
            targets = list(dict.fromkeys(o for drugs in found.values() for o in drugs))
            is_last_tier = idx == len(tiers) - 1
            exact_label = is_last_tier and any(
                surface(purposes[v]) in (surface(phrase), surface(core_phrase)) for v in found
            )
            needed = (
                1
                if is_last_tier and (scope is not None or siro_only or exact_label)
                else self.settings.condition_min_targets
            )
            if len(targets) >= needed:
                break
        else:
            return False
        targets, dropped, plan.unapplied_exclusions = self._exclude_from_targets(
            targets, exclusions, accented
        )
        plan.relation = True
        plan.relation_name = "TREATS"
        plan.relation_cue = phrase
        plan.value_ids = sorted(found, key=lambda v: (-len(found[v]), v))
        plan.anchors = list(dict.fromkeys([*plan.anchors, *dropped]))
        plan.hops = targets
        plan.intents = 1
        plan.no_target = not plan.hops
        plan.category, plan.category_source = None, None
        plan.category_groups, plan.category_segments = [], []
        return True

    def _expand_ingredient(
        self,
        plan: Plan,
        query: str,
        spotting: Spotting,
        scope: frozenset[str] | None,
        cue_text: str,
    ) -> bool:
        """Direct ingredient value-filter hop: 'thuốc chứa paracetamol', 'kem dưỡng chứa
        vitamin e', 'món ăn có nguyên liệu thịt bò', with optional brand or exclusion."""
        phantom_brands = {
            b
            for b in spotting.brands
            if normalize(self.brands.get(b, {}).get("name") or "")
            in self.enrichment.ingredient_lookup
        }
        real_brands = [b for b in spotting.brands if b not in phantom_brands]
        exclusions: list[Exclusion] = []
        accented = surface(query) != normalize(query)
        if plan.negation:
            split = self._split_exclusion_clause(query, spotting, ignored_brands=phantom_brands)
            if split is None:
                return False
            work_query, exclusions, accented = split
        else:
            if spotting.entities:
                return False
            work_query = query
        spans = [
            (m.start, m.end)
            for m in [*spotting.matches, *spotting.ambiguous]
            if not (m.kind == "brand" and set(m.ids) <= phantom_brands)
        ]
        if not plan.negation and len(connectors.segments(work_query, spans)) >= 2:
            return False
        work_text = surface(work_query) if accented else normalize(work_query)
        cue_m = ingredient_cue(work_text, accented)
        if cue_m is not None:
            before_cue = work_text[: cue_m.start()].strip()
            after_cue = work_text[cue_m.end() :].strip()
            value_ids, rest_after = self.enrichment.resolve_ingredients_from_query(after_cue)
            rest = f"{before_cue} {rest_after}".strip()
        else:
            value_ids, rest = self.enrichment.resolve_ingredients_from_query(work_query)
        if not value_ids:
            return False
        scope_l1, asked = self._relation_scope(rest, cue_text, _NO_SPOTTING, [])
        brand_allowed: set[str] | None = None
        if real_brands:
            brand_allowed = {
                self.review.canonical(o) for b in real_brands for o in self.by_brand.get(b, ())
            }
        found: dict[str, list[str]] = {}
        for value_id in value_ids:
            products = list(
                dict.fromkeys(
                    self.review.canonical(o)
                    for o in self.enrichment.entities_of("HAS_INGREDIENT", [value_id])
                )
            )
            if scope is not None:
                products = [o for o in products if o in scope]
            else:
                products = [o for o in products if self._entity_category(o) != VETERINARY]
                if scope_l1:
                    kept = [o for o in products if self._entity_l1(o) in scope_l1]
                    products = kept if (kept or asked) else products
            if brand_allowed is not None:
                products = [o for o in products if o in brand_allowed]
            if products:
                found[value_id] = products
        if not found:
            return False
        targets = list(dict.fromkeys(o for products in found.values() for o in products))
        targets, dropped, plan.unapplied_exclusions = self._exclude_from_targets(
            targets, exclusions, accented
        )
        plan.relation = True
        plan.relation_name = "HAS_INGREDIENT"
        plan.relation_cue = cue_text
        plan.value_ids = list(found)
        plan.anchors = list(dict.fromkeys([*plan.anchors, *dropped]))
        plan.hops = targets
        plan.intents = len(found)
        plan.no_target = not plan.hops
        plan.category, plan.category_source = None, None
        plan.category_groups, plan.category_segments = [], []
        return True

    def _expand_fits_model(self, plan: Plan, query: str, spotting: Spotting) -> bool:
        """Direct compatibility hop ('gạt mưa cho xe Honda BR-V', 'phụ tùng dành cho Exciter')
        when the query asks for a part/fluid/accessory of a known TargetModel."""
        accented = surface(query) != normalize(query)
        exclusions: list[Exclusion] = []
        work_query = query
        if plan.negation:
            # Allow brand matches inside the positive clause when they belong to the model name
            # ("phụ tùng cho Honda Civic trừ lọc dầu").
            words = query_words(query)
            keys = words if accented else [normalize(w) for w in words]
            joined = " ".join(keys)
            cue = connectors.has_negation(joined)
            if cue is None:
                return False
            cue_start = joined[: cue.start].count(" ")
            begin = joined[: cue.end].count(" ") + 1
            end = len(keys)
            if cue.kind == "besides":
                end = next(
                    (
                        i
                        for i in range(begin, len(keys))
                        if normalize(keys[i]) in type_request.EXCLUSION_END
                    ),
                    len(keys),
                )
            consume_end = end
            while (
                consume_end < len(keys)
                and normalize(keys[consume_end]) in type_request.EXCLUSION_END
            ):
                consume_end += 1
            breaks = {at - begin for at in _list_breaks(query) if begin < at < end}
            exclusions = self._exclusion_items(words[begin:end], accented, breaks)
            work_query = " ".join(
                words[i]
                for i in range(len(words))
                if not (cue_start <= i < consume_end) and normalize(words[i]) != "khac"
            )
            if any(
                m.kind == "entity" and not (cue_start <= m.start and m.end <= consume_end)
                for m in spotting.matches
                if not all(self._entity_category(eid).endswith(".vehicle") for eid in m.ids)
            ):
                return False
        elif spotting.entities and not all(
            self._entity_category(eid).endswith(".vehicle") for eid in spotting.entities
        ):
            return False
        if len(connectors.segments(work_query)) >= 2:
            return False
        prep_match = (FITS_PREP_ACCENTED if accented else FITS_PREP_FOLDED).search(
            surface(work_query) if accented else normalize(work_query)
        )
        if prep_match is None:
            return False
        val_ids, fitting, rest = self.enrichment.resolve_fits_with_rest(work_query)
        if not (val_ids and fitting):
            return False
        rest_folded = normalize(rest)
        if not any(re.search(r"\b" + p + r"\b", rest_folded) for p in FITS_PART_PHRASES):
            return False
        # Ensure no third-party maker brand or unrelated vehicle entity was asked for.
        model_words = {
            w for vid in val_ids for w in normalize(self.enrichment.nodes[vid]["label"]).split()
        }
        pos_sp = self.spotter.spot(work_query, None)
        model_vehicles: list[str] = []
        for eid in pos_sp.entities:
            canon_e = self.review.canonical(eid)
            e_words = set(normalize(self.entities.get(canon_e, {}).get("name") or "").split())
            if not (e_words and e_words <= model_words):
                return False
            model_vehicles.append(canon_e)
        for b in pos_sp.brands:
            b_words = set(normalize(self.brands.get(b, {}).get("name") or "").split())
            if b_words and not (b_words <= model_words):
                return False
        targets = list(dict.fromkeys(self.review.canonical(o) for o in fitting))
        # Narrow to the specific part type when one was asked ("gạt mưa cho xe Honda BR-V"),
        # while general words ("phụ tùng", "phụ kiện", "linh kiện", "đồ chơi") keep all parts.
        clean_rest = re.sub(
            FITS_PREP_ACCENTED.pattern if accented else FITS_PREP_FOLDED.pattern,
            " ",
            rest if accented else rest_folded,
        )
        parts = self._parts_of_kind(targets, clean_rest, model_words, accented)
        if parts is None:
            plan.part_not_fitted = True
            return False
        targets, dropped, plan.unapplied_exclusions = self._exclude_from_targets(
            parts, exclusions, accented
        )
        targets = [t for t in targets if t not in model_vehicles]
        plan.relation = True
        plan.relation_name = "FITS"
        plan.relation_cue = prep_match.group()
        plan.value_ids = val_ids
        plan.anchors = list(dict.fromkeys([*plan.anchors, *dropped, *model_vehicles]))
        plan.hops = targets
        plan.intents = len(val_ids)
        plan.no_target = not targets
        plan.out_of_scope = False
        return True

    def _parts_of_kind(
        self, targets: list[str], rest: str, model_words: set[str], accented: bool
    ) -> list[str] | None:
        """The ``targets`` of the kind of part asked for in ``rest``, the query without the
        model and the preposition. All of them when it names no kind ("phụ tùng chính hãng");
        None when it names one that none of the targets is."""
        if not self.product_types:
            return targets
        words = rest.split()
        # A known part phrase is matched on its own: "lốp chính hãng" asks for "lốp".
        runs = _part_phrases(words)
        if not runs:
            left = [
                w
                for w in _without_selling_words(words)
                if normalize(w) not in {"phu", "tung", "kien", "linh", "do", "choi", "xe", "dong"}
                and normalize(w) not in type_request.FILLER_FOLDED
                and normalize(w) not in model_words
            ]
            if not left:
                return targets
            runs = [tuple(left)]
        found: set[str] = set()
        for run in runs:
            found |= self._matching_products(targets, run, accented, names=True)
        if found:
            return [t for t in targets if t in found]
        if _part_phrases(words) or self._catalogue_categories(
            type_request.Request(runs, [], [0] * len(runs)), accented
        ):
            return None
        return targets

    def _expand_multi_segment_hops(
        self,
        plan: Plan,
        query: str,
        spotting: Spotting,
        scope: frozenset[str] | None,
    ) -> bool:
        """Multi-intent value-filter hops ('đặc sản Bến Tre và gốm Bát Tràng', 'thuốc đau dạ dày
        và thuốc dị ứng', 'Espumisan và thuốc đau dạ dày'): succeeds when at least one segment
        expands a non-brand relation (ORIGIN/TREATS/HAS_INGREDIENT) and EVERY segment resolves
        to concrete targets so no half of a compound query is ever silenced."""
        spans = [(m.start, m.end) for m in [*spotting.matches, *spotting.ambiguous]]
        parts = connectors.segments(query, spans)
        if len(parts) < 2:
            return False
        sub_plans: list[Plan] = []
        has_enriched_hop = False
        for part in parts:
            sp_part = self.spotter.spot(part, None)
            if sp_part.ambiguous and not (sp_part.entities or sp_part.brands):
                return False
            sub = Plan()
            part_acc = surface(part) != normalize(part)
            part_txt = surface(part) if part_acc else normalize(part)
            ing_m = ingredient_cue(part_txt, part_acc)
            expanded = (
                self._expand_place(sub, part, sp_part)
                or (
                    ing_m is not None
                    and self._expand_ingredient(sub, part, sp_part, scope, ing_m.group())
                )
                or (
                    self.settings.condition_search
                    and self._expand_condition(sub, part, sp_part, scope)
                )
            )
            if expanded and sub.hops:
                has_enriched_hop = True
                sub_plans.append(sub)
                continue
            if sp_part.entities or sp_part.brands:
                sub = self.plan(part, sp_part, scope)
                if sub.seeds or sub.hops or sub.generic_hits:
                    sub_plans.append(sub)
                    continue
            return False
        if not has_enriched_hop:
            return False
        enriched = [s for s in sub_plans if s.relation]
        plan.relation = True
        plan.relation_name = enriched[0].relation_name if enriched else None
        cues = [s.relation_cue for s in enriched if s.relation_cue]
        plan.relation_cue = " ; ".join(cues) if cues else None
        plan.origin_ids = list(dict.fromkeys(o for s in sub_plans for o in s.origin_ids))
        plan.value_ids = list(dict.fromkeys(v for s in sub_plans for v in s.value_ids))
        plan.seeds = list(dict.fromkeys(e for s in sub_plans for e in s.seeds))
        plan.hops = list(dict.fromkeys(h for s in sub_plans for h in s.hops))
        plan.generic_hits = list(dict.fromkeys(g for s in sub_plans for g in s.generic_hits))
        plan.anchors = list(dict.fromkeys(a for s in sub_plans for a in s.anchors))
        plan.intents = len(sub_plans)
        plan.no_target = False
        plan.category, plan.category_source = None, None
        plan.category_groups, plan.category_segments = [], []
        return True

    def _confident_dense_entity(self, spotting: Spotting) -> bool:
        """A product the query names that S1's names missed but the entity cards match at once
        (the dense-seed rule): a place in its name must not turn it into a place query."""
        if not spotting.dense_top:
            return False
        best = spotting.dense_top[0][1]
        runner = spotting.dense_top[1][1] if len(spotting.dense_top) > 1 else -1.0
        s = self.settings
        return best >= s.dense_seed_min and best - runner >= s.dense_seed_margin

    def _expand_place(self, plan: Plan, query: str, spotting: Spotting | None = None) -> bool:
        """ "đặc sản Bến Tre": a Vietnamese place with no product, brand or relation cue, or
        with an exclusion ('đặc sản Bến Tre ngoài Kẹo gừng Thành Long').

        The products whose ORIGIN is that place are the answer, and only they: when fewer than
        top-k exist the search shows fewer images rather than other places' products. The
        class noun of the query ("đặc sản", "đồ gốm") narrows them to one kind of goods; a place
        with nothing of that kind falls back to content search instead of an empty answer."""
        sp = spotting if spotting is not None else self.spotter.spot(query, None)
        exclusions: list[Exclusion] = []
        accented = surface(query) != normalize(query)
        if plan.negation:
            split = self._split_exclusion_clause(query, sp)
            if split is None:
                return False
            work_query, exclusions, accented = split
        else:
            if sp.entities or sp.brands:
                return False
            work_query = query
        if not plan.negation and len(connectors.segments(work_query)) >= 2:
            return False
        # A country counts only when the query states it as the origin ("xuất xứ từ Đức").
        value_ids, rest = self.enrichment.resolve_stated_countries(work_query)
        if not value_ids:
            value_ids, rest = self.enrichment.resolve_places_from_query(work_query)
        # "xuất xứ", "nguồn gốc" say that the place is an origin; they are no kind of goods.
        rest = strip_origin_wording(rest)
        if not value_ids or not self._names_only_goods(rest):
            return False
        scope, asked = self._relation_scope(rest, "", _NO_SPOTTING, [])
        found: dict[str, list[str]] = {}
        for value_id in value_ids:
            products = list(
                dict.fromkeys(
                    self.review.canonical(o)
                    for o in self.enrichment.entities_of("ORIGIN", [value_id])
                )
            )
            if scope:
                kept = [o for o in products if self._entity_l1(o) in scope]
                # A category the lexicon guessed is not worth an empty answer; one asked for is.
                products = kept if (kept or asked) else products
            if products:
                found[value_id] = products
        if not found:
            return False
        targets = list(dict.fromkeys(o for products in found.values() for o in products))
        targets, dropped, plan.unapplied_exclusions = self._exclude_from_targets(
            targets, exclusions, accented
        )
        plan.relation = True
        plan.relation_name = "ORIGIN"
        plan.value_ids = list(found)
        plan.anchors = list(dict.fromkeys([*plan.anchors, *dropped]))
        plan.hops = targets
        plan.intents = len(found)
        plan.no_target = not plan.hops
        plan.out_of_scope = False
        return True

    def _names_only_goods(self, rest: str) -> bool:
        """Whether what a query says besides its place is a kind of goods and nothing else.

        "đặc sản", "món", "đồ gốm" are; "kết quả xổ số", "dự báo thời tiết ... ngày mai" or a long
        page title are not: the place there is incidental, and a place filter would hide the
        product (or the out-of-scope answer) the rest of the words ask for."""
        words = rest.split()
        folded = [normalize(word) for word in words]
        keep = [True] * len(words)
        for phrase in sorted(RELATION_SCOPE_WORDS, key=lambda p: -len(p.split())):
            parts = phrase.split()
            for start in range(len(folded) - len(parts) + 1):
                if phrase == "mon" and start + 1 < len(folded) and folded[start + 1] == "do":
                    continue
                span = slice(start, start + len(parts))
                if all(keep[span]) and folded[span] == parts:
                    keep[span] = [False] * len(parts)
        remaining = [w for w, kept in zip(words, keep, strict=True) if kept]
        meaning = [w for w in remaining if normalize(w) not in PLACE_FILLER]
        if not meaning:
            return True
        if self.lexicon is None:
            return False
        # The filler stays in what the lexicon reads ("đồ gốm" is a cue, "gốm" alone is not).
        matches = self.lexicon.detect(" ".join(remaining)).matches
        covered = {word for m in matches for word in m["text"].split()}
        return all(word in covered for word in meaning)

    def origin_answer(self, query: str, plan: Plan) -> dict | None:
        """The ORIGIN edges of the products a query asks the origin of ("X xuất xứ ở đâu").

        Only for products the query names (S1), never for a guessed one, and it changes no
        ranking. An empty ``origins`` means the graph records none: nothing is inferred."""
        if (
            plan.relation
            or plan.negation
            or plan.out_of_scope
            or plan.clarification is not None
            or plan.dense_seed
            or not plan.seeds
            or not asks_origin(query)
        ):
            return None
        products = []
        for entity_id in list(dict.fromkeys(plan.seeds))[:ORIGIN_ANSWER_PRODUCTS]:
            sources = self.review.indexed_ids([entity_id])
            values = self.enrichment.values_of("ORIGIN", sources)
            edges = [
                self.enrichment.edges[("ORIGIN", source, value)]
                for value in values
                for source in sources
                if ("ORIGIN", source, value) in self.enrichment.edges
            ]
            products.append(
                {
                    **self._entity_ref(entity_id),
                    "origins": [
                        {"id": v, "label": self.enrichment.nodes[v]["label"]} for v in values
                    ],
                    "reviewed": bool(edges) and all(edge["reviewed"] for edge in edges),
                }
            )
        return {"products": products}

    def _entity_l1(self, entity_id: str) -> str:
        return ((self.product_types.get(entity_id) or {}).get("category") or "").split(".")[0]

    def _entity_category(self, entity_id: str) -> str:
        return (self.product_types.get(entity_id) or {}).get("category") or ""

    def _relation_scope(
        self, query: str, cue: str, spotting: Spotting, origins: list[str]
    ) -> tuple[set[str], bool]:
        """Top-level categories a relation may return, and whether the query asked for them.

        The query names them ("đặc sản", "món", "thuốc") once the entity names and the relation
        cue are cut out of it; otherwise the anchors' own categories apply."""
        spans = [(m.start, m.end) for m in [*spotting.matches, *spotting.ambiguous]]
        cue_words = {*normalize(cue).split(), "khac"}
        rest = " ".join(
            w
            for i, w in enumerate(query_words(query))
            if not any(a <= i < b for a, b in spans) and normalize(w) not in cue_words
        )
        folded = normalize(rest)
        for phrase in sorted(RELATION_SCOPE_WORDS, key=lambda p: -len(p.split())):
            if phrase == "mon" and re.search(r"\bmon\s+do\b", folded):
                continue
            if re.search(r"\b" + phrase + r"\b", folded):
                return set(RELATION_SCOPE_WORDS[phrase]), True
        if self.lexicon is not None and rest:
            detected = self.lexicon.detect(rest).categories
            if detected:
                return {c.split(".")[0] for c in detected}, False
        return {self._entity_l1(o) for o in origins} - {""}, False

    def _narrow_is_a_by_fine_type(self, origins: list[str], siblings: list[str]) -> list[str]:
        """Narrow coarse L2 IS_A siblings ('car.parts' = 93 items) to the origin's fine
        product_type ('Gương chiếu hậu ô tô' -> rearview mirrors) when siblings exist."""
        if not self.product_types:
            return siblings
        candidates = {
            s: self.product_types[s]["folded"]
            for s in siblings
            if s not in origins and s in self.product_types and self.product_types[s]["folded"]
        }
        if not candidates:
            return siblings
        exact_types = {
            self.product_types[o]["folded"]
            for o in origins
            if o in self.product_types and self.product_types[o]["folded"]
        }
        exact_hits = [s for s, words in candidates.items() if words in exact_types]
        if exact_hits:
            return exact_hits
        phrase_matched: set[str] = set()
        for o in origins:
            run = (self.product_types.get(o) or {}).get("folded") or ()
            if run:
                phrase_matched |= type_request.phrase_hits(candidates, run, False)
        return [s for s in siblings if s in phrase_matched] if phrase_matched else siblings

    def _expand_enriched_relation(
        self, plan: Plan, query: str, entities: list[str], spotting: Spotting
    ) -> bool:
        """Expand TREATS, HAS_INGREDIENT, FITS, ORIGIN or IS_A when the graph has edges for it."""
        accented = surface(query) != normalize(query)
        base_origins = list(dict.fromkeys(self.review.canonical(e) for e in entities))
        for cue_item in list(plan.unsupported_cues):
            rel = cue_item["relation"]
            actual_rel = rel
            origins = base_origins or list(
                dict.fromkeys(
                    self.review.canonical(e)
                    for e in self.enrichment.resolve_origins_from_query(
                        query, None if rel == "IS_A" else rel
                    )
                )
            )
            val_ids: list[str] = []
            siblings: list[str] = []
            extra_anchors: list[str] = []
            unapplied: list[str] = []
            excluded_all = False
            if origins:
                cue_tokens = set(normalize(cue_item["cue"]).split())
                # Drug substitution ("thuốc thay thế cho Nexium") prefers generic/therapeutic
                # equivalents (HAS_INGREDIENT -> TREATS) over coarse dosage category IS_A.
                if (
                    rel == "IS_A"
                    and {"thay", "doi"} & cue_tokens
                    and any(self._entity_l1(o) == "drug" for o in origins)
                ):
                    for alt_rel in ("HAS_INGREDIENT", "TREATS"):
                        alt_vals = self.enrichment.values_of(alt_rel, origins)
                        alt_sibs = [
                            self.review.canonical(o)
                            for o in self.enrichment.entities_of(alt_rel, alt_vals)
                        ]
                        alt_sibs = [
                            o
                            for o in dict.fromkeys(alt_sibs)
                            if o not in origins
                            and self._entity_l1(o) == "drug"
                            and self._entity_category(o) != VETERINARY
                        ]
                        if alt_sibs:
                            actual_rel = alt_rel
                            val_ids = alt_vals
                            siblings = alt_sibs
                            break
                if not siblings:
                    val_ids = self.enrichment.values_of(actual_rel, origins)
                    if actual_rel == "ORIGIN" and (
                        {"vung", "que", "lang", "tinh", "mien"} & cue_tokens
                    ):
                        # "cùng vùng" is a region; a country holds hundreds of unrelated products.
                        val_ids = [
                            v for v in val_ids if self.enrichment.nodes[v].get("scope") != "country"
                        ]
                    siblings = [
                        self.review.canonical(o)
                        for o in self.enrichment.entities_of(actual_rel, val_ids)
                    ]
                    siblings = list(dict.fromkeys(siblings))
                    if actual_rel == "IS_A":
                        siblings = self._narrow_is_a_by_fine_type(origins, siblings)
                    elif actual_rel in ("TREATS", "HAS_INGREDIENT", "ORIGIN"):
                        # A shared purpose, ingredient or place links products of one kind of
                        # goods: "thuốc cùng bệnh" is not a herb, "món cùng thành phần" is not a
                        # body scrub.
                        scope, asked = self._relation_scope(
                            query, cue_item["cue"], spotting, origins
                        )
                        kept = [
                            o
                            for o in siblings
                            if self._entity_l1(o) in scope
                            and not (scope == {"drug"} and self._entity_category(o) == VETERINARY)
                        ]
                        if scope and not kept and not asked:
                            # A category the lexicon guessed is not worth an empty answer.
                            own = {self._entity_l1(o) for o in origins}
                            kept = [o for o in siblings if self._entity_l1(o) in own]
                        siblings = kept if scope else siblings
                if plan.negation and siblings:
                    # A name that S1 spots is an origin and left out as one; a type, an
                    # ingredient or a shortened name is read from the exclusion clause.
                    exclusions, ex_accented = self._named_exclusions(query, cue_item["cue"])
                    siblings, extra_anchors, unapplied = self._exclude_from_targets(
                        [o for o in siblings if o not in origins], exclusions, ex_accented
                    )
                    # Nothing left once the origins and the excluded are out: the answer is
                    # "none", not a content search that could show them again.
                    excluded_all = not siblings
            if not siblings and not excluded_all and rel == "FITS":
                val_ids, fitting, rest_fits = self.enrichment.resolve_fits_with_rest(query)
                siblings = list(dict.fromkeys(self.review.canonical(o) for o in fitting))
                if siblings and self.product_types:
                    clean_rest = re.sub(
                        re.escape(cue_item["cue"]),
                        " ",
                        rest_fits if accented else normalize(rest_fits),
                    )
                    ex_cue = connectors.has_negation(clean_rest)
                    ex_part = ""
                    if ex_cue is not None:
                        ex_part = clean_rest[ex_cue.end :].strip()
                        clean_rest = clean_rest[: ex_cue.start].strip()
                    model_words = {
                        word
                        for value_id in val_ids
                        for word in normalize(self.enrichment.nodes[value_id]["label"]).split()
                    }
                    parts = self._parts_of_kind(siblings, clean_rest, model_words, accented)
                    plan.part_not_fitted = parts is None
                    siblings = parts or []
                    if siblings and ex_part:
                        siblings, extra_anchors, unapplied = self._exclude_from_targets(
                            siblings,
                            self._exclusion_items(ex_part.split(), accented),
                            accented,
                        )
                        excluded_all = not siblings
            if not (val_ids and (siblings or excluded_all)):
                continue
            plan.relation = True
            plan.relation_name = actual_rel
            plan.relation_cue = cue_item["cue"]
            plan.unsupported_cues = [c for c in plan.unsupported_cues if c["relation"] != rel]
            plan.origin_ids = origins
            plan.value_ids = val_ids
            # On shared-value hops ('cùng hoạt chất với Colflox', 'thay thế cho Nexium') the
            # reference origin itself is always excluded from the sibling targets.
            plan.anchors = list(dict.fromkeys([*origins, *extra_anchors]))
            plan.unapplied_exclusions = unapplied
            plan.hops = [o for o in siblings if o not in plan.anchors]
            plan.intents = len(val_ids)
            plan.no_target = not plan.hops
            return True
        return False

    # ---- P1: the type of product a brand query asks for ------------------------------------
    def _query_request(
        self, query: str, spotting: Spotting, accented: bool
    ) -> tuple[type_request.Request, bool]:
        """Type phrases of one query piece (a relation piece keeps its cue and its anchor)."""
        found = [*spotting.matches, *spotting.ambiguous]
        request = type_request.extract(
            query_words(query),
            [(m.start, m.end) for m in found],
            [(m.start, m.end) for m in found if m.kind == "entity"],
            accented,
            RELATION_ACCENTED if accented else RELATION_FOLDED,
        )
        return request, accented

    def _entity_brands(self, ids: list[str]) -> set[str]:
        return {
            self.entities[self.review.canonical(i)].get("brand_id")
            for i in ids
            if self.review.canonical(i) in self.entities
        } - {None}

    def _brand_products(self, brand: str) -> list[str]:
        return list(dict.fromkeys(self.review.canonical(o) for o in self.by_brand.get(brand, ())))

    def _split_contextual_with(self, pieces: list[str]) -> list[str]:
        """Split a clause at 'với' or 'kèm' after an entity or brand when the tail introduces
        another product/brand/type rather than a visual attribute ('... với dây da')."""
        out: list[str] = []
        for piece in pieces:
            sp = self.spotter.spot(piece, None)
            words = query_words(piece)
            if not sp.matches or len(words) < 3:
                out.append(piece)
                continue
            has_entity = any(m.kind == "entity" for m in sp.matches)
            anchor_end = (
                max(m.end for m in sp.matches if m.kind == "entity")
                if has_entity
                else min(m.end for m in sp.matches)
            )
            protected = [(m.start, m.end) for m in [*sp.matches, *sp.ambiguous]]
            split_done = False
            for idx in range(anchor_end, len(words) - 1):
                if any(s < idx < e for s, e in protected):
                    continue
                token = words[idx]
                if token not in ("với", "voi", "kèm"):
                    continue
                tail = " ".join(words[idx + 1 :])
                if not tail or starts_with_visual_attribute(tail):
                    continue
                if not has_entity:
                    # After a brand ("bugi Bosch với nhớt Mobil", "tai nghe Sony với bàn phím"),
                    # split only when the tail names its own entity/brand or a catalogue type.
                    tail_sp = self.spotter.spot(tail, None)
                    tail_acc = surface(tail) != normalize(tail)
                    tail_req = type_request.Request([tuple(query_words(tail))], [], [0])
                    has_tail_type = bool(
                        self.product_types
                        and self._type_hits(
                            list(self.product_types),
                            tail_req,
                            tail_acc,
                            lexicon=False,
                            catalogue=True,
                        )
                    )
                    if not (tail_sp.matches or has_tail_type):
                        continue
                out.extend([" ".join(words[:idx]), tail])
                split_done = True
                break
            if not split_done:
                out.append(piece)
        return out

    def _brand_requests(
        self, query: str, has_named: bool = True
    ) -> tuple[
        dict[str, tuple[type_request.Request, bool]],
        list[tuple[type_request.Request, bool, str]],
    ]:
        """Per brand, what the clauses about it ask for, plus any unlinked generic clauses.

        - "bugi Bosch và nhớt Mobil": each clause asks its own brand for its own type;
        - "trang sức PNJ nhưng không phải nhẫn": a clause that only excludes belongs to the
          last brand named before it;
        - "Bosch có bugi và lọc dầu nào": a clause that names no brand belongs to a brand of
          an earlier/neighbouring clause when it names a product type that brand actually makes
          (otherwise it is a separate intent of its own, returned in ``unlinked``).
        """
        clauses = []
        # What S1 finds in the whole query is never cut: "bình nước lock&lock inox 600ml" is one
        # product, not "lock" and "lock inox 600ml".
        sp = self.spotter.spot(query, None)
        pieces = connectors.segments(
            query, [(m.start, m.end) for m in [*sp.matches, *sp.ambiguous]]
        )
        if has_named:
            pieces = self._split_contextual_with(pieces)
        spotted = [self.spotter.spot(piece, None) for piece in pieces]
        query_brands = {b for sp in spotted for m in sp.matches if m.kind == "brand" for b in m.ids}
        for number, (piece, spotting) in enumerate(zip(pieces, spotted, strict=True)):
            accented = surface(piece) != normalize(piece)
            if query_brands and connectors.has_negation(piece):
                # "PNJ nhưng không phải nhẫn kim cương": the spotter finds the brandless entity
                # "Nhẫn kim cương", but what is excluded is that type of the brand's products.
                # An entity of none of the query's brands is read as type words here.
                spotting = dataclasses.replace(
                    spotting,
                    matches=[
                        m
                        for m in spotting.matches
                        if m.kind != "entity" or self._entity_brands(m.ids) & query_brands
                    ],
                )
            request, _ = self._query_request(piece, spotting, accented)
            request.clauses = [number * 100 + c for c in request.clauses]
            brands = list(
                dict.fromkeys(b for m in spotting.matches if m.kind == "brand" for b in m.ids)
            )
            if not brands and not spotting.matches and request.include:
                for run in request.include:
                    for word in run:
                        line_brand = self.product_lines.get(normalize(word))
                        if line_brand and line_brand not in brands:
                            brands.append(line_brand)
            clauses.append((brands, bool(spotting.matches), request, accented, piece))
        own: dict[str, list[tuple[type_request.Request, bool]]] = defaultdict(list)
        lent: dict[str, list[tuple[type_request.Request, bool]]] = defaultdict(list)
        unlinked: list[tuple[type_request.Request, bool, str]] = []
        last_brands: list[str] = []
        for index, (brands, named, request, accented, piece) in enumerate(clauses):
            for brand in brands:
                own[brand].append((request, accented))
            if brands:
                last_brands = brands
                continue
            if named:
                continue  # the clause has an entity of its own ("..., trừ Maxxis Receptor")
            if request.exclude and not request.include:
                for brand in last_brands:
                    lent[brand].append((request, accented))
                continue
            if request.include:
                near = [
                    *last_brands,
                    *(
                        b
                        for i in (index - 1, index + 1)
                        if 0 <= i < len(clauses)
                        for b in clauses[i][0]
                    ),
                ]
                borrowed = False
                for brand in dict.fromkeys(near):
                    # Only a type the brand makes, read from its own products: "dây chuyền
                    # vàng" next to "nhẫn cưới Bvlgari" is jewellery, but not a Bvlgari ask.
                    # The type must be the head of the product's type: "máy in" next to
                    # "máy ảnh Canon" is not Canon's "Hộp mực máy in".
                    products = self._brand_products(brand)
                    if self._type_hits(products, request, accented, lexicon=False, head="only"):
                        lent[brand].append((request, accented))
                        borrowed = True
                if not borrowed:
                    unlinked.append((request, accented, piece))
        merged = {}
        for brand, items in own.items():
            borrowed = lent.get(brand, [])
            # A clause that asks for no type leaves the brand whole, unless another clause
            # says which of its products are meant.
            asked = all(r.include for r, _ in items) or any(r.include for r, _ in borrowed)
            everything = items + borrowed
            include = [run for r, _ in everything for run in r.include] if asked else []
            clauses_out = [r.clause_of(i) for r, _ in everything for i in range(len(r.include))]
            exclude = [run for r, _ in everything for run in r.exclude]
            anchor = [run for r, _ in everything for run in r.anchor]
            merged[brand] = (
                type_request.Request(include, exclude, clauses_out if asked else [], anchor),
                items[0][1],
            )
        return merged, unlinked

    def _generic_intents(
        self,
        plan: Plan,
        query: str,
        spotting: Spotting,
        unlinked: list[tuple[type_request.Request, bool, str]],
    ) -> None:
        """Resolve unlinked generic product-type clauses in a mixed multi-intent query (P3)."""
        if not self.product_types or not unlinked:
            return
        all_products = list(self.product_types)
        existing = set(plan.seeds) | set(plan.hops) | set(plan.anchors)
        hits: list[str] = []
        for req, accented, _ in unlinked:
            found = self._type_hits(all_products, req, accented, lexicon=False, catalogue=True)
            for eid in sorted(found):
                if eid not in existing and eid not in hits:
                    hits.append(eid)
        if hits:
            plan.generic_hits = hits

    def _mentions(
        self, request: type_request.Request, products: list[str]
    ) -> tuple[type_request.Request, set[str], set[str]]:
        """Brand products named in the runs by one of their aliases, and the runs without them.

        Within one brand an alias the global spotter suppresses as ambiguous ("vios", "magic
        mary") is safe. An alias that is also a product-type phrase of the brand ("lốp") is a
        type, not a name.
        """
        types = [self.product_types[p]["folded"] for p in products if p in self.product_types]
        index: dict[tuple[str, ...], set[str]] = defaultdict(set)
        for product in products:
            entity = self.entities.get(product) or {}
            names = {*entity.get("aliases", ()), normalize(entity.get("core") or "")}
            names |= {normalize(a) for a in self.short_aliases.get(product, ())}
            names |= {normalize(a) for a in self.review.aliases.get(product, ())}
            for name in names:
                words = tuple(name.split())
                if (
                    len("".join(words)) >= 3
                    and not all(w in type_request.FILLER_FOLDED for w in words)
                    and not any(type_request.contains(t, {words}) for t in types)
                ):
                    index[words].add(product)
        include, clauses, named_in = [], [], set()
        for i, run in enumerate(request.include):
            left, found = type_request.take_mentions([run], index)
            named_in |= found
            include += left
            clauses += [request.clause_of(i)] * len(left)
        exclude, named_out = type_request.take_mentions(request.exclude, index)
        anchor, named_anchor = type_request.take_mentions(request.anchor, index)
        named_in |= named_anchor
        return type_request.Request(include, exclude, clauses, anchor), named_in, named_out

    def _type_hits(
        self,
        products: list[str],
        request: type_request.Request,
        accented: bool,
        expand: bool = False,
        lexicon: bool = True,
        catalogue: bool = False,
        head: str = "prefer",
    ) -> set[str]:
        """Products of the requested type among ``products``.

        Each run hits the products whose ``product_type`` holds its longest matching phrase
        (``catalogue``: the stricter ``type_request.phrase_hits``, for the whole catalogue),
        at the head of the type when possible (``type_request.by_head``); with ``head="only"``
        nothing else, and no match on names.
        The runs of one clause narrow each other ("phụ tùng ... xe ... Air Blade" keeps the
        Air Blade parts, not every "xe"); when they share no product, the most specific run
        wins. Clauses add up. With ``expand`` the hits extend to their categories; without
        any hit, the categories the lexicon reads in the runs ("trang sức") decide.
        """
        key = "accented" if accented else "folded"
        typed = {p: self.product_types[p][key] for p in products if p in self.product_types}
        named = {p: self.product_types[p]["name_" + key] for p in typed}
        # Per run (strict hits, loose hits): loose ones also count the phrase anywhere in the
        # type, for runs that narrow each other ("xe" in "phụ tùng cho xe Honda Air Blade"
        # qualifies the Air Blade parts; alone it means the vehicles).
        by_clause: dict[int, list[tuple[set[str], set[str]]]] = defaultdict(list)
        for i, run in enumerate(request.include):
            if catalogue:
                hits = loose = type_request.phrase_hits(typed, run, accented)
            else:
                hits = type_request.longest_hits(typed, [run], accented, head="only")
                loose = (
                    hits if head == "only" else type_request.longest_hits(typed, [run], accented)
                )
                if not hits and head == "prefer" and not self._head_noun(run, accented):
                    # "ô tô" heads almost no type: "đồ Bosch cho ô tô" asks for the products
                    # it qualifies ("Bugi ô tô"). "máy in" mostly heads its types: Canon's
                    # "Hộp mực máy in" is not a printer.
                    hits = loose
            if (
                not hits
                and head != "only"
                and (
                    len(run) >= 2
                    or any(c.isdigit() for c in "".join(run))
                    or any(normalize(w) in self.product_lines for w in run)
                )
            ):
                # A product line in the names, whole ("Air Blade" in "Piston Honda Air Blade",
                # "Redmi" in "Redmi Note 11").
                lines = [normalize(w) for w in run if normalize(w) in self.product_lines]
                if lines:
                    grams = {(w,) for w in lines}
                    hits = {
                        p
                        for p in typed
                        if type_request.contains(self.product_types[p]["name_folded"], grams)
                    }
                else:
                    whole = tuple(run) if accented else tuple(normalize(w) for w in run)
                    hits = {
                        p for p, words in named.items() if type_request.contains(words, {whole})
                    }
                loose = loose | hits
            if hits:
                by_clause[request.clause_of(i)].append((hits, loose))
        direct: set[str] = set()
        for pairs in by_clause.values():
            shared = set.intersection(*(h for h, _ in pairs))
            if not shared and len(pairs) > 1:
                shared = set.intersection(*(loose for _, loose in pairs))
            direct |= shared or min((h for h, _ in pairs), key=len)
        categories = {self.product_types[p]["category"] for p in direct} if expand else set()
        if not direct and lexicon and self.lexicon is not None:
            for run in request.include:
                categories |= set(self.lexicon.detect(" ".join(run)).categories)
        categories.discard(None)
        return {
            p
            for p in products
            if p in direct or (self.product_types.get(p) or {}).get("category") in categories
        }

    def _head_noun(self, run: tuple[str, ...], accented: bool) -> bool:
        """Whether the phrase heads at least half of the catalogue types that hold it."""
        cache_key = (run, accented)
        cached = self._head_nouns.get(cache_key)
        if cached is not None:
            return cached
        types = self.catalogue_types["accented" if accented else "folded"]
        anywhere = type_request.longest_hits(types, [run], accented)
        heads = type_request.longest_hits(types, [run], accented, head="only")
        value = bool(heads) and 2 * len(heads) >= len(anywhere)
        with self._head_nouns_lock:
            return self._head_nouns.setdefault(cache_key, value)

    def _catalogue_categories(self, request: type_request.Request, accented: bool) -> set[str]:
        """Categories of the catalogue types the requested words name, or that the lexicon
        reads in them; empty for words that name no type ("xịn", "giá rẻ", "chính hãng")."""
        types = self.catalogue_types["accented" if accented else "folded"]
        categories: set[str] = set()
        for run in request.include:
            hits = type_request.phrase_hits(types, run, accented, head_word=False)
            categories |= {self.product_types[p]["category"] for p in hits}
            if self.lexicon is not None:
                categories |= set(self.lexicon.detect(" ".join(run)).categories)
        return categories - {None}

    def _narrow(
        self,
        plan: Plan,
        brand: str,
        products: list[str],
        request: type_request.Request,
        accented: bool,
    ) -> tuple[list[str], list[str]]:
        """(products the query asks for, products it excludes) among a brand's products.

        1. Names: brand products named in the request ("Magic Mary", "Vios") are excluded
           when they sit in an exclusion phrase, or when the query asks for "other" ones.
        2. Requested type: products whose ``product_type`` holds the phrase, extended to
           their categories ("túi" -> Túi du lịch -> the brand's other bags).
        3. Excluded type: products whose ``product_type`` (or name) holds the phrase, else
           the products of the category the lexicon reads in it ("trừ phụ tùng ô tô").
        Nothing is narrowed when it would leave no product or change nothing, except when the
        requested type exists in the catalogue but not in the brand ("điện thoại Samsung"
        without a Samsung phone): the brand then has no product to show (status "absent").
        """
        if not self.settings.type_filter or not self.product_types:
            return products, []
        if not (request or request.anchor):
            return products, []
        request, named_in, named_out = self._mentions(request, products)
        include, exclude = request.include, request.exclude
        anchor_hits: set[str] = set()
        if request.anchor and not named_in:
            anchor_hits = self._type_hits(
                products,
                type_request.Request(request.anchor, [], list(range(len(request.anchor)))),
                accented,
                lexicon=False,
            )
            if 0 < len(anchor_hits) < len(products):
                for eid in sorted(anchor_hits):
                    if eid not in plan.origin_ids:
                        plan.origin_ids.append(eid)
            else:
                anchor_hits = set()
        info = {
            "brand": self.brands[brand]["name"] if brand in self.brands else brand,
            "include": [" ".join(run) for run in include],
            "exclude": [" ".join(run) for run in exclude],
            "named": [self.entities[p]["name"] for p in sorted(named_in | named_out | anchor_hits)],
            "of": len(products),
            "kept": len(products),
            "status": "none",
        }
        kept = list(products)
        spotted = {self.review.canonical(e) for e in plan.seeds}
        named_away = set(named_out) | (
            (set(named_in) | anchor_hits | spotted) if plan.negation else set()
        )
        if include:
            # The type is read on the products the query leaves: in "Canon còn máy ảnh nào
            # khác ngoài PowerShot" the excluded PowerShot is the only "Máy ảnh ..." type.
            remaining = [p for p in kept if p not in named_away] or kept
            chosen = self._type_hits(remaining, request, accented, expand=self.settings.type_expand)
            info["status"] = "no_match" if not chosen else "no_narrowing"
            if not chosen and (categories := self._catalogue_categories(request, accented)):
                # The type exists in the catalogue: keep the brand's products of its category
                # ("máy công trình" -> Komatsu's dump truck), or none ("điện thoại Samsung").
                chosen = {
                    p
                    for p in remaining
                    if (self.product_types.get(p) or {}).get("category") in categories
                }
                if not chosen:
                    kept, info["status"] = [], "absent"
            if 0 < len(chosen) < len(remaining):
                # Excluded products stay until the exclusion step drops them as anchors.
                kept = [p for p in kept if p in chosen or p in named_away]
                info["status"] = "filtered"
        out = set(named_away)
        if exclude:
            # Every excluded phrase counts on its own: one clause per run.
            out |= self._type_hits(
                kept, type_request.Request(exclude, [], list(range(len(exclude)))), accented
            )
            key = "name_accented" if accented else "name_folded"
            # A multi-word or numbered phrase of a name identifies one product ("Pegasus 40").
            out |= type_request.longest_hits(
                {p: self.product_types[p][key] for p in kept if p in self.product_types},
                [run for run in exclude if len(run) >= 2 or any(c.isdigit() for c in "".join(run))],
                accented,
            )
        out &= set(kept)
        dropped: list[str] = []
        if 0 < len(out) < len(kept):
            dropped = [p for p in kept if p in out]
            kept = [p for p in kept if p not in out]
            info["status"] = "filtered"
        if request or dropped:
            info["kept"] = len(kept)
            plan.type_requests.append(info)
        return kept, dropped

    def _category_intent(self, plan: Plan, query: str, spotting: Spotting) -> None:
        """Category/tier cue of a query that names no entity. It never lifts the OOS gate."""
        if plan.out_of_scope:
            # The gate found the query far from every entity card; a cue must not override it
            # ("lời bài hát Nối vòng tay lớn" contains the jewelry cue "vòng tay").
            return
        protected = [(m.start, m.end) for m in [*spotting.matches, *spotting.ambiguous]]
        parts = (
            connectors.segments(query, protected) if self.settings.segment_categories else [query]
        )
        if len(parts) >= 2:
            # Each part gets its own cue and its own nearest cards: voting over the whole
            # query lets one object outvote the others ("tai nghe và chuột máy tính").
            vectors = (
                self.encoder.encode(parts) if self.encoder is not None else [None] * len(parts)
            )
            found = [
                (
                    part,
                    *self._segment_intent(
                        part, self.spotter.entity_dense @ vector if vector is not None else None
                    ),
                )
                for part, vector in zip(parts, vectors, strict=True)
            ]
        else:
            found = [(query, *self._segment_intent(query, spotting.entity_scores))]
        useful = [(part, intent, source) for part, intent, source in found if intent]
        if not useful:
            return
        merged = CategoryIntent()
        for _, intent, _ in useful:
            merged.matches += intent.matches
            merged.categories += [c for c in intent.categories if c not in merged.categories]
            merged.tiers += [t for t in intent.tiers if t not in merged.tiers]
            merged.ignored_tiers += intent.ignored_tiers
        sources = {source for _, intent, source in useful if intent.categories}
        plan.category = merged
        plan.category_source = (
            (sources.pop() if len(sources) == 1 else "mixed") if sources else None
        )
        if len(found) >= 2:
            plan.category_segments = [
                {"text": part, "categories": intent.categories, "tiers": intent.tiers}
                for part, intent, _ in found
            ]
            groups = [intent.categories[0] for _, intent, _ in useful if intent.categories]
            if len(set(groups)) >= 2:
                plan.category_groups = list(dict.fromkeys(groups))

        def _part_pure_category(part_text: str, intent: CategoryIntent) -> bool:
            if not intent.categories or not intent.matches:
                return False
            rem = normalize(part_text)
            for m in sorted(intent.matches, key=lambda x: -len(x["text"])):
                if m.get("share", 0.0) >= 0.9:
                    rem = re.sub(rf"\b{re.escape(normalize(m['text']))}\b", " ", rem)
            rem_words = [w for w in rem.split() if w not in ASKING_PREFIX_FOLDED]
            return len(rem_words) == 0

        if all(_part_pure_category(part, intent) for part, intent, _ in found):
            plan.pure_category = True
            if len(found) >= 2 and not plan.intents:
                plan.intents = 1
        # When a segment explicitly asks for a material ("đồ thờ cúng bằng đồng"), penalise
        # entities of that segment's category whose known material conflicts ("gốm sứ", "đá", "gỗ").
        for part, intent, _ in useful:
            req_mat = query_material(part)
            if not req_mat or not intent.categories:
                continue
            cat_set = set(intent.categories)
            has_matching = any(
                (self.product_types.get(eid) or {}).get("category") in cat_set
                and self.enrichment.materials.get(eid) == req_mat
                for eid in self.product_types
            )
            if not has_matching:
                continue
            for eid, info in self.product_types.items():
                if info.get("category") in cat_set:
                    known_mat = self.enrichment.materials.get(eid)
                    if known_mat and known_mat != req_mat and eid not in plan.anchors:
                        plan.anchors.append(eid)

    def _exact_product_type_hits(
        self, query: str, accented: bool, scope: frozenset[str] | None
    ) -> list[str]:
        """Entities whose ``product_type`` matches the query verbatim ('máy phân tích khí
        máu'), when the type is specific enough (2+ words, <= 12 products)."""
        if not self.product_types or has_visual_attribute(query):
            return []
        words = (surface(query) if accented else normalize(query)).split()
        asking = ASKING_PREFIX_ACCENTED if accented else ASKING_PREFIX_FOLDED
        start = 0
        while start < len(words) - 1 and words[start] in asking:
            start += 1
        target = tuple(words[start:])
        if len(target) < 2:
            return []
        key = "accented" if accented else "folded"
        matches = [
            eid
            for eid, info in self.product_types.items()
            if info[key] == target and eid in self.entities and (scope is None or eid in scope)
        ]
        return matches if 1 <= len(matches) <= 12 else []

    def _segment_intent(self, text: str, scores) -> tuple[CategoryIntent, str]:
        s = self.settings
        intent, source = self.lexicon.detect(text), "lexicon"
        surf = surface(text)
        if (
            intent.categories
            and re.match(r"^(?:thuốc|dược phẩm|đông dược)\b", surf)
            and not any(
                re.search(rf"\b{re.escape(t)}\b", surf) for t in condition.NOT_HUMAN_MEDICINE
            )
        ):
            # Prevent "bón" in "thuốc táo bón" from matching agri.chemical (fertilizers).
            intent.categories = [c for c in intent.categories if c.startswith("drug.")]
            intent.matches = [m for m in intent.matches if m["category"].startswith("drug.")]
        votes, similarity = {}, 0.0
        if scores is not None:
            votes, similarity = knn_votes(scores, self.entity_category)
        if intent.categories and votes:
            # A lexicon cue must be backed by the entity cards nearest to the text: a phrase
            # such as "huyết áp" is also in drug names, which the cards disagree with. When
            # the cards form no majority (< 0.5), a pure lexicon cue (share 1.0) is kept.
            top_vote = max(votes.values()) if votes else 0.0
            pure = {m["category"] for m in intent.matches if m.get("share", 0.0) >= 1.0}
            kept = [
                c
                for c in intent.categories
                if votes.get(c, 0.0) >= s.lexicon_min_share or (c in pure and top_vote < 0.5)
            ]
            intent.matches = [m for m in intent.matches if m["category"] in kept]
            intent.categories = kept
        if not intent.categories and votes and similarity >= s.knn_min_sim:
            category, share = max(votes.items(), key=lambda item: item[1])
            if share >= s.knn_min_share:
                intent.categories, source = [category], "knn"
                intent.matches = [
                    {"text": text, "category": category, "support": 0, "share": round(share, 3)}
                ]
        return intent, source

    def _trace(self, plan: Plan, brand_filter: str | None) -> dict:
        relation = bool(plan.relation or plan.value_ids)
        rel_name = plan.relation_name or ("MADE_BY" if relation else None)
        targets = set(plan.hops)
        values = []
        for value_id in plan.value_ids:
            if value_id in self.brands:
                edges = self.by_brand[value_id]
                values.append(
                    {
                        "id": value_id,
                        "label": self.brands[value_id]["name"],
                        "kind": "Brand",
                        "origin_edges": [
                            self._edge_trace(e, value_id)
                            for e in self.review.indexed_ids(plan.origin_ids)
                            if (e, value_id) in self.brand_edges
                        ],
                        "target_edges": [
                            self._edge_trace(e, value_id)
                            for e in edges
                            if self.review.canonical(e) in targets
                        ],
                    }
                )
            elif value_id in self.enrichment.nodes and rel_name:
                node = self.enrichment.nodes[value_id]
                node_rel = KIND_TO_REL.get(node["kind"], rel_name)
                edges = self.enrichment.by_node.get((node_rel, value_id), [])
                values.append(
                    {
                        "id": value_id,
                        "label": node["label"],
                        "kind": node["kind"],
                        "origin_edges": [
                            self._enriched_edge_trace(node_rel, e, value_id)
                            for e in plan.origin_ids
                            if (node_rel, e, value_id) in self.enrichment.edges
                        ],
                        "target_edges": [
                            self._enriched_edge_trace(node_rel, e, value_id)
                            for e in edges
                            if self.review.canonical(e) in targets
                            and (node_rel, e, value_id) in self.enrichment.edges
                        ],
                    }
                )
        return {
            "version": 1,
            "relation": rel_name if relation else None,
            "cue": plan.relation_cue,
            "mode": (
                "shared_value"
                if plan.relation and plan.origin_ids
                else "value_filter"
                if plan.value_ids
                else None
            ),
            "origins": [
                self._entity_ref(e)
                for e in (
                    plan.origin_ids
                    or plan.seeds
                    or (plan.anchors if plan.negation or plan.relation else [])
                )
            ],
            "values": values,
            "targets": [self._entity_ref(e) for e in dict.fromkeys(plan.hops)],
            "excluded": [self._entity_ref(e) for e in plan.anchors],
            "brand_filter": (
                {
                    "id": brand_filter,
                    "label": self.brands.get(brand_filter, {}).get("name", brand_filter),
                }
                if brand_filter
                else None
            ),
            "unsupported_cues": plan.unsupported_cues,
            "negation": self._negation_trace(plan),
            "category": self._category_trace(plan),
            "type_requests": plan.type_requests,
            "without": plan.without,
            "status": (
                "clarification"
                if plan.clarification is not None
                else "out_of_scope"
                if plan.out_of_scope
                else "expanded"
                if plan.hops
                else "no_target"
                if plan.value_ids or plan.without is not None
                else "no_edge"
                if relation and plan.origin_ids
                else "no_origin"
                if relation
                else "unsupported_relation"
                if plan.unsupported_cues
                else "category"
                if plan.category and plan.category.categories
                else "content"
            ),
        }

    def _category_trace(self, plan: Plan) -> dict | None:
        intent = plan.category
        if intent is None:
            return None
        return {
            "source": plan.category_source,
            "categories": [
                {"id": c, "label": self.category_names.get(c, c)} for c in intent.categories
            ],
            "matches": intent.matches,
            "tiers": intent.tiers,
            "ignored_tiers": intent.ignored_tiers,
            "segments": plan.category_segments,
            "groups": plan.category_groups,
        }

    @staticmethod
    def _negation_trace(plan: Plan) -> dict | None:
        """Whether "ngoài/trừ/khác" removed anything, and why not when it did not."""
        if plan.negation_cue is None:
            return None
        if plan.anchors:
            reason = None
        elif plan.clarification is not None or plan.out_of_scope:
            reason = "not_searched"
        elif not (plan.seeds or plan.origin_ids):
            reason = "no_origin"
        else:
            # Exclusion needs graph targets to exclude from; without them the named entity
            # is searched (and boosted) as an ordinary seed.
            reason = "no_targets"
        trace = {"cue": plan.negation_cue, "applied": reason is None, "reason": reason}
        if plan.unapplied_exclusions:
            trace["unapplied"] = plan.unapplied_exclusions
        return trace

    def _entity_ref(self, entity_id: str) -> dict:
        return {"id": entity_id, "label": self.entities[entity_id]["name"]}

    def _edge_trace(self, entity_id: str, brand_id: str) -> dict:
        edge = self.brand_edges[entity_id, brand_id]
        entity = self._entity_ref(entity_id)
        # The silver builder always matches the name. A source such as "jsonld+name"
        # describes the brand vocabulary, so it is not evidence from this entity's page.
        return {
            "entity_id": self.review.canonical(entity_id),
            "source_entity_id": entity_id,
            "source": edge.get("source"),
            "confidence": edge.get("confidence"),
            "reviewed": edge.get("reviewed", False),
            "evidence": [{"field": "name", "text": entity["label"]}],
        }

    def _enriched_edge_trace(self, rel: str, entity_id: str, value_id: str) -> dict:
        edge = self.enrichment.edges[rel, entity_id, value_id]
        entity = self._entity_ref(entity_id)
        return {
            "entity_id": self.review.canonical(entity_id),
            "source_entity_id": entity_id,
            "source": edge.get("source"),
            "confidence": edge.get("confidence"),
            "reviewed": edge["reviewed"],
            "evidence": [{"field": "name", "text": entity["label"]}],
        }

    def _restrict(self, plan: Plan, scope: frozenset[str]) -> list[str]:
        """Keep only the plan's targets inside ``scope``; returns the named products left out,
        so the caller can say they belong to another section."""

        def keep(ids: list[str]) -> list[str]:
            return [e for e in ids if self.review.canonical(e) in scope]

        outside = [self.review.canonical(e) for e in plan.seeds]
        outside = [e for e in dict.fromkeys(outside) if e not in scope]
        had_hops = bool(plan.hops)
        plan.seeds, plan.hops = keep(plan.seeds), keep(plan.hops)
        plan.generic_hits = keep(plan.generic_hits)
        if plan.relation and had_hops and not plan.hops:
            plan.no_target = True  # "cùng hoạt chất với X": nothing in this section shares it
        if plan.clarification:
            kept = []
            for item in plan.clarification:
                options = [o for o in item["options"] if keep([o["entity_id"]])]
                if len(options) >= 2:
                    kept.append({**item, "options": options})
            plan.clarification = kept or None
        if outside and not plan.dense_seed:
            if not (plan.seeds or plan.hops or plan.generic_hits):
                # The query names a product of another section and nothing else: content
                # search here would only list unrelated products.
                plan.no_target = True
        return [self.entities[e]["name"] for e in outside if e in self.entities]

    # ---- S3 ------------------------------------------------------------------------------
    def search(
        self,
        query: str,
        brand_id: str | None = None,
        with_similarity: bool = False,
        scope: frozenset[str] | None = None,
        products: int = 10,
        per_product: int = 3,
        with_branch_scores: bool = False,
    ) -> dict:
        """Run the one search path. ``with_similarity`` adds the exact query-to-result cosines
        (``hit["similarity"]``) for display: the text one always, the image one only when the
        query already needed the SigLIP2 vector (else ``image_similarity`` gives it later).
        ``with_branch_scores`` replays each prefetch channel to show its scores and ranks in
        the trace: a second request that no result depends on.

        ``scope`` (canonical entity ids) limits the search to those products, for a section of
        the catalogue such as medicines. The ranking is then by product: up to ``products`` of
        them with ``per_product`` images each, instead of ``top_k`` images."""
        s = self.settings
        limit = s.top_k if scope is None else products * per_product
        timings: dict[str, float] = {}
        started = time.perf_counter()

        tick = time.perf_counter()
        vector = self.encoder.encode([query])[0]
        timings["embed_query"] = _ms(tick)

        tick = time.perf_counter()
        spotting = self.spotter.spot(query, vector)
        timings["s1_spotting"] = _ms(tick)

        tick = time.perf_counter()
        plan = self.plan(query, spotting, scope)
        outside = self._restrict(plan, scope) if scope is not None else []
        timings["s2_expand"] = _ms(tick)

        hits: list[dict] = []
        grouped = False
        img_vector = None
        channels = dict.fromkeys(
            ("dense", "sparse", "graph_prefetch", "graph", "category", "img"), "inactive"
        )
        searchable = scope is None or bool(scope)
        if (
            searchable
            and not plan.out_of_scope
            and plan.clarification is None
            and not plan.no_target
        ):
            all_hops = list(dict.fromkeys([*plan.hops, *plan.generic_hits]))
            multi_pure_cat = plan.pure_category and len(plan.category_segments) >= 2
            boosts = EntityBoosts(
                seeds=self.review.indexed_ids(plan.seeds),
                hops=self.review.indexed_ids(all_hops),
                anchors=self.review.indexed_ids(plan.anchors),
                w_seed=s.w_dense_seed if plan.dense_seed else s.w_seed,
                w_hop=s.w_hop if plan.seeds else s.w_seed,
                w_anchor=s.w_anchor,
                categories=plan.category.categories if plan.category else [],
                tiers=plan.category.tiers if plan.category else [],
                w_category=max(s.w_category, 1.0) if multi_pure_cat else s.w_category,
                w_tier=s.w_tier,
                category_prefetch=s.category_prefetch or multi_pure_cat,
                graph_prefetch=s.graph_prefetch,
                category_groups=plan.category_groups if s.group_prefetch else [],
            )
            request = build_request(
                vector.tolist(),
                lexical.query_vector(query),
                boosts,
                depth=s.depth,
                filter_brand=brand_id,
                blocked_assets=self.review.blocked_assets,
            )
            if scope is not None:
                request = restrict_request(request, self.review.indexed_ids(sorted(scope)))
            unscoped_grouped = (
                plan.intents >= 2
                or bool(plan.hops)
                or bool(plan.generic_hits)
                or len(plan.category_groups) >= 2
                or multi_pure_cat
            )
            grouped = scope is not None or unscoped_grouped
            # Fusion was tuned on queries about one object. One image vector for "A và B" leans
            # to one of them, and the ranking then loses the other part (category-v1 multi:
            # all intents 0.80 -> 0.67 with fusion), so a query of several parts stays on text.
            spans = [(m.start, m.end) for m in [*spotting.matches, *spotting.ambiguous]]
            one_part = len(connectors.segments(query, spans)) < 2
            use_fusion = (
                s.visual_fusion
                and (scope is None or (s.scoped_fusion and has_visual_attribute(query)))
                and self.fusion is not None
                and self.image_encoder is not None
                and one_part
                and not unscoped_grouped
                and not plan.seeds
                and not all_hops
                and not plan.anchors
                and not plan.value_ids
                and not brand_id
                and not (plan.category and plan.category.tiers)
            )
            img_vector = None
            if use_fusion:
                tick = time.perf_counter()
                img_vector = self.image_encoder.encode([query])[0]
                timings["embed_image"] = _ms(tick)
            tie_score = self._doc_tie_scorer(vector)
            tick = time.perf_counter()
            # The diagnostics, when asked for, run beside the ranker.
            with ThreadPoolExecutor(max_workers=1) as executor:
                pending = (
                    executor.submit(branch_scores, self.client, self.collection, request)
                    if with_branch_scores
                    else None
                )
                if scope is None:
                    points = self._rank(
                        plan, grouped, request, use_fusion=use_fusion, tie_score=tie_score
                    )
                else:
                    points = self._rank_products(
                        plan, request, products, per_product, tie_score=tie_score
                    )
                timings["qdrant"] = _ms(tick)
                scores: dict = {}
                if pending is not None:
                    try:
                        scores = pending.result()
                    except ApiException:
                        scores = {}
                    timings["qdrant_with_trace"] = _ms(tick)
            img_scores_by_asset: dict[str, float] = {}
            if (
                use_fusion
                and not has_visual_attribute(query)
                and not self._image_agrees(points, img_vector)
            ):
                # The text ranking as it is without fusion: its first page.
                use_fusion, points = False, points[: s.top_k]
            if use_fusion and img_vector is not None:
                points, img_scores_by_asset = self._fuse_visual(
                    query,
                    vector,
                    img_vector,
                    points,
                    boosts,
                    scope=scope,
                    products=products,
                    per_product=per_product,
                )
            for name in ("dense", "sparse", "graph_prefetch"):
                if name != "graph_prefetch" or (boosts.targets() and boosts.graph_prefetch):
                    if not with_branch_scores:
                        channels[name] = "not_requested"
                    else:
                        channels[name] = "ready" if name in scores else "unavailable"
            channels["graph"] = "ready" if boosts.targets() or boosts.anchors else "inactive"
            category_on = bool(boosts.categories or boosts.tiers)
            channels["category"] = "ready" if category_on else "inactive"
            channels["img"] = "ready" if use_fusion else "inactive"
            seen: set[str] = set()
            for point in points:
                payload = point.payload
                asset_id = payload["asset_id"]
                entity_ids = self.review.result_ids(asset_id, payload["entity_ids"])
                if asset_id in seen or not entity_ids:
                    continue
                seen.add(asset_id)
                adjustment = boosts.score(payload["entity_ids"])
                category_adjustment = boosts.category_score(
                    payload.get("categories") or [], payload.get("market_tiers") or []
                )
                point_id_str = str(point.id)
                parts = {
                    name: scores.get(name, {}).get(point_id_str)
                    for name in ("dense", "sparse", "graph_prefetch")
                }
                img_val = img_scores_by_asset.get(asset_id)
                parts.update(
                    graph=adjustment if channels["graph"] == "ready" else None,
                    category=category_adjustment if category_on else None,
                    img=round(float(img_val), 4) if img_val is not None else None,
                    rrf=point.score - adjustment - category_adjustment,
                )
                hits.append(
                    {
                        "asset_id": asset_id,
                        "score": point.score,
                        "scores": parts,
                        # image_path, page_title, domain... come from memory: the rank query
                        # fetches only RANK_PAYLOAD, so the response stays small.
                        **_public({**self.payloads.get(asset_id, {}), **payload}),
                        "entity_ids": entity_ids,
                    }
                )
                if len(hits) == limit:
                    break
        if with_similarity and hits:
            tick = time.perf_counter()
            self._attach_similarity(query, vector, img_vector, hits)
            timings["similarity"] = _ms(tick)
        trace = self._trace(plan, brand_id)
        trace["channels"] = channels
        timings["total"] = _ms(started)
        return {
            "query": query,
            "results": hits,
            "out_of_scope": plan.out_of_scope,
            "clarification": plan.clarification,
            "outside_scope": outside,
            "plan": {
                "seeds": plan.seeds,
                "hops": len(plan.hops),
                "anchors": plan.anchors,
                "relation": plan.relation,
                "negation": plan.negation,
                "dense_seed": plan.dense_seed,
                "grouped": grouped,
                "matches": [m.__dict__ for m in spotting.matches],
                "seed_names": [self.entities[e]["name"] for e in plan.seeds + plan.anchors],
            },
            "timings": timings,
            "trace": trace,
            "origin_answer": self.origin_answer(query, plan),
            "drug_redirect": plan.drug_redirect,
            "cache": {"embedding": False, "result": False},
            "graph_fingerprint": self.graph["fingerprint"],
        }

    def _attach_similarity(
        self, query: str, text_vector: np.ndarray, img_vector: np.ndarray | None, hits: list[dict]
    ) -> None:
        """Exact cosines of the query against every hit, from the in-memory doc and image
        matrices. Both sides are L2-normalised, so the dot product is the cosine. The image
        cosine needs the query's SigLIP2 vector: only the one fusion already made is used.
        Without the image artifacts (no fusion) nothing is attached."""
        if self.fusion is None:
            return
        for hit in hits:
            row = self.fusion.row.get(hit["asset_id"])
            if row is None:
                continue
            hit["similarity"] = {
                "text": round(float(self.fusion.doc[row] @ text_vector), 4),
                "image": (
                    round(float(self.fusion.img[row] @ img_vector), 4)
                    if img_vector is not None
                    else None
                ),
            }

    def image_similarity(self, query: str, asset_ids: list[str]) -> dict[str, float | None]:
        """The SigLIP2 cosine of the query against each image, None for an image without a
        vector. Asked for when a result is opened, not on every search."""
        if self.fusion is None or self.image_encoder is None:
            return dict.fromkeys(asset_ids)
        vector = self.image_encoder.encode([query])[0]
        rows = {asset_id: self.fusion.row.get(asset_id) for asset_id in asset_ids}
        return {
            asset_id: None if row is None else round(float(self.fusion.img[row] @ vector), 4)
            for asset_id, row in rows.items()
        }

    def _doc_tie_scorer(self, text_vector: np.ndarray | None) -> Callable[[object], float] | None:
        """Exact query-to-doc cosine for breaking RRF ties deterministically, when available."""
        if self.fusion is None or text_vector is None:
            return None
        doc = self.fusion.doc
        rows = self.fusion.row

        def score(hit: object) -> float:
            payload = getattr(hit, "payload", None) or {}
            row = rows.get(payload.get("asset_id"))
            return float(doc[row] @ text_vector) if row is not None else -2.0

        return score

    def _image_agrees(self, points: list, img_vector: np.ndarray) -> bool:
        """Whether the image channel looks for the kind of goods the text channel found: the
        share of its best images whose category the text channel's first page also holds
        reaches ``fusion_agreement``. Without category labels there is nothing to compare."""
        s = self.settings
        if s.fusion_agreement <= 0 or self.lexicon is None:
            return True

        def kinds(asset_id: str) -> set[str]:
            return set((self.payloads.get(asset_id) or {}).get("categories") or [])

        found = set().union(*(kinds(p.payload["asset_id"]) for p in points[: s.top_k]))
        blocked = set(self.review.blocked_assets)
        looks = [
            a for a in self.fusion.img_top(img_vector, s.top_k + len(blocked)) if a not in blocked
        ][: s.top_k]
        return not looks or sum(bool(kinds(a) & found) for a in looks) >= (
            s.fusion_agreement * len(looks) - 1e-9
        )

    def _scope_fusion_rows(
        self, scope: frozenset[str], blocked: set[str], by_asset: dict[str, object]
    ) -> np.ndarray:
        """Row indices of ``self.fusion`` whose canonical entities belong to ``scope``."""
        if self.fusion is None:
            return np.empty(0, dtype=np.int64)
        rows: list[int] = []
        for asset_id, row in self.fusion.row.items():
            if asset_id in blocked:
                continue
            orig = by_asset.get(asset_id)
            payload = (orig.payload if orig is not None else None) or self.payloads.get(asset_id)
            if not payload:
                continue
            eids = self.review.result_ids(asset_id, payload.get("entity_ids") or [])
            if scope.intersection(eids):
                rows.append(row)
        return np.asarray(rows, dtype=np.int64)

    def _fuse_visual(
        self,
        query: str,
        text_vector: np.ndarray,
        img_vector: np.ndarray,
        points: list,
        boosts: EntityBoosts,
        *,
        scope: frozenset[str] | None = None,
        products: int = 10,
        per_product: int = 3,
    ) -> tuple[list, dict[str, float]]:
        """Re-rank content/category candidates with VisualFusion (bge-m3 + SigLIP2)."""
        from types import SimpleNamespace

        s = self.settings
        blocked = set(self.review.blocked_assets)
        by_asset = {
            p.payload["asset_id"]: p
            for p in points
            if p.payload and p.payload.get("asset_id") and p.payload["asset_id"] not in blocked
        }
        allowed_rows = (
            self._scope_fusion_rows(scope, blocked, by_asset) if scope is not None else None
        )
        text_ids = list(by_asset)[: self.fusion.settings.text_candidates]
        cands = [
            a
            for a in self.fusion.candidates(text_ids, img_vector, allowed_rows=allowed_rows)
            if a not in blocked
        ]
        if not cands:
            return points, {}
        text_scores, img_scores = self.fusion.scores(cands, text_vector, img_vector)
        fused = fuse(text_scores, img_scores, self.fusion.alpha(query))
        if boosts.categories or boosts.tiers:
            bonuses = np.array(
                [
                    boosts.category_score(
                        (by_asset[a].payload if a in by_asset else self.payloads.get(a) or {}).get(
                            "categories"
                        )
                        or [],
                        (by_asset[a].payload if a in by_asset else self.payloads.get(a) or {}).get(
                            "market_tiers"
                        )
                        or [],
                    )
                    for a in cands
                ],
                dtype=np.float32,
            )
            fused = fused + bonuses
        order = np.argsort(-fused, kind="stable")
        cap = max(s.top_k * 2, products * per_product * 2) if scope is not None else s.top_k * 2
        missing = [
            cands[i]
            for i in order[:cap]
            if cands[i] not in by_asset and cands[i] not in self.payloads
        ]
        if missing and self.client is not None:
            try:
                fetched = self.client.retrieve(
                    self.collection, [point_id(a) for a in missing], with_payload=True
                )
                for p in fetched:
                    if p.payload and p.payload.get("asset_id"):
                        by_asset[p.payload["asset_id"]] = p
            except Exception:
                pass
        out_points = []
        img_map: dict[str, float] = {}
        per_entity: dict[str, int] = defaultdict(int)
        seen_entities: set[str] = set()
        for idx in order:
            asset_id = cands[idx]
            score_val = float(fused[idx])
            img_map[asset_id] = float(img_scores[idx])
            payload = (
                by_asset[asset_id].payload if asset_id in by_asset else self.payloads.get(asset_id)
            )
            if not payload:
                continue
            if scope is not None:
                in_scope = [
                    e
                    for e in self.review.result_ids(asset_id, payload.get("entity_ids") or [])
                    if e in scope
                ]
                if not in_scope:
                    continue
                owner = in_scope[0]
                if owner not in seen_entities and len(seen_entities) >= products:
                    continue
                if per_entity[owner] >= per_product:
                    continue
                seen_entities.add(owner)
                per_entity[owner] += 1
            point_obj = (
                SimpleNamespace(id=by_asset[asset_id].id, score=score_val, payload=payload)
                if asset_id in by_asset
                else SimpleNamespace(id=point_id(asset_id), score=score_val, payload=payload)
            )
            out_points.append(point_obj)
            if len(out_points) >= cap:
                break
        return out_points, img_map

    def _rank(
        self,
        plan: Plan,
        grouped: bool,
        request: dict,
        use_fusion: bool = False,
        tie_score: Callable[[object], float] | None = None,
    ) -> list:
        s = self.settings
        if not grouped:
            # Fetched past the cut so that ties at the cut are settled here, not by Qdrant.
            limit = (
                max(s.top_k, self.fusion.settings.text_candidates)
                if use_fusion and self.fusion is not None
                else s.top_k * 2
            )
            result = self.client.query_points(
                self.collection, limit=limit, with_payload=RANK_PAYLOAD, **request
            )
            points = _sort_tied_points(result.points, tie_score)
            # Cut before filtering: a result _related drops must not be replaced from below
            # the cut, where a named drug was filled with unrelated drugs of its category.
            return self._related(plan, points if use_fusion else points[: s.top_k])
        has_targets = bool(plan.hops or plan.seeds or plan.generic_hits)
        if not has_targets and len(plan.category_groups) >= 2:
            size = max(1, s.top_k // len(plan.category_groups))
            groups = self._query_groups(request, "categories", size, tie_score)
            return merge_groups(groups, str, size, set(plan.category_groups), tie_score=tie_score)
        primary_targets = {self.review.canonical(e) for e in plan.seeds + plan.hops}
        secondary_targets = {self.review.canonical(e) for e in plan.generic_hits} - primary_targets
        if primary_targets and secondary_targets:
            # Mixed query ("Kindle Paperwhite và tai nghe", "nhẫn cưới Bvlgari và dây chuyền
            # vàng"): a fair share of top-k for the named/brand targets, the rest for generic hits.
            share = max(1, s.top_k // max(2, plan.intents))
            primary_quota = s.top_k - share
            size = max(
                s.min_group_size,
                min(primary_quota, math.ceil(primary_quota / len(primary_targets))),
            )
            groups = self._query_groups(request, "entity_ids", size, tie_score)
            first = merge_groups(
                groups,
                self.review.canonical,
                size,
                primary_targets,
                only_targets=True,
                tie_score=tie_score,
            )[:primary_quota]
            second_size = min(
                s.top_k - len(first),
                max(s.min_group_size, math.ceil((s.top_k - len(first)) / len(secondary_targets))),
            )
            second = merge_groups(
                groups,
                self.review.canonical,
                second_size,
                secondary_targets,
                only_targets=True,
                tie_score=tie_score,
            )
            used = {str(h.id) for h in first}
            combined = first + [h for h in second if str(h.id) not in used]
            return self._related(plan, combined)
        if plan.hops:
            # Spread top-k over the graph targets, including when a brand has few products.
            targets = len(set(plan.seeds) | set(plan.hops))
            size = min(s.top_k, max(s.min_group_size, math.ceil(s.top_k / targets)))
        elif not plan.intents:
            size = s.min_group_size
        else:
            size = max(1, s.top_k // plan.intents)
        # Payload entity_ids are the corpus ids, so an entity merged by SAME_AS comes back as
        # several groups and would take several intent slots. Over-fetch groups, then merge
        # them by canonical id and cap each merged group at the same size.
        groups = self._query_groups(request, "entity_ids", size, tie_score)
        targets = {self.review.canonical(e) for e in plan.seeds + plan.hops + plan.generic_hits}
        return self._related(
            plan,
            merge_groups(groups, self.review.canonical, size, targets, tie_score=tie_score),
        )

    def _query_groups(
        self,
        request: dict,
        group_by: str,
        size: int,
        tie_score: Callable[[object], float] | None = None,
    ) -> list:
        """The first ``top_k * GROUP_OVERFETCH`` groups of the ranked candidates by payload
        ``group_by``, best group first, up to ``size`` hits each: what ``query_points_groups``
        returns, from flat queries. The first query finds the groups and their order; like
        Qdrant, groups short of ``size`` are then filled from a query limited to them (one more
        round trip, only when a group is short)."""
        s = self.settings
        limit = s.top_k * GROUP_OVERFETCH
        if not s.flat_groups:
            return self.client.query_points_groups(
                self.collection,
                group_by=group_by,
                limit=limit,
                group_size=size,
                with_payload=RANK_PAYLOAD,
                **request,
            ).groups
        _, pool = uncut_request(request)
        result = self.client.query_points(
            self.collection, limit=pool, with_payload=RANK_PAYLOAD, **request
        )
        points = _sort_tied_points(result.points, tie_score)
        groups = group_by_entity(points, size, key=group_by)[:limit]
        short = [group for group in groups if len(group.hits) < size]
        if not short:
            return groups
        scoped, pool = uncut_request(
            restrict_request(request, [str(group.id) for group in short], key=group_by)
        )
        extra = self.client.query_points(
            self.collection, limit=pool, with_payload=RANK_PAYLOAD, **scoped
        )
        more = {
            str(group.id): group.hits
            for group in group_by_entity(
                _sort_tied_points(extra.points, tie_score), size, key=group_by
            )
        }
        for group in short:
            have = {str(hit.id) for hit in group.hits}
            for hit in more.get(str(group.id), []):
                if len(group.hits) == size:
                    break
                if str(hit.id) not in have:
                    group.hits.append(hit)
                    have.add(str(hit.id))
        return groups

    def _rank_products(
        self,
        plan: Plan,
        request: dict,
        products: int,
        per_product: int,
        tie_score: Callable[[object], float] | None = None,
    ) -> list:
        """The products of the channels' candidates, the query's targets first and then by
        their best image, with up to ``per_product`` images each. The caller keeps the first
        ``products``.

        Grouped here rather than by ``query_points_groups``: that sends several requests with
        extra filters and ranks each one's candidates apart, so the RRF scores of one reply
        do not compare (80 % of them differed from the flat query on drug-v2) and a repeated
        search returned other products."""
        request, pool = uncut_request(request)
        result = self.client.query_points(
            self.collection, limit=pool, with_payload=RANK_PAYLOAD, **request
        )
        groups = group_by_entity(_sort_tied_points(result.points, tie_score), per_product)
        targets = {self.review.canonical(e) for e in plan.seeds + plan.hops + plan.generic_hits}
        return self._related(
            plan,
            merge_groups(groups, self.review.canonical, per_product, targets, tie_score=tie_score),
        )

    def _related(self, plan: Plan, points: list) -> list:
        """Images of the query's target entities and nothing unrelated.

        A brand or relation query (graph targets) shows only its targets: another brand's
        product of the same type is still wrong ("ổn áp Lioa" is not a Ruler). A query that
        names products may fill with non-excluded images of the products' categories, which
        can answer a generic part of it ("lốp Michelin Pro4 và săm xe đạp").
        """
        targets = {self.review.canonical(e) for e in plan.seeds + plan.hops + plan.generic_hits}
        if plan.without is not None:
            # A picture that also shows a drug with the substance is never shown.
            carriers = {self.review.canonical(e) for e in plan.anchors}
            points = [
                p
                for p in points
                if not carriers & {self.review.canonical(e) for e in p.payload["entity_ids"]}
            ]
        if not self.settings.fill_related_only or not targets:
            return points
        anchors = {self.review.canonical(e) for e in plan.anchors}
        allowed = (
            set()
            if plan.hops
            else {(self.product_types.get(t) or {}).get("category") for t in targets} - {None}
        )
        kept = []
        for point in points:
            ids = {self.review.canonical(e) for e in point.payload.get("entity_ids") or []}
            if ids & targets or (
                not ids & anchors and allowed & set(point.payload.get("categories") or [])
            ):
                kept.append(point)
        return kept


GROUP_OVERFETCH = 2


def _hit_sort_key(
    hit: object, tie_score: Callable[[object], float] | None = None
) -> tuple[float, float, str]:
    secondary = round(tie_score(hit), 6) if tie_score is not None else 0.0
    asset = (getattr(hit, "payload", None) or {}).get("asset_id") or str(hit.id)
    return (-round(float(hit.score), 6), -secondary, str(asset))


def _sort_tied_points(points: list, tie_score: Callable[[object], float] | None = None) -> list:
    """Break exact RRF score ties deterministically while preserving non-tied Qdrant order."""
    if len(points) <= 1:
        return list(points)
    out: list = []
    idx = 0
    while idx < len(points):
        score = round(float(points[idx].score), 6)
        end = idx + 1
        while end < len(points) and round(float(points[end].score), 6) == score:
            end += 1
        run = points[idx:end]
        out.extend(sorted(run, key=lambda h: _hit_sort_key(h, tie_score)) if len(run) > 1 else run)
        idx = end
    return out


def _sort_tied_keys(
    keys: list[str],
    merged: dict[str, dict],
    tie_score: Callable[[object], float] | None = None,
) -> list[str]:
    """Break exact top-score ties between groups deterministically."""
    if len(keys) <= 1:
        return keys

    def top_score(key: str) -> float:
        return round(max((float(h.score) for h in merged[key].values()), default=0.0), 6)

    def group_tie_key(key: str) -> tuple[float, str]:
        best_tie = (
            max((tie_score(h) for h in merged[key].values()), default=-2.0)
            if tie_score is not None
            else 0.0
        )
        return (-round(best_tie, 6), key)

    out: list[str] = []
    idx = 0
    while idx < len(keys):
        score = top_score(keys[idx])
        end = idx + 1
        while end < len(keys) and top_score(keys[end]) == score:
            end += 1
        run = keys[idx:end]
        out.extend(sorted(run, key=group_tie_key) if len(run) > 1 else run)
        idx = end
    return out


def group_by_entity(points: list, size: int, key: str = "entity_ids") -> list:
    """``points``, best first, grouped by the values of their payload ``key`` (entity ids by
    default): groups in the order of their best point, each with its first ``size`` points."""
    groups: dict[str, list] = {}
    for point in points:
        for value in point.payload.get(key) or []:
            hits = groups.setdefault(str(value), [])
            if len(hits) < size:
                hits.append(point)
    return [SimpleNamespace(id=entity_id, hits=hits) for entity_id, hits in groups.items()]


def merge_groups(
    groups,
    canonical,
    size: int,
    targets: set[str] | None = None,
    only_targets: bool = False,
    tie_score: Callable[[object], float] | None = None,
) -> list:
    """Hits of Qdrant groups merged by canonical entity, up to ``size`` distinct images each.

    Groups of the query's target entities come first (best group first, as Qdrant orders
    them, with exact RRF ties broken deterministically); other groups only fill what is left.
    An image already taken by an earlier group does not count again: an image shared by two
    entities would otherwise fill two slots.
    """
    merged: dict[str, dict] = {}
    for group in groups:
        bucket = merged.setdefault(canonical(str(group.id)), {})
        for hit in group.hits:
            bucket.setdefault(str(hit.id), hit)
    order = list(merged)
    if targets:
        in_targets = _sort_tied_keys([k for k in order if k in targets], merged, tie_score)
        if only_targets:
            order = in_targets
        else:
            rest = _sort_tied_keys([k for k in order if k not in targets], merged, tie_score)
            order = in_targets + rest
    else:
        order = _sort_tied_keys(order, merged, tie_score)
    used: set[str] = set()
    out = []
    for key in order:
        taken = 0
        for hit in sorted(merged[key].values(), key=lambda h: _hit_sort_key(h, tie_score)):
            if taken == size:
                break
            if str(hit.id) not in used:
                used.add(str(hit.id))
                out.append(hit)
                taken += 1
    return out


def _ms(tick: float) -> float:
    return round((time.perf_counter() - tick) * 1000, 2)


def _public(payload: dict) -> dict:
    return {
        key: payload.get(key)
        for key in (
            "entity_ids",
            "brand_ids",
            "image_path",
            "page_title",
            "domain",
            "categories",
            "market_tiers",
        )
    }
