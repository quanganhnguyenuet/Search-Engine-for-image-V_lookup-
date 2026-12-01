"""Multi-hop graph relations (TREATS, HAS_INGREDIENT, FITS, ORIGIN, IS_A) and entity attributes.

Loads explicit edges and attributes from ``graph.json`` and ``entity_categories.json``, and
falls back to deterministic extraction from the entity's name and ``product_type`` when the
enriched fields have not been written yet. Used at query time in S2 (no LLM at query time).
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from visualseek_retrieval.admin_overlay import ADMIN_SOURCE, HUMAN_LABEL
from visualseek_retrieval.text import normalize, surface, token_matches

REL_KIND = {
    "MADE_BY": "Brand",
    "TREATS": "Purpose",
    "HAS_INGREDIENT": "Ingredient",
    "FITS": "TargetModel",
    "ORIGIN": "Place",
    "IS_A": "Category",
}

PURPOSE_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "dạ dày",
        ("dạ dày", "loét dạ dày", "đau dạ dày", "trào ngược dạ dày", "dư axit", "kháng axit"),
    ),
    ("đầy hơi chướng bụng", ("đầy hơi", "chướng bụng", "khó tiêu", "rối loạn tiêu hóa")),
    ("tiêu chảy", ("tiêu chảy", "đi ngoài", "bù nước và điện giải")),
    ("táo bón", ("táo bón", "nhuận tràng")),
    # "giảm đau" alone is not enough: opioids, anaesthetics and pain patches lower no fever.
    ("giảm đau hạ sốt", ("hạ sốt", "đau đầu", "đau răng", "đau bụng kinh")),
    ("đau nửa đầu", ("đau nửa đầu", "migraine")),
    ("kháng sinh", ("kháng sinh", "nhiễm khuẩn", "nhiễm trùng")),
    ("kháng viêm", ("kháng viêm", "chống viêm", "viêm khớp", "thoái hóa khớp")),
    ("kháng virus", ("kháng virus", "viêm gan b", "viêm gan c", "herpes")),
    ("dị ứng", ("chống dị ứng", "kháng dị ứng", "viêm mũi dị ứng", "mề đay", "kháng histamin")),
    ("hạ huyết áp", ("hạ huyết áp", "tăng huyết áp", "cao huyết áp")),
    ("hạ mỡ máu", ("hạ mỡ máu", "mỡ máu", "cholesterol", "rối loạn lipid máu")),
    # Not "hạ đường huyết": it also names low blood sugar, which glucose is given for.
    ("tiểu đường", ("tiểu đường", "đái tháo đường", "insulin")),
    ("hen suyễn", ("hen suyễn", "hen phế quản", "co thắt phế quản")),
    ("ho long đờm", ("trị ho", "giảm ho", "long đờm", "tiêu đờm", "viên ngậm ho", "siro ho")),
    # Antidepressants, anxiolytics and antiepileptics are not sleep medicines.
    ("an thần", ("an thần", "mất ngủ")),
    ("gút", ("trị gút", "bệnh gút", "gout", "hạ acid uric")),
    ("tẩy giun", ("tẩy giun", "giun sán", "ký sinh trùng")),
    ("ung thư", ("điều trị ung thư", "chống ung thư", "hóa trị")),
    ("bổ gan", ("bổ gan", "giải độc gan", "mát gan", "bảo vệ gan")),
    ("bổ não", ("bổ não", "tuần hoàn não", "tăng cường trí nhớ", "hoạt huyết")),
    ("xương khớp", ("xương khớp", "loãng xương", "giãn cơ")),
    ("nhỏ mắt", ("nhỏ mắt", "khô mắt", "mỏi mắt", "viêm kết mạc")),
    ("viêm họng", ("viêm họng", "đau họng", "rát họng", "viêm amidan")),
    ("viêm phế quản", ("viêm phế quản", "nhiễm khuẩn đường hô hấp")),
    ("cảm cúm", ("cảm cúm", "cảm lạnh", "sổ mũi", "nghẹt mũi")),
    ("nấm da", ("nấm da", "hắc lào", "lang ben", "nấm móng", "kháng nấm")),
    ("viêm da", ("viêm da", "viêm da cơ địa", "chàm", "eczema", "vảy nến")),
    ("trị mụn", ("trị mụn", "ngừa mụn", "giảm mụn")),
    ("dưỡng ẩm", ("dưỡng ẩm", "cấp ẩm", "dưỡng da", "phục hồi da")),
    ("chống nắng", ("chống nắng", "kem chống nắng")),
    ("làm sạch tẩy rửa", ("tẩy rửa", "tẩy cặn", "tẩy rỉ sét", "lau bóng inox")),
    ("chống thấm", ("chống thấm", "sơn chống thấm", "keo chống thấm")),
    ("đo huyết áp", ("đo huyết áp", "máy đo huyết áp")),
)

VEHICLE_MODELS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Honda Air Blade", ("air blade", "airblade", "ab 125", "ab 150", "ab 160")),
    ("Honda Vision", ("honda vision", "xe vision")),
    ("Honda Winner", ("honda winner", "winner x", "winner 150")),
    ("Honda Wave", ("honda wave", "wave alpha", "wave rsx", "wave 110")),
    ("Honda SH", ("honda sh", "sh 125", "sh 150", "sh 350", "sh mode")),
    ("Honda Lead", ("honda lead", "xe lead")),
    ("Honda Vario", ("honda vario", "vario 125", "vario 150", "vario 160")),
    ("Honda Dream", ("honda dream", "super dream")),
    ("Honda Future", ("honda future", "future 125")),
    ("Honda Civic", ("honda civic", "xe civic")),
    ("Honda Accord", ("honda accord", "xe accord")),
    ("Honda CR-V", ("honda cr-v", "honda crv", "xe crv", "xe cr-v")),
    ("Honda City", ("honda city",)),
    ("Honda BR-V", ("honda br-v", "honda brv", "xe brv", "xe br-v")),
    ("Yamaha Exciter", ("exciter", "exciter 135", "exciter 150", "exciter 155")),
    ("Yamaha Sirius", ("yamaha sirius", "xe sirius")),
    ("Yamaha Grande", ("yamaha grande",)),
    ("Yamaha NVX", ("yamaha nvx", "nvx 155", "xe nvx")),
    ("Yamaha NMAX", ("yamaha nmax", "nmax 155")),
    ("Suzuki Raider", ("suzuki raider", "raider 150")),
    ("Suzuki Satria", ("suzuki satria", "satria f150")),
    ("Suzuki Wagon R+", ("suzuki wagon r", "wagon r")),
    ("Ford EcoSport", ("ford ecosport", "ecosport")),
    ("Ford Ranger", ("ford ranger", "ranger wildtrak")),
    ("Ford Everest", ("ford everest",)),
    ("Ford Transit", ("ford transit",)),
    ("Peugeot 3008", ("peugeot 3008",)),
    ("Peugeot 5008", ("peugeot 5008",)),
    ("BMW X1", ("bmw x1",)),
    ("BMW X5", ("bmw x5",)),
    ("Toyota Vios", ("toyota vios", "xe vios")),
    ("Toyota Innova", ("toyota innova", "innova")),
    ("Toyota Fortuner", ("toyota fortuner", "fortuner")),
    ("Toyota Camry", ("toyota camry", "camry")),
    ("Toyota Corolla Altis", ("corolla altis", "toyota altis", "corolla cross")),
    ("Toyota Hilux", ("toyota hilux", "hilux")),
    ("Hyundai Stargazer", ("hyundai stargazer", "stargazer")),
    ("Hyundai Accent", ("hyundai accent",)),
    ("Hyundai SantaFe", ("hyundai santafe", "santa fe")),
    ("Hyundai Tucson", ("hyundai tucson",)),
    ("Hyundai Grand i10", ("grand i10", "hyundai i10")),
    ("Kia Morning", ("kia morning",)),
    ("Kia Seltos", ("kia seltos",)),
    ("Kia Cerato", ("kia cerato", "kia k3")),
    ("Kia Sorento", ("kia sorento",)),
    ("Mazda 3", ("mazda 3", "mazda3")),
    ("Mazda CX-5", ("mazda cx-5", "mazda cx5", "cx-5", "cx5")),
    ("Mitsubishi Xpander", ("mitsubishi xpander", "xpander")),
    ("Mitsubishi Triton", ("mitsubishi triton",)),
    ("VinFast Fadil", ("vinfast fadil", "fadil")),
    ("VinFast VF8", ("vinfast vf8", "vf 8", "vf5", "vf9", "vfe34")),
    ("Surron Light Bee", ("surron light bee", "surron")),
    ("Shimano Ultegra", ("shimano ultegra",)),
    ("Shimano Deore XT", ("shimano deore xt", "deore xt")),
    ("Shimano 105", ("shimano 105",)),
    ("iPhone", ("iphone",)),
)

KNOWN_INGREDIENTS: tuple[str, ...] = (
    "famotidin",
    "omeprazol",
    "pantoprazol",
    "rabeprazol",
    "esomeprazol",
    "lansoprazol",
    "domperidon",
    "simethicon",
    "paracetamol",
    "ibuprofen",
    "meloxicam",
    "celecoxib",
    "etoricoxib",
    "diclofenac",
    "aspirin",
    "morphin",
    "tramadol",
    "amoxicillin",
    "ampicillin",
    "cefuroxim",
    "cefixim",
    "cefpodoxim",
    "cefotaxim",
    "cefadroxil",
    "ceftriaxon",
    "cephalexin",
    "azithromycin",
    "clarithromycin",
    "spiramycin",
    "metronidazol",
    "levofloxacin",
    "ofloxacin",
    "ciprofloxacin",
    "doxycyclin",
    "clindamycin",
    "gentamicin",
    "amlodipin",
    "losartan",
    "valsartan",
    "irbesartan",
    "telmisartan",
    "perindopril",
    "enalapril",
    "captopril",
    "bisoprolol",
    "metoprolol",
    "atenolol",
    "indapamid",
    "hydrochlorothiazid",
    "furosemid",
    "spironolacton",
    "nifedipin",
    "atorvastatin",
    "rosuvastatin",
    "simvastatin",
    "fenofibrat",
    "metformin",
    "glimepirid",
    "gliclazid",
    "insulin",
    "sitagliptin",
    "cetirizin",
    "levocetirizin",
    "loratadin",
    "desloratadin",
    "fexofenadin",
    "chlorpheniramin",
    "montelukast",
    "salbutamol",
    "budesonid",
    "prednisolon",
    "prednison",
    "methylprednisolon",
    "dexamethason",
    "betamethason",
    "acyclovir",
    "entecavir",
    "tenofovir",
    "albendazol",
    "mebendazol",
    "colchicin",
    "allopurinol",
    "citalopram",
    "escitalopram",
    "sertralin",
    "fluoxetin",
    "clonazepam",
    "diazepam",
    "piracetam",
    "citicolin",
    "cinnarizin",
    "flunarizin",
    "betahistin",
    "lidocain",
    "menthol",
    "terpin hydrat",
    "fluoride",
    "dha",
    "ginkgo biloba",
    "silymarin",
    "atiso",
    "lactulose",
    "loperamid",
    "acarbose",
    "clopidogrel",
    "warfarin",
    "rivaroxaban",
    "acid clavulanic",
    "vitamin b1",
    "vitamin b6",
    "vitamin b12",
    "vitamin c",
    "vitamin d3",
    "vitamin e",
    "acid folic",
    "glucosamin",
    "collagen",
    "hyaluronic acid",
    "retinol",
    "niacinamide",
)

PLACES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Hà Nội", ("hà nội", "thủ đô hà nội", "hà thành")),
    ("Sài Gòn", ("sài gòn", "tp hcm", "tphcm", "hồ chí minh")),
    ("Bến Tre", ("bến tre",)),
    ("Phú Quốc", ("phú quốc",)),
    ("Bát Tràng", ("bát tràng",)),
    ("Thái Nguyên", ("thái nguyên",)),
    ("Bắc Giang", ("bắc giang",)),
    ("Bắc Ninh", ("bắc ninh", "kinh bắc")),
    ("Phú Thọ", ("phú thọ",)),
    ("Tây Ninh", ("tây ninh",)),
    ("Đà Lạt", ("đà lạt", "lâm đồng")),
    ("Cà Mau", ("cà mau",)),
    ("An Giang", ("an giang", "châu đốc")),
    ("Sóc Trăng", ("sóc trăng",)),
    ("Đồng Tháp", ("đồng tháp",)),
    ("Cần Thơ", ("cần thơ",)),
    ("Cần Giờ", ("cần giờ",)),
    ("Miền Tây", ("miền tây", "nam bộ")),
    ("Tây Bắc", ("tây bắc",)),
    ("Điện Biên", ("điện biên",)),
    ("Huế", ("cố đô huế", "đặc sản huế", "xứ huế", "bún bò huế", "mè xửng huế")),
    ("Hội An", ("hội an",)),
    ("Quảng Nam", ("quảng nam", "mỹ sơn")),
    ("Quảng Ngãi", ("quảng ngãi", "lý sơn")),
    ("Quảng Trị", ("quảng trị",)),
    ("Đà Nẵng", ("đà nẵng",)),
    ("Nha Trang", ("nha trang", "khánh hòa")),
    ("Phan Thiết", ("phan thiết", "bình thuận")),
    ("Bình Định", ("bình định", "quy nhơn")),
    ("Bình Dương", ("bình dương",)),
    ("Buôn Ma Thuột", ("buôn ma thuột", "đắk lắk", "ban mê")),
    ("Gia Lai", ("gia lai", "pleiku")),
    ("Hà Giang", ("hà giang",)),
    ("Cao Bằng", ("cao bằng",)),
    ("Tuyên Quang", ("tuyên quang",)),
    ("Lạng Sơn", ("lạng sơn",)),
    ("Hải Phòng", ("hải phòng",)),
    ("Quảng Ninh", ("quảng ninh", "hạ long")),
    ("Ninh Bình", ("ninh bình",)),
    ("Thanh Hóa", ("thanh hóa",)),
    ("Nghệ An", ("nghệ an",)),
    ("Sapa", ("sapa", "sa pa", "lào cai")),
    ("Đông Hồ", ("đông hồ",)),
    ("Hàng Trống", ("hàng trống",)),
    ("Chu Đậu", ("chu đậu",)),
    ("Đông Sơn", ("đông sơn",)),
    ("Phù Lãng", ("phù lãng",)),
    ("Sơn Đồng", ("sơn đồng",)),
    ("Lái Thiêu", ("lái thiêu",)),
    ("Phước Kiều", ("phước kiều",)),
    ("Phú Vinh", ("phú vinh",)),
    ("Thổ Hà", ("thổ hà",)),
)

MATERIAL_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "đồng",
        (
            "bằng đồng",
            "đúc đồng",
            "đỉnh đồng",
            "trống đồng",
            "tượng đồng",
            "hạc đồng",
            "đồ đồng",
            "đồng đỏ",
            "đồng thau",
            "câu đối đồng",
        ),
    ),
    (
        "đá",
        (
            "bằng đá",
            "đá tự nhiên",
            "đá nguyên khối",
            "hương án đá",
            "bàn thờ đá",
            "bia đá",
            "tượng đá",
        ),
    ),
    (
        "gỗ",
        (
            "bằng gỗ",
            "gỗ mít",
            "gỗ hương",
            "gỗ gụ",
            "gỗ sồi",
            "gỗ trắc",
            "sập gỗ",
            "tượng gỗ",
            "ghế gỗ",
            "bàn gỗ",
            "tủ gỗ",
        ),
    ),
    (
        "gốm sứ",
        (
            "gốm sứ",
            "bằng sứ",
            "bằng gốm",
            "men lam",
            "men rạn",
            "men da lươn",
            "đất nung",
            "chum sành",
            "niêu đất",
            "đồ gốm",
            "đồ sứ",
        ),
    ),
    ("inox", ("bằng inox", "inox 304", "inox 316", "thép không gỉ")),
    ("thép", ("bằng thép", "hợp kim thép", "thép hợp kim")),
    ("nhôm", ("bằng nhôm", "hợp kim nhôm", "vỏ nhôm")),
    ("gang", ("bằng gang", "đúc gang")),
    ("carbon", ("bằng carbon", "sợi carbon", "khung carbon")),
    ("vàng", ("vàng 18k", "vàng 24k", "vàng 14k", "vàng 10k", "vàng 9999", "bằng vàng", "mạ vàng")),
    ("bạc", ("bạc 925", "bạc ta", "bằng bạc")),
    ("thủy tinh", ("bằng thủy tinh", "bằng thuỷ tinh", "pha lê")),
    ("da", ("bằng da", "dây da", "da bò", "da thật", "da cá sấu")),
    ("nhựa", ("bằng nhựa", "nhựa abs", "nhựa pp", "nhựa hdpe", "nhựa pvc")),
    ("cao su", ("bằng cao su", "cao su tự nhiên")),
    ("silicone", ("bằng silicon", "bằng silicone", "silicon y tế")),
    ("sơn mài", ("sơn mài", "khảm trai", "khảm xà cừ")),
    ("mây tre", ("mây tre", "bằng tre", "bằng mây", "bằng cói", "lục bình")),
    ("vải", ("bằng vải", "vải canvas", "vải bố", "bằng lụa", "bằng len", "bằng nhung")),
)

# Explicit query-time material phrase triggers ("bằng đồng", "đồ đồng", "bằng gỗ", "bằng đá"...).
QUERY_MATERIAL_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("đồng", ("bằng đồng", "đúc đồng", "đồ đồng", "đồng đỏ", "đồng thau")),
    ("đá", ("bằng đá", "đá tự nhiên", "đá nguyên khối")),
    ("gỗ", ("bằng gỗ", "gỗ mít", "gỗ hương", "gỗ sồi", "gỗ gụ", "gỗ trắc")),
    ("gốm sứ", ("bằng sứ", "bằng gốm", "gốm sứ", "men lam", "men rạn", "đất nung")),
    ("inox", ("bằng inox", "inox 304", "thép không gỉ", "inox")),
    ("thép", ("bằng thép", "thép hợp kim", "hợp kim thép")),
    ("nhôm", ("bằng nhôm", "hợp kim nhôm", "vỏ nhôm")),
    ("gang", ("bằng gang", "đúc gang")),
    ("carbon", ("bằng carbon", "sợi carbon", "khung carbon")),
    ("thủy tinh", ("bằng thủy tinh", "bằng thuỷ tinh", "bằng pha lê", "pha lê")),
    ("vàng", ("bằng vàng", "vàng 18k", "vàng 24k", "vàng 9999")),
    ("bạc", ("bằng bạc", "bạc 925", "bạc ta")),
    ("nhựa", ("bằng nhựa", "nhựa abs", "nhựa pp")),
    ("cao su", ("bằng cao su",)),
    ("silicone", ("bằng silicon", "bằng silicone")),
    ("da", ("bằng da", "dây da", "da thật", "da bò", "da cá sấu")),
    ("mây tre", ("bằng mây tre", "mây tre đan", "bằng tre", "bằng mây", "bằng cói")),
    ("sơn mài", ("sơn mài",)),
)


def slug_id(prefix: str, label: str) -> str:
    slug = "-".join(normalize(label).split())
    return f"{prefix}:{slug}" if slug else ""


def _match_rules(
    text: str, rules: tuple[tuple[str, tuple[str, ...]], ...], limit: int = 4
) -> list[str]:
    out = []
    for canonical, triggers in rules:
        if any(re.search(r"\b" + re.escape(t) + r"\b", text) for t in triggers):
            out.append(canonical)
            if len(out) >= limit:
                break
    return out


def query_material(text: str) -> str | None:
    """Return the explicit material requested in a query clause, if any."""
    found = _match_rules(surface(text), QUERY_MATERIAL_RULES, limit=1)
    return found[0] if found else None


# A product's origin is only a "region" (a craft village, a province) where the place defines
# the product. Countries are a different scope: "cùng vùng" never means "cùng nước".
COUNTRIES = frozenset(
    normalize(name)
    for name in (
        "Việt Nam", "Nhật Bản", "Hàn Quốc", "Korea", "Trung Quốc", "Đài Loan", "Hồng Kông",
        "Thái Lan", "Malaysia", "Indonesia", "Singapore", "Philippines", "Ấn Độ", "Pakistan",
        "Sri Lanka", "Israel", "Mỹ", "Hoa Kỳ", "Canada", "Mexico", "Brazil", "Úc", "Australia",
        "New Zealand", "Nam Phi", "Nigeria", "Anh", "Scotland", "Pháp", "Đức", "Ý", "Italia",
        "Tây Ban Nha", "Bồ Đào Nha", "Thụy Sĩ", "Thụy Điển", "Đan Mạch", "Na Uy", "Phần Lan",
        "Hà Lan", "Bỉ", "Áo", "Ba Lan", "Séc", "Cộng hòa Séc", "Hungary", "Slovenia", "Romania",
        "Rumani", "Nga", "Ukraine", "Thổ Nhĩ Kỳ", "Hy Lạp", "Síp", "Ireland", "Thái",
    )
)  # fmt: skip
# Categories whose products are named after a place of Vietnam (specialties, craft villages).
LOCAL_ORIGIN_L1 = frozenset({"food", "culture", "agri", "other", "animal"})


def place_scope(label: str) -> str:
    return "country" if normalize(label) in COUNTRIES else "region"


# Places outside Vietnam that are not countries, so COUNTRIES misses them (a Cuban cigar, a
# Milan brand). The place named in a query must be one of Vietnam: this corpus is a Vietnamese
# one, and "đặc sản" or "đồ thủ công" of a foreign place is not a question it can answer.
FOREIGN_PLACES = frozenset(
    normalize(name)
    for name in ("Ai Cập", "Bermuda", "Cuba", "Liên Xô", "Milan", "Quảng Đông", "Sudan",
                 "Triều Tiên", "USA")
)  # fmt: skip


def is_vietnamese_place(label: str) -> bool:
    folded = normalize(label)
    return folded not in COUNTRIES and folded not in FOREIGN_PLACES


# Words that ask or state where goods come from. They are matched as whole phrases: "nguồn" in
# "bộ nguồn" or "gốc" in "góc" (without accents) says nothing about origin.
ORIGIN_WORDINGS: tuple[tuple[str, ...], ...] = tuple(
    tuple(phrase.split())
    for phrase in (
        "nơi sản xuất", "nước sản xuất", "sản xuất tại", "sản xuất ở", "nhập khẩu từ",
        "xuất xứ", "xuất sứ", "nguồn gốc", "made in",
    )
)  # fmt: skip
# Words that may stand between an origin wording and the country it states.
ORIGIN_LINKS = ("từ", "tại", "ở", "của", "là", "nước", "bên")
# Other ways to write a country of the graph. Each label is looked up among the ORIGIN nodes.
COUNTRY_ALIASES: dict[str, tuple[str, ...]] = {
    "nhật": ("Nhật Bản",),
    "hàn": ("Hàn Quốc",),
    "thái": ("Thái Lan",),
    "mỹ": ("Mỹ", "Hoa Kỳ", "USA"),
    "hoa kỳ": ("Mỹ", "Hoa Kỳ", "USA"),
    "usa": ("Mỹ", "Hoa Kỳ", "USA"),
}


def _words_match(window: list[str], wanted: tuple[str, ...]) -> bool:
    return len(window) == len(wanted) and all(
        token_matches(word, token) for word, token in zip(window, wanted, strict=True)
    )


def origin_wording_spans(words: list[str]) -> list[tuple[int, int]]:
    """(start, end) of every origin wording in the ``surface`` words, left to right."""
    spans: list[tuple[int, int]] = []
    start = 0
    while start < len(words):
        for wording in ORIGIN_WORDINGS:
            if _words_match(words[start : start + len(wording)], wording):
                spans.append((start, start + len(wording)))
                start += len(wording)
                break
        else:
            start += 1
    return spans


def strip_origin_wording(text: str) -> str:
    """``text`` (``surface`` form) without its origin wordings."""
    words = text.split()
    covered = {i for start, end in origin_wording_spans(words) for i in range(start, end)}
    return " ".join(word for i, word in enumerate(words) if i not in covered)


def origin_allowed(origin: str, l1: str) -> bool:
    """A province or village is kept for specialties only: for a drug or a machine it is the
    manufacturer's address ("Công ty Dược phẩm Bến Tre"), not where the product comes from."""
    return bool(origin) and (place_scope(origin) == "country" or l1 in LOCAL_ORIGIN_L1)


# Free-form LLM materials folded onto the canonical labels the query-time material filter
# compares against ("bằng gốm" asks for "gốm sứ"; an entity labelled "gốm" must not conflict).
MATERIAL_ALIASES: dict[str, str] = {
    "gốm": "gốm sứ",
    "sứ": "gốm sứ",
    "đất nung": "gốm sứ",
    "sành": "gốm sứ",
    "thép không gỉ": "inox",
    "thép hợp kim": "thép",
    "hợp kim thép": "thép",
    "hợp kim nhôm": "nhôm",
    "sợi carbon": "carbon",
    "silicon": "silicone",
    "pha lê": "thủy tinh",
    "thuỷ tinh": "thủy tinh",
    "mây": "mây tre",
    "tre": "mây tre",
    "cói": "mây tre",
    "lục bình": "mây tre",
    "đồng thau": "đồng",
    "đồng đỏ": "đồng",
    "da thật": "da",
    "da bò": "da",
    "da cá sấu": "da",
}


def canonical_material(raw: str) -> str:
    key = surface(raw or "")
    return MATERIAL_ALIASES.get(key, key)


def purpose_buckets(labels: list[str]) -> list[str]:
    """Canonical PURPOSE_RULES labels that free-form purposes fall under ('viêm loét dạ dày'
    -> 'dạ dày'), so products labelled with different wordings share a TREATS node."""
    surfaces = [surface(label) for label in labels]
    # An antiseptic is no antibiotic, even where a page speaks of "nhiễm khuẩn".
    antiseptic = any("sát khuẩn" in s or "sát trùng" in s for s in surfaces)
    antiseptic = antiseptic and not any("kháng sinh" in s for s in surfaces)
    out: list[str] = []
    for folded in surfaces:
        # In "bệnh thận do đái tháo đường" what follows "do" is the cause, not what is treated.
        for canonical in _match_rules(folded.split(" do ")[0], PURPOSE_RULES, limit=4):
            # "ung thư dạ dày" is a cancer, not a stomach complaint: it keeps its own node.
            if "ung thư" in folded and canonical != "ung thư":
                continue
            if canonical == "kháng sinh" and antiseptic:
                continue
            if canonical not in out:
                out.append(canonical)
    return out


INGREDIENT_SPELLING_ALIASES: dict[str, str] = {
    "amoxicilin": "amoxicillin",
    "ampicilin": "ampicillin",
    "spyramycin": "spiramycin",
    "cinarizin": "cinnarizin",
    "aciclovir": "acyclovir",
    "cefotaxime": "cefotaxim",
    "cefpodoxime": "cefpodoxim",
    "cefuroxime": "cefuroxim",
    "hydrochlorothiazid": "hydrochlorothiazide",
    "acetaminophen": "paracetamol",
    "thit lon": "thit heo",
}

INORGANIC_BASES = frozenset(
    {
        "natri",
        "kali",
        "calci",
        "canxi",
        "magnesi",
        "nhom",
        "sat",
        "kem",
        "dong",
        "bac",
        "sodium",
        "potassium",
        "calcium",
        "magnesium",
        "stannous",
        "selenium",
        "cetylpyridinium",
        "povidone",
    }
)

PLACE_ALIASES: dict[str, tuple[tuple[tuple[str, ...], tuple[str, ...]], ...]] = {
    "place:sai-gon": (
        (("tp", "hcm"), ("tp", "hcm")),
        (("tphcm",), ("tphcm",)),
        (("ho", "chi", "minh"), ("hồ", "chí", "minh")),
        (("thanh", "pho", "ho", "chi", "minh"), ("thành", "phố", "hồ", "chí", "minh")),
    ),
    "place:sapa": ((("sa", "pa"), ("sa", "pa")),),
    "place:sa-pa": ((("sapa",), ("sapa",)),),
    "place:buon-ma-thuot": (
        (("dak", "lak"), ("đắk", "lắk")),
        (("ban", "me"), ("ban", "mê")),
    ),
}

ENTITY_HEAD_STOP = frozenset(
    {
        "thuoc",
        "vien",
        "kem",
        "gel",
        "siro",
        "dung",
        "dich",
        "bot",
        "goi",
        "ong",
        "chai",
        "lo",
        "hop",
        "may",
        "bo",
        "cay",
        "con",
        "banh",
        "mon",
        "do",
        "san",
        "pham",
        "hang",
        "chinh",
        "thay",
        "chua",
        "giam",
        "tang",
        "chong",
        "phong",
        "dieu",
        "genuine",
        "pro",
        "max",
        "mini",
        "plus",
        "ultra",
        "super",
    }
)


def normalize_ingredient(raw: str) -> str:
    return _normalize_ingredient(raw)


def _normalize_ingredient(raw: str) -> str:
    folded = normalize(raw).strip()
    folded = INGREDIENT_SPELLING_ALIASES.get(folded, folded)
    # Strip pharmaceutical salt/ester suffixes so "Metformin Hydrochloride", "Losartan Kali"
    # and "Fexofenadin hydrochlorid" share one node with their active base molecule.
    for salt in (
        " dihydrochloride",
        " dihydrochlorid",
        " dihydroclorid",
        " hydrochloride",
        " hydrochlorid",
        " hydroclorid",
        " clorhidrat",
        " hcl",
        " potassium",
        " kali",
        " sodium",
        " natri",
        " maleate",
        " maleat",
        " tartrate",
        " tartrat",
        " sulfate",
        " sulfat",
        " besylate",
        " besylat",
        " mesylate",
        " mesylat",
        " citrate",
        " citrat",
        " acetate",
        " acetat",
        " axetat",
        " fumarate",
        " fumarat",
        " succinate",
        " succinat",
        " phosphate",
        " phosphat",
        " propionat",
        " propionate",
        " dipropionat",
        " dipropionate",
        " valerat",
        " valerate",
        " benzoat",
        " benzoate",
        " axetil",
        " axetyl",
        " acetonid",
        " acetonide",
        " epolamin",
        " epolamine",
        " arginin",
        " clorid",
        " nitrat",
        " calcium",
        " calci",
        " canxi",
        " magnesium",
        " magnesi",
        " dihydrate",
        " dihydrat",
        " monohydrate",
        " monohydrat",
        " trihydrate",
        " trihydrat",
        " hemihydrate",
        " hemihydrat",
        " extract",
    ):
        if folded.endswith(salt) and len(folded) > len(salt) + 3:
            base = folded[: -len(salt)].strip()
            if base not in INORGANIC_BASES and len(base) >= 4:
                folded = base
                break
    folded = INGREDIENT_SPELLING_ALIASES.get(folded, folded)
    for suffix in ("ine", "ole", "one", "ate"):
        if folded.endswith(suffix) and len(folded) > 6 and not folded.endswith("clone"):
            folded = folded[:-1]
            break
    folded = INGREDIENT_SPELLING_ALIASES.get(folded, folded)
    return folded.capitalize()


GENERIC_FITS_STOP = {
    "o to",
    "xe o to",
    "xe hoi",
    "xe con",
    "xe tai",
    "xe khach",
    "xe buyt",
    "xe may",
    "mo to",
    "xe mo to",
    "xe tay ga",
    "xe so",
    "xe dap",
    "xe dap dien",
    "xe may dien",
    "xe dien",
    "dien thoai",
    "smartphone",
    "may tinh",
    "laptop",
    "pc",
    "may anh",
    "may in",
}


def canonical_fits_model(raw: str) -> str:
    """Keep specific vehicle/device models; filter out generic vehicle nouns ('ô tô', 'xe đạp')."""
    surf = surface(raw).strip()
    folded = normalize(surf)
    if not folded or folded in GENERIC_FITS_STOP or len(folded) < 2:
        return ""
    matched = _match_rules(f"{surf} ; {folded}", VEHICLE_MODELS, limit=1)
    return matched[0] if matched else raw.strip()


def edge_reviewed(edge: dict, label: dict | None = None) -> bool:
    """Whether a person has checked this edge.

    An IS_A edge follows the entity's ``label``: the category review checked categories. Any
    other relation is checked only when it says so or a person typed it in /admin. A "human"
    label does not count for them: that review covered category, product type and market tier,
    never purposes or ingredients.
    """
    if edge.get("rel") == "IS_A":
        return (label or {}).get("source") == HUMAN_LABEL
    flag = edge.get("reviewed")
    return bool(flag) if flag is not None else edge.get("source") == ADMIN_SOURCE


@dataclass
class RelationIndex:
    """In-memory multi-hop graph index for TREATS, HAS_INGREDIENT, FITS, ORIGIN, IS_A."""

    by_entity: dict[tuple[str, str], list[str]] = field(default_factory=lambda: defaultdict(list))
    by_node: dict[tuple[str, str], list[str]] = field(default_factory=lambda: defaultdict(list))
    nodes: dict[str, dict] = field(default_factory=dict)
    edges: dict[tuple[str, str, str], dict] = field(default_factory=dict)
    materials: dict[str, str] = field(default_factory=dict)
    form_factors: dict[str, str] = field(default_factory=dict)
    audiences: dict[str, str] = field(default_factory=dict)
    ingredient_lookup: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    ingredient_nodes: dict[tuple[str, ...], list[str]] = field(
        default_factory=lambda: defaultdict(list)
    )
    entity_head_lookup: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    model_lookup: dict[str, str] = field(default_factory=dict)
    # Folded words of a Vietnamese place -> (node id, its accented words), for place queries.
    place_forms: dict[tuple[str, ...], tuple[str, tuple[str, ...]]] = field(default_factory=dict)

    def add_edge(
        self,
        rel: str,
        entity_id: str,
        node_id: str,
        label: str,
        source: str = "graph",
        confidence: float | None = None,
        reviewed: bool | None = None,
    ) -> None:
        if not entity_id or not node_id:
            return
        node = {"id": node_id, "label": label, "kind": REL_KIND.get(rel, rel)}
        if rel == "ORIGIN":
            node["scope"] = place_scope(label)
        self.nodes.setdefault(node_id, node)
        if node_id not in self.by_entity[rel, entity_id]:
            self.by_entity[rel, entity_id].append(node_id)
        if entity_id not in self.by_node[rel, node_id]:
            self.by_node[rel, node_id].append(entity_id)
        self.edges.setdefault(
            (rel, entity_id, node_id),
            {
                "src": entity_id,
                "rel": rel,
                "dst": node_id,
                "source": source,
                "confidence": confidence,
                "reviewed": edge_reviewed({"rel": rel, "source": source, "reviewed": reviewed})
                if rel != "IS_A"
                else bool(reviewed),
            },
        )
        if rel == "HAS_INGREDIENT":
            folded = normalize(label)
            if entity_id not in self.ingredient_lookup[folded]:
                self.ingredient_lookup[folded].append(entity_id)
            words = tuple(folded.split())
            if words and node_id not in self.ingredient_nodes[words]:
                self.ingredient_nodes[words].append(node_id)
        elif rel == "FITS":
            self.model_lookup.setdefault(normalize(label), node_id)

    @classmethod
    def build(cls, graph: dict, categories: dict | None, review) -> RelationIndex:
        idx = cls()
        canonical = review.canonical if review else (lambda e: e)
        cat_entities = (categories or {}).get("entities") or {}
        node_tables = {
            "TREATS": (categories or {}).get("purposes") or {},
            "HAS_INGREDIENT": (categories or {}).get("ingredients") or {},
            "FITS": (categories or {}).get("models") or {},
            "ORIGIN": (categories or {}).get("places") or {},
            "IS_A": (categories or {}).get("category_names") or {},
        }

        # 1. Explicit edges in graph["edges"] and categories["edges"]
        for edge in [*(graph.get("edges") or ()), *((categories or {}).get("edges") or ())]:
            rel = edge.get("rel")
            if rel not in ("TREATS", "HAS_INGREDIENT", "FITS", "ORIGIN", "IS_A"):
                continue
            eid = canonical(edge["src"])
            dst = edge["dst"]
            table = node_tables.get(rel) or {}
            raw_id = dst.removeprefix("category:") if rel == "IS_A" else dst
            label = edge.get("label") or table.get(raw_id) or table.get(dst) or raw_id
            reviewed_flag = edge_reviewed(edge, cat_entities.get(eid))
            if rel == "HAS_INGREDIENT" and not reviewed_flag and len(normalize(label)) >= 4:
                canon_ing = _normalize_ingredient(label)
                if canon_ing and (canon_dst := slug_id("ingredient", canon_ing)):
                    # The canonical form has no marks. Where it only differs by them, keep the
                    # label as written: "trứng" is not "Trung", and the pages show it.
                    if normalize(canon_ing) == normalize(label):
                        canon_ing = label
                    dst, label = canon_dst, canon_ing
            idx.add_edge(
                rel,
                eid,
                dst,
                label,
                source=edge.get("source") or "graph",
                confidence=edge.get("confidence"),
                reviewed=reviewed_flag,
            )

        if not cat_entities:
            idx.index_places()
            idx.index_ingredient_aliases()
            return idx

        brand_words = {
            word
            for brand in (graph.get("brands") or ())
            for name in (brand.get("name") or "", *brand.get("aliases", ()))
            for word in normalize(name).split()
        }
        type_words = {
            word
            for info in cat_entities.values()
            for word in normalize(info.get("product_type") or "").split()
        }
        head_candidates: dict[str, list[str]] = defaultdict(list)

        # 2. Entity-level enriched fields + fallback inference from name & product_type
        for entity in graph.get("entities") or ():
            eid = canonical(entity["id"])
            info = cat_entities.get(eid) or {}
            if not info:
                continue
            l1 = info.get("category_l1") or ""
            l2 = info.get("category") or ""
            name_surf = surface(entity.get("name") or "")
            ptype_surf = surface(info.get("product_type") or "")
            combined_surf = f"{name_surf} ; {ptype_surf}"
            combined_folded = normalize(combined_surf)

            core_words = normalize(entity.get("core") or entity.get("name") or "").split()
            ptype_folded = set(normalize(ptype_surf).split())
            pos = 0
            while pos < len(core_words) and core_words[pos] in ptype_folded:
                pos += 1
            if pos < len(core_words):
                head_w = core_words[pos]
                if (
                    len(head_w) >= 4
                    and any(c.isalpha() for c in head_w)
                    and not head_w.isdigit()
                    and head_w not in ENTITY_HEAD_STOP
                    and head_w not in brand_words
                    and head_w not in type_words
                    and eid not in head_candidates[head_w]
                ):
                    head_candidates[head_w].append(eid)

            # TREATS
            treats = list(info.get("treats") or ())
            if not treats and l1 in ("drug", "medical", "beauty", "household", "home", "agri"):
                treats = _match_rules(combined_surf, PURPOSE_RULES, limit=3)
            # The labels and the shared buckets they fall under, by the same rules as the build.
            for item in dict.fromkeys([*treats, *purpose_buckets(treats)]):
                canon_p = surface(item).strip()
                if canon_p and (nid := slug_id("purpose", canon_p)):
                    idx.add_edge("TREATS", eid, nid, canon_p, source=info.get("source", "inferred"))

            # HAS_INGREDIENT
            ingredients = list(info.get("ingredients") or ())
            if not ingredients and l1 in ("drug", "beauty", "agri"):
                for ing in KNOWN_INGREDIENTS:
                    ing_f = normalize(ing)
                    if re.search(r"\b" + re.escape(ing_f) + r"e?\b", combined_folded):
                        canon = _normalize_ingredient(ing)
                        if canon not in ingredients:
                            ingredients.append(canon)
            for item in ingredients:
                canon = _normalize_ingredient(item)
                if canon and (nid := slug_id("ingredient", canon)):
                    idx.add_edge(
                        "HAS_INGREDIENT", eid, nid, canon, source=info.get("source", "inferred")
                    )

            # FITS
            fits = list(info.get("fits") or ())
            is_part = (
                l1 in ("car", "moto", "bike")
                and not l2.endswith(".vehicle")
                or l2 in ("phone.accessory", "tech.printer", "tech.peripheral", "tech.camera")
            )
            if not fits and is_part:
                fits = _match_rules(f"{combined_surf} ; {combined_folded}", VEHICLE_MODELS, limit=3)
            for item in fits:
                canon_m = canonical_fits_model(item)
                if canon_m and (nid := slug_id("model", canon_m)):
                    idx.add_edge("FITS", eid, nid, canon_m, source=info.get("source", "inferred"))

            # ORIGIN
            origin = info.get("origin") or ""
            if not origin and l1 in ("food", "culture", "agri", "fashion"):
                places = _match_rules(combined_surf, PLACES, limit=1)
                origin = places[0] if places else ""
            if origin and (nid := slug_id("place", origin)):
                idx.add_edge("ORIGIN", eid, nid, origin, source=info.get("source", "inferred"))

            # Attributes: material, form_factor, target_audience
            material = info.get("material") or ""
            if not material:
                mats = _match_rules(combined_surf, MATERIAL_RULES, limit=1)
                material = mats[0] if mats else ""
            if material:
                idx.materials.setdefault(eid, material)

            if info.get("form_factor"):
                idx.form_factors.setdefault(eid, info["form_factor"])
            if info.get("target_audience"):
                idx.audiences.setdefault(eid, info["target_audience"])

        for head_w, eids in head_candidates.items():
            if len(eids) <= 3:
                idx.entity_head_lookup[head_w] = eids

        idx.index_places()
        idx.index_ingredient_aliases()
        return idx

    def index_ingredient_aliases(self) -> None:
        """Register spelling synonyms and trailing-e variants onto canonical ingredient nodes."""
        for alias, target in INGREDIENT_SPELLING_ALIASES.items():
            target_words = tuple(target.split())
            alias_words = tuple(alias.split())
            if target_words in self.ingredient_nodes:
                for nid in self.ingredient_nodes[target_words]:
                    if nid not in self.ingredient_nodes[alias_words]:
                        self.ingredient_nodes[alias_words].append(nid)
                for eid in self.ingredient_lookup.get(target, ()):
                    if eid not in self.ingredient_lookup[alias]:
                        self.ingredient_lookup[alias].append(eid)
        for words, nids in list(self.ingredient_nodes.items()):
            if len(words) == 1 and len(words[0]) >= 5 and not words[0].endswith("e"):
                with_e = (words[0] + "e",)
                for nid in nids:
                    if nid not in self.ingredient_nodes[with_e]:
                        self.ingredient_nodes[with_e].append(nid)

    def index_places(self) -> None:
        """The Vietnamese places that have at least one entity, keyed by their folded words. A
        folded form shared by two places is dropped: it cannot say which one is meant."""
        forms: dict[tuple[str, ...], dict[str, tuple[str, ...]]] = defaultdict(dict)
        for node_id, node in self.nodes.items():
            label = node["label"]
            if (
                node["kind"] != REL_KIND["ORIGIN"]
                or not is_vietnamese_place(label)
                or not self.by_node.get(("ORIGIN", node_id))
            ):
                continue
            folded = tuple(normalize(label).split())
            if folded:
                forms[folded][node_id] = tuple(surface(label).split())
            for alias_folded, alias_surf in PLACE_ALIASES.get(node_id, ()):
                forms[alias_folded][node_id] = alias_surf
        self.place_forms = {
            folded: next(iter(ids.items())) for folded, ids in forms.items() if len(ids) == 1
        }

    def resolve_places_from_query(self, query: str) -> tuple[list[str], str]:
        """Place nodes named in a query (longest name first, an unaccented spelling accepted)
        and the words left over, which say what is asked of them ("đặc sản", "đồ gốm")."""
        words = surface(query).split()
        longest = max((len(folded) for folded in self.place_forms), default=0)
        covered = [False] * len(words)
        found: list[tuple[int, str]] = []
        for size in range(min(longest, len(words)), 0, -1):
            for start in range(len(words) - size + 1):
                if any(covered[start : start + size]):
                    continue
                window = words[start : start + size]
                entry = self.place_forms.get(tuple(normalize(word) for word in window))
                if entry and all(
                    token_matches(w, t) for w, t in zip(window, entry[1], strict=True)
                ):
                    covered[start : start + size] = [True] * size
                    found.append((start, entry[0]))
        node_ids = list(dict.fromkeys(node for _, node in sorted(found)))
        rest = " ".join(word for i, word in enumerate(words) if not covered[i])
        return node_ids, rest

    def resolve_stated_countries(self, query: str) -> tuple[list[str], str]:
        """ORIGIN nodes outside the Vietnamese place index (countries, "Cuba", "Milan") that a
        query states right after an origin wording ("xuất xứ từ Nhật Bản"), and the words left
        over. A bare country name is never read this way: "nước hoa Pháp" or "vé máy bay đi
        Nhật" do not ask where goods were made. A longer Vietnamese place at the same position
        wins ("xuất xứ Thái Nguyên" is not Thái Lan)."""
        words = surface(query).split()
        forms: dict[tuple[str, ...], list[str]] = defaultdict(list)
        by_label: dict[str, str] = {}
        for node_id, node in self.nodes.items():
            label = node["label"]
            if (
                node["kind"] == REL_KIND["ORIGIN"]
                and not is_vietnamese_place(label)
                and self.by_node.get(("ORIGIN", node_id))
            ):
                forms[tuple(surface(label).split())].append(node_id)
                by_label[surface(label)] = node_id
        for alias, labels in COUNTRY_ALIASES.items():
            ids = [by_label[surface(x)] for x in labels if surface(x) in by_label]
            known = forms[tuple(alias.split())]
            known.extend(i for i in ids if i not in known)
        for _, after in origin_wording_spans(words):
            start = after
            while start < len(words) and any(token_matches(words[start], x) for x in ORIGIN_LINKS):
                start += 1
            best: tuple[int, list[str]] = (0, [])
            for form, ids in forms.items():
                window = words[start : start + len(form)]
                if ids and len(form) > best[0] and _words_match(window, form):
                    best = (len(form), ids)
            size, ids = best
            if not ids:
                continue
            vietnamese = max(
                (
                    len(accented)
                    for accented in (entry[1] for entry in self.place_forms.values())
                    if _words_match(words[start : start + len(accented)], accented)
                ),
                default=0,
            )
            if vietnamese >= size:
                continue
            # The linking words ("từ nước") belong to the statement, like the country.
            rest = [w for i, w in enumerate(words) if not after <= i < start + size]
            return list(ids), " ".join(rest)
        return [], " ".join(words)

    def resolve_ingredients_from_query(self, query: str) -> tuple[list[str], str]:
        """Ingredient nodes named in a query (longest span first) and the remaining words."""
        words = surface(query).split()
        folded_words = [normalize(w) for w in words]
        longest = max((len(folded) for folded in self.ingredient_nodes), default=0)
        covered = [False] * len(words)
        found: list[tuple[int, str]] = []
        for size in range(min(longest, len(words)), 0, -1):
            for start in range(len(words) - size + 1):
                if any(covered[start : start + size]):
                    continue
                window = words[start : start + size]
                key = tuple(folded_words[start : start + size])
                if not key or any(not w for w in key):
                    continue
                nids = self.ingredient_nodes.get(key)
                if not nids:
                    continue
                valid_nids = []
                for nid in nids:
                    if not self.by_node.get(("HAS_INGREDIENT", nid)):
                        continue
                    label_words = surface(self.nodes[nid]["label"]).split()
                    # Check Vietnamese diacritic agreement ("dưỡng" != "đường", "sữa" != "sứa")
                    # when the matched span has the same word count as a Vietnamese label.
                    label_has_marks = surface(self.nodes[nid]["label"]) != normalize(
                        self.nodes[nid]["label"]
                    )
                    if len(label_words) == size and (label_has_marks or len(key[0]) <= 3):
                        strict = label_has_marks and (
                            any(w != normalize(w) for w in window)
                            or (size == 1 and len(key[0]) <= 3)
                        )
                        if not all(
                            token_matches(w, t, strict=strict)
                            for w, t in zip(window, label_words, strict=True)
                        ):
                            continue
                    valid_nids.append(nid)
                if valid_nids:
                    covered[start : start + size] = [True] * size
                    for nid in valid_nids:
                        found.append((start, nid))
        node_ids = list(dict.fromkeys(nid for _, nid in sorted(found)))
        rest = " ".join(word for i, word in enumerate(words) if not covered[i])
        return node_ids, rest

    def values_of(self, rel: str, entity_ids: list[str]) -> list[str]:
        out: list[str] = []
        for eid in entity_ids:
            for nid in self.by_entity.get((rel, eid), ()):
                if nid not in out:
                    out.append(nid)
        return out

    def entities_of(self, rel: str, value_ids: list[str]) -> list[str]:
        out: list[str] = []
        for nid in value_ids:
            for eid in self.by_node.get((rel, nid), ()):
                if eid not in out:
                    out.append(eid)
        return out

    def _marks_agree(self, query: str, ingredient: str) -> bool:
        """Whether a query written with marks spells this ingredient (given folded) as its
        label does: "miền Trung" does not name "trứng". Labels without marks accept any."""
        key = tuple(ingredient.split())
        labels = [
            surface(self.nodes[node_id]["label"]).split()
            for node_id in self.ingredient_nodes.get(key, ())
        ]
        marked = [
            words
            for words in labels
            if len(words) == len(key) and " ".join(words) != normalize(" ".join(words))
        ]
        if not marked:
            return True
        typed = surface(query).split()
        return any(
            all(
                token_matches(word, wanted, strict=True)
                for word, wanted in zip(typed[start : start + len(key)], words, strict=True)
            )
            for words in marked
            for start in range(len(typed) - len(key) + 1)
        )

    def resolve_origins_from_query(
        self, query: str, rel: str | None = None, cue: str = ""
    ) -> list[str]:
        """Resolve origin entities when S1 missed an ingredient-named drug ('... với Famotidin')
        or a shortened trade name ('... với Telfast')."""
        folded = normalize(query)
        if cue:
            folded = re.sub(r"\b" + re.escape(normalize(cue)) + r"\b", " ", folded)
        accented = surface(query) != normalize(query)
        out: list[str] = []
        for ing_folded, eids in self.ingredient_lookup.items():
            if len(ing_folded) >= 4 and re.search(r"\b" + re.escape(ing_folded) + r"e?\b", folded):
                if accented and not self._marks_agree(query, ing_folded):
                    continue
                for eid in eids:
                    if (rel is None or self.by_entity.get((rel, eid))) and eid not in out:
                        out.append(eid)
        if out:
            return out
        cue_stop = {
            "cung",
            "chung",
            "giong",
            "tuong",
            "thay",
            "the",
            "doi",
            "sang",
            "voi",
            "nhu",
            "cho",
            "cua",
            "khac",
            "ngoai",
            "tru",
            "loai",
            "benh",
            "hoat",
            "chat",
            "thanh",
            "phan",
            "duoc",
            "nguyen",
            "lieu",
            "vung",
            "xuat",
            "nguon",
            "goc",
        }
        for token in folded.split():
            if token in cue_stop:
                continue
            for eid in self.entity_head_lookup.get(token, ()):
                if (rel is None or self.by_entity.get((rel, eid))) and eid not in out:
                    out.append(eid)
        return out

    def resolve_fits_with_rest(self, query: str) -> tuple[list[str], list[str], str]:
        """Return (model_node_ids, fitting_entity_ids, rest_of_query_without_model)."""
        surf = surface(query)
        folded = normalize(query)
        rest_surf = surf
        node_ids: list[str] = []
        for canonical_model, triggers in VEHICLE_MODELS:
            nid = slug_id("model", canonical_model)
            if not (nid and self.by_node.get(("FITS", nid))):
                continue
            matched_trig = None
            for trig in sorted(triggers, key=len, reverse=True):
                if re.search(r"\b" + re.escape(trig) + r"\b", surf):
                    matched_trig = (trig, False)
                    break
                if re.search(r"\b" + re.escape(normalize(trig)) + r"\b", folded):
                    matched_trig = (normalize(trig), True)
                    break
            if matched_trig is not None:
                if nid not in node_ids:
                    node_ids.append(nid)
                trig_text, is_folded = matched_trig
                if not is_folded:
                    rest_surf = re.sub(r"\b" + re.escape(trig_text) + r"\b", " ", rest_surf)
                else:
                    trig_parts = trig_text.split()
                    s_words = rest_surf.split()
                    f_words = [normalize(w) for w in s_words]
                    keep = [True] * len(s_words)
                    for i in range(len(f_words) - len(trig_parts) + 1):
                        if f_words[i : i + len(trig_parts)] == trig_parts:
                            keep[i : i + len(trig_parts)] = [False] * len(trig_parts)
                    rest_surf = " ".join(w for w, k in zip(s_words, keep, strict=True) if k)
                if len(node_ids) >= 2:
                    break
        if not node_ids:
            for model_folded in sorted(self.model_lookup, key=len, reverse=True):
                if len(model_folded) >= 3 and re.search(
                    r"\b" + re.escape(model_folded) + r"\b", folded
                ):
                    nid = self.model_lookup[model_folded]
                    if self.by_node.get(("FITS", nid)) and nid not in node_ids:
                        node_ids.append(nid)
                        m_parts = model_folded.split()
                        s_words = rest_surf.split()
                        f_words = [normalize(w) for w in s_words]
                        keep = [True] * len(s_words)
                        for i in range(len(f_words) - len(m_parts) + 1):
                            if f_words[i : i + len(m_parts)] == m_parts:
                                keep[i : i + len(m_parts)] = [False] * len(m_parts)
                        rest_surf = " ".join(w for w, k in zip(s_words, keep, strict=True) if k)
                        break
        return node_ids, self.entities_of("FITS", node_ids), " ".join(rest_surf.split())

    def resolve_fits_from_query(self, query: str) -> tuple[list[str], list[str]]:
        """Return (model_node_ids, fitting_entity_ids) when a query asks for compatible parts."""
        node_ids, entities, _ = self.resolve_fits_with_rest(query)
        return node_ids, entities
