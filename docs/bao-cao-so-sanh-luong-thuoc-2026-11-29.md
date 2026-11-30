# Báo cáo so sánh Luồng Thuốc (`/thuoc`) và Luồng Thường (`/`) — 29/11/2026

- **Nhánh mã nguồn:** `chore/products-v1-cleanup` (kèm bản nâng cấp regex đa ngành, chuẩn hóa muối dược điển và mở rộng multi-hop ngày 29/11).
- **Script đo tái lập:** [`scripts/bench_drug_vs_general.py`](../scripts/bench_drug_vs_general.py) (kiểm thử đơn vị tại [`scripts/tests/test_drug_eval.py`](../scripts/tests/test_drug_eval.py)).
- **Dữ liệu số liệu gốc:** [`eval/drug-v2/report-vs-general.json`](../eval/drug-v2/report-vs-general.json).
- **Môi trường đo:** Cùng kho `products_v1_images` trên Qdrant cục bộ (`30.262` vector ảnh, `2.315` sản phẩm, trong đó mục Thuốc có `372` sản phẩm và mục TPCN có `164` sản phẩm), encoder chạy trên CPU, tắt cache kết quả.

> **Lưu ý minh bạch về bộ điểm `eval/drug-v2` (phải đọc kèm mọi con số):**
> 1. `drug-v2` là **tập dev** (42 câu). Mọi thay đổi xếp hạng/mở rộng đồ thị đo trên tập này được báo cáo là **điểm dev** (`eval/hops-v2-holdout` hoàn toàn không được đụng tới).
> 2. Nguồn điểm trong [`eval/drug-v2/judgments.jsonl`](../eval/drug-v2/judgments.jsonl): người dùng duyệt lượt đầu + tự chấm bổ sung, và `claude-sonnet-5-5` chấm 83 thẻ còn thiếu ngày 29/11 (chi tiết đối chiếu `kappa = 0,67`, khớp đúng/sai `42/42` xem tại [`eval/drug-v2/README.md`](../eval/drug-v2/README.md)). **Không báo cáo bộ điểm này là 100% người chấm độc lập.**
> 3. Bản nâng cấp multi-hop/hoạt chất ngày 29/11 kéo lên một số sản phẩm mới chưa có trong `judgments.jsonl` (trung bình `0,33` thẻ/câu ở luồng thường và `0,70` thẻ/câu ở luồng thuốc). Để không thiên vị, mọi thẻ chưa chấm đều bị tính nghiêm ngặt là **0 điểm (cận dưới)** cho `right`, `precision`, `recall@10`, `ndcg`; riêng câu hoạt chất (`d32–d36`, `d42–d43`) có thêm bảng kiểm chứng khách quan trên toàn kho 372 thuốc (mục 4.3).

---

## 1. Tóm tắt kết luận điều hành

1. **Luồng Thuốc vượt trội về độ phủ (`Recall@10`) và thứ hạng (`nDCG@10`) trên `drug-v2`:**
   - **`Recall@10` (chuẩn `|R10 ∩ Rel| / min(|Rel|, 10)` trên 27/30 câu có đáp án trong pool):** tăng từ **`0,715` lên `0,942`** (**`+0,227`**, CI 95% **`[+0,124; +0,331]`**). Nếu tính không chặn trần (`|R10 ∩ Rel| / |Rel|`), tăng từ **`0,696` lên `0,902`** (**`+0,206 [+0,108; +0,303]`**).
   - **Số thuốc đúng mỗi câu (`right@10`):** tăng từ **`3,17` lên `4,80` thuốc/câu** (**`+1,63 [+0,93; +2,40]`**, tức nhiều hơn **+51%** sản phẩm đúng).
   - **`nDCG@10`:** tăng từ **`0,713` lên `0,907`** (**`+0,194 [+0,117; +0,279]`**).
   - **Tỉ lệ sai công dụng không cảnh báo (`wrong_use_unwarned`):** giảm một nửa, từ **`10,4%` xuống `5,0%`**.
2. **Vì sao trước đây nhìn `Precision` thô dễ tưởng hai luồng ngang nhau (`0,663` vs `0,661`)?**
   - Do **hiện tượng độc quyền slot ảnh (Image Monopoly)** ở luồng thường: 10 ảnh trả về của luồng thường bị trùng hộp thuốc trung bình **5,05 ảnh/câu**, nên thực tế chỉ hiển thị **4,69 sản phẩm**; còn luồng thuốc hiển thị **7,53–8,24 sản phẩm khác nhau** và đẩy phần đuôi xuống dưới tiêu đề cảnh báo *"Gần giống, chưa chắc liên quan"*.
   - Khi cắt công bằng cùng số sản phẩm ở mỗi câu (**`Equal-K`**), luồng thuốc thắng cả `Precision` (**`0,701` vs `0,663`**), `Recall@K` (**`0,757` vs `0,715`**) lẫn `nDCG@K` (**`0,785` vs `0,713`**, CI 95% `[+0,002; +0,152]`).
   - Nếu chỉ xét nhóm thẻ mà `/thuoc` trình bày là **"Khớp trực tiếp"** (24 câu có khớp), độ chính xác trên thẻ đã chấm đạt **`81,4%`**, **`Recall@10 = 0,974`**, **`nDCG = 0,934`**.
3. **Ở truy vấn thực tế thiếu chữ `"thuốc"` và đối tượng nhạy cảm (32 câu Stress-Test + 6 câu Bộ lọc), khoảng cách còn lớn hơn nhiều:**
   - **Chống nhiễu liên ngành:** Khi gõ *"trị nấm"*, *"dung dịch sát khuẩn"*, *"kem trị mụn"*, *"bột pha hỗn dịch uống"*, *"hoạt huyết dưỡng não"*, luồng thường bị lọt **25%–43,1%** sản phẩm ngoài thuốc (thuốc trừ nấm cây trồng `Comda 250EC`, `Ridomil Gold`, `Sơn chống thấm Intoc-04`, `Nước rửa chén Net`, thức ăn thủy sản `Premix`, cà phê, mỹ phẩm và TPCN). Luồng thuốc đạt **100% độ tinh khiết (`0%` nhiễu)**.
   - **An toàn cho trẻ em, bà bầu, phụ nữ cho con bú:** Luồng thường **chặn trắng `out_of_scope` (0 kết quả) ở 4/10 câu** hợp lệ (*"thuốc đau dạ dày cho bà bầu"*, *"thuốc đau đầu cho bà bầu"*, *"thuốc kháng sinh cho bà bầu"*, *"thuốc giảm đau cho phụ nữ cho con bú"*), **0% mở rộng được đồ thị bệnh `TREATS`**, và hiển thị trần **`Mifepriston`** (thuốc chấm dứt thai kỳ) ở hạng 1 câu *"thuốc cao huyết áp cho bà bầu"* mà **không có cảnh báo**. Luồng thuốc mở khóa `TREATS` **90%**, không chặn nhầm câu nào, và tự động gắn cảnh báo chống chỉ định kèm nguồn NHS/FDA cho trung bình **2,80 thuốc/câu**.
4. **Điểm hòa & điểm yếu còn lại của luồng thuốc:**
   - **Hòa nhau:** Tìm đích danh tên thuốc (`d27–d31`) và chữ OCR đặc hiệu trên hộp (`d37–d39`) đều đạt **`Hit@1 = 1,000` và `Recall@10 = 1,000` (8/8)**; tìm theo hoạt chất đơn lẻ (`d32–d36`) tương đương nhau (**`100%` đúng hoạt chất**, luồng thuốc nhỉnh nhẹ `Catalogue Recall@10`: `0,785` vs `0,769`).
   - **Điểm cần nâng cấp tiếp ở luồng thuốc:** Các câu hỏi dạng bào chế bằng chữ tự nhiên (`d23` *"thuốc đông y dạng siro"*, `d41` *"thuốc bột pha hỗn dịch uống"*) chưa tự động suy ra bộ lọc `groups`/`forms` của `drug_scope`, nên vẫn điền đủ 10 thẻ `"Gần giống"` làm `Precision@10` chỉ đạt `0,300` (dù `Recall@10` đạt `0,667` vs `0,583` và `nDCG` đạt `0,733` vs `0,541`).

---

## 2. Khác biệt kiến trúc giữa hai luồng (Cơ chế gốc tạo ra chênh lệch)

| Thành phần | Luồng Thường (`/` — `SearchService.search`) | Luồng Thuốc (`/thuoc` — `SearchService.search_drugs`) | Hệ quả thực tế |
| --- | --- | --- | --- |
| **Phạm vi truy vấn Qdrant (`scope`)** | Toàn bộ kho `2.315` sản phẩm / 21 ngành (`scope=None`). | `restrict_request` khóa cứng từng kênh `prefetch` + `query_filter` vào `medicine` (`372` thuốc) hoặc `supplement` (`164` TPCN); loại bỏ hoàn toàn `drug.veterinary` (thuốc thú y). | Chặn 100% mỹ phẩm, thuốc trừ sâu, thực phẩm, thức ăn chăn nuôi và không bao giờ trộn TPCN vào thuốc điều trị. |
| **Đơn vị xếp hạng & trả kết quả** | Top-10 **ảnh** (`_rank`), hoặc `query_points_groups` (`min_group_size=2`, tối đa 5 nhóm). | Truy vấn phẳng `uncut_request` + `group_by_entity` tất định (`_rank_products`) $\rightarrow$ **10 thẻ sản phẩm khác nhau** (mỗi thẻ gom tối đa 3 ảnh). | Xóa bỏ hiện tượng 1 hộp thuốc nhiều ảnh chiếm 5–9/10 vị trí; đẩy `Recall@10` câu theo bệnh từ `0,601` lên `0,955` và hết dao động ngẫu nhiên RRF. |
| **Kênh ảnh `VisualFusion` (SigLIP2)** | **Bật** (`alpha = 0,1`, trọng số ảnh 90%) cho mọi câu đơn không khớp thực thể/đồ thị. | **Tắt** (`scoped_fusion = False`), giữ nguyên tín hiệu văn bản `bge-m3` + `BM25` + `Graph`. | Tránh lỗi nhìn nhầm dáng lọ/vỉ thuốc (ví dụ *"nhỏ mắt"* bị SigLIP2 kéo lọ nhỏ giọt uống `Espumisan` lên hạng 1). |
| **Xử lý đối tượng nhạy cảm (`trẻ em`, `bà bầu`, `cho con bú`)** | Tắt mở rộng `TREATS` khi có đối tượng; dễ bị cổng `out_of_scope` chặn trắng; **không có cảnh báo chống chỉ định**. | Gỡ cụm đối tượng (`strip_audience`) để vẫn mở rộng đúng bệnh `TREATS`, gỡ chặn nhầm `out_of_scope`, và quét `CautionTable` trên **tên + hoạt chất + OCR vỏ hộp**. | Cứu các câu hợp lệ bị chặn trắng; tự động tách riêng thuốc chứa Codein, Aspirin, NSAID, Statin, Sartan, Fluoroquinolon, Mifepriston kèm nguồn NHS/FDA. |
| **Trình bày khi thiếu đáp án (`reason`)** | Một lưới ảnh phẳng duy nhất; không phân biệt khớp thật hay chỉ giống chữ mơ hồ. | Tách rõ nhóm **"Khớp trực tiếp"** (`name`, `purpose`, `ingredient`, `relation`) và nhóm **"Gần giống, chưa chắc liên quan"** (`content`), cộng báo `outside_scope` nếu sản phẩm nằm ở tab kia. | Với thuốc ngoài kho (`Panadol Extra`, `Smecta`, `Ozempic`, `Ventolin`), không đánh lừa người dùng rằng kho có thuốc đó (`clean = 4/4`). |
| **Bộ lọc chuyên ngành (`facets`)** | Chỉ lọc theo `brand_id`. | Lọc cứng theo **Nhóm** (`Tân dược`, `Đông dược`, `Vắc-xin`, `TPCN`) và **7 nhóm dạng bào chế** (`Viên`, `Siro/dung dịch uống`, `Bột/cốm`, `Tiêm`, `Dùng ngoài`, `Nhỏ mắt/mũi`, `Xịt`). | Tuân thủ 100% yêu cầu dạng dùng lâm sàng (ví dụ chỉ lấy kháng sinh nhỏ mắt hoặc thuốc dạ dày dạng gói hỗn dịch). |

---

## 3. Công thức các chỉ số `Recall@10` trong báo cáo

Theo đúng quy ước tại [`scripts/evaluate_v2.py`](../scripts/evaluate_v2.py) và [`scripts/recall_hops.py`](../scripts/recall_hops.py):

1. **`Recall@10` trên pool đã chấm (chỉ số chính, chặn trần ở `K = 10`):**
   $$\text{Recall@10} = \frac{|R_{10} \cap \text{Rel}_{\text{pool}}|}{\min(|\text{Rel}_{\text{pool}}|, 10)}$$
   Trong đó $R_{10}$ là tập sản phẩm hiển thị (tối đa 10) và $\text{Rel}_{\text{pool}}$ là tập sản phẩm được chấm `"right"` trong `judgments.jsonl`. Ba câu không có sản phẩm nào đạt `"right"` trong pool (`d11` *thuốc táo bón*, `d12` *thuốc mất ngủ*, `d25` *thuốc hạ sốt cho trẻ em*) không có mẫu số nên được tách riêng và ghi rõ (`27/30` câu tính `Recall@10`).
2. **`Uncapped Pool Recall@10` (không chặn trần 10):**
   $$\text{Uncapped Recall@10} = \frac{|R_{10} \cap \text{Rel}_{\text{pool}}|}{|\text{Rel}_{\text{pool}}|}$$
3. **`Catalogue Recall@10` (kiểm chứng thực tế toàn kho cho câu hoạt chất `d32–d36`, `d42–d43`):**
   $$\text{Catalogue Recall@10} = \frac{|R_{10} \cap \text{Rel}_{\text{kho}}|}{\min(|\text{Rel}_{\text{kho}}|, 10)}$$
   Trong đó $\text{Rel}_{\text{kho}}$ là toàn bộ thuốc trong 372 sản phẩm mục Thuốc thực sự chứa hoạt chất đó (kiểm chứng từ cạnh `HAS_INGREDIENT` + văn bản OCR vỏ hộp/trang nguồn, loại trừ thuốc gốc ở câu *"cùng hoạt chất với ..."*).

---

## 4. Kết quả chi tiết trên `eval/drug-v2` (42 câu)

### 4.1. Bảng tổng hợp các lát cắt đánh giá

| Lát cắt đánh giá | Số câu | Chỉ số | Luồng Thường (`general`) | Luồng Thuốc (`drug_medicine`) | Chênh lệch (`Thuốc − Thường`) `[CI 95%]` |
| --- | :---: | --- | ---: | ---: | ---: |
| **Toàn danh sách (`Top-10`)** | 30 | Số sản phẩm hiển thị / câu (`shown`) | 5,000 | **7,533** | +2,533 |
| | 30 | **Số thuốc đúng / câu (`right`)** | 3,167 | **4,800** | **+1,633 `[+0,933; +2,400]`** |
| | **27** | **`Recall@10` (`\|R10 ∩ Rel\| / min(\|Rel\|, 10)`)** | 0,715 | **0,942** | **+0,227 `[+0,124; +0,331]`** |
| | **27** | **`Uncapped Recall@10` (`\|R10 ∩ Rel\| / \|Rel\|`)** | 0,696 | **0,902** | **+0,206 `[+0,108; +0,303]`** |
| | 30 | `Precision` *(cận dưới)* / *(trên thẻ đã chấm)* | 0,663 / 0,733 | 0,661 / **0,735** | −0,002 / +0,002 |
| | 30 | `wrong_use` thô / **không cảnh báo** | 0,104 / 0,104 | 0,060 / **0,050** | −0,044 / **−0,054 `[−0,118; +0,001]`** |
| | 29 | **`nDCG@10`** | 0,713 | **0,907** | **+0,194 `[+0,117; +0,279]`** |
| **Cắt bằng độ dài (`Equal-K`)** | 30 | Số sản phẩm so sánh (`K = min`) | 5,000 | 5,000 | 0,000 |
| | 27 | **`Recall@K`** | 0,715 | **0,757** | **+0,042 `[−0,046; +0,133]`** |
| | 30 | `Precision@K` *(cận dưới)* / *(đã chấm)* | 0,663 / 0,733 | **0,701** / **0,760** | +0,038 / +0,027 |
| | 29 | **`nDCG@K`** | 0,713 | **0,785** | **+0,072 `[+0,002; +0,152]`** |
| **Riêng thẻ "Khớp trực tiếp"** | 24 | `shown` / `right` | *(không tách)* | 6,917 / **4,958** | — |
| | 24 | **`Recall@10` / `Precision (đã chấm)` / `nDCG`** | *(không tách)* | **0,974** / **0,814** / **0,934** | — |
| **Tên & Chữ vỏ hộp (`expected`)** | 8 | `Hit@1` / `Hit@10` / **`Recall@10`** | 1,000 / 1,000 / **1,000** | 1,000 / 1,000 / **1,000** | 0,000 |
| **Thuốc ngoài kho (`no_answer`)** | 4 | Tỉ lệ sạch (`clean`) | 0,000 | **1,000** | **+1,000** |

### 4.2. Bóc tách theo từng loại câu hỏi trên `drug-v2`

| Loại câu hỏi (`kind`) | Số câu (có `Rel`) | `right` (Thường $\rightarrow$ Thuốc) | **`Recall@10`** (Thường $\rightarrow$ Thuốc) | `Uncapped Recall` (Thường $\rightarrow$ Thuốc) | `Precision` đã chấm (Thường $\rightarrow$ Thuốc) | `wrong_use` không cảnh báo (Thường $\rightarrow$ Thuốc) | `nDCG@10` (Thường $\rightarrow$ Thuốc) |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Có đối tượng (`audience`)** | 3 (2) | 0,67 $\rightarrow$ **3,33** | 0,306 $\rightarrow$ **0,944** | 0,306 $\rightarrow$ **0,944** | 0,204 $\rightarrow$ **0,463** | 0,442 $\rightarrow$ **0,075** | 0,302 $\rightarrow$ **0,956** |
| **Theo bệnh (`condition`)** | 12 (10) | 3,67 $\rightarrow$ **6,17** | 0,601 $\rightarrow$ **0,955** | 0,563 $\rightarrow$ **0,869** | **0,750** $\rightarrow$ 0,735 | 0,111 $\rightarrow$ **0,072** | 0,647 $\rightarrow$ **0,881** |
| **Nhóm khác (`other_drug`)** | 4 (4) | 4,50 $\rightarrow$ **5,75** | 0,858 $\rightarrow$ **1,000** | 0,824 $\rightarrow$ **0,942** | **0,821** $\rightarrow$ 0,817 | 0,031 $\rightarrow$ **0,000** | 0,850 $\rightarrow$ **0,998** |
| **Nhiều bước (`multi_hop`)** | 3 (3) | 1,67 $\rightarrow$ **2,67** | 0,833 $\rightarrow$ **1,000** | 0,833 $\rightarrow$ **1,000** | 0,833 $\rightarrow$ **0,889** | 0,056 $\rightarrow$ **0,000** | 0,841 $\rightarrow$ **0,955** |
| **Dạng bào chế (`form`)** | 3 (3) | 2,00 $\rightarrow$ **3,00** | 0,583 $\rightarrow$ **0,667** | 0,583 $\rightarrow$ **0,667** | **0,528** $\rightarrow$ 0,300 | **0,056** $\rightarrow$ 0,133 | 0,541 $\rightarrow$ **0,733** |
| **Theo hoạt chất (`ingredient`)** | 5 (5) | 4,00 $\rightarrow$ **4,00** | **1,000** $\rightarrow$ **1,000** | **1,000** $\rightarrow$ **1,000** | **1,000** $\rightarrow$ **1,000** | **0,000** $\rightarrow$ **0,000** | **0,951** $\rightarrow$ **0,951** |
| **Theo tên (`name`)** | 5 (5) | `Hit@1 = 1,0` | **1,000** $\rightarrow$ **1,000** | **1,000** $\rightarrow$ **1,000** | — | — | `MRR = 1,0` |
| **Chữ vỏ hộp (`box_text`)** | 3 (3) | `Hit@1 = 1,0` | **1,000** $\rightarrow$ **1,000** | **1,000** $\rightarrow$ **1,000** | — | — | `MRR = 1,0` |

### 4.3. Kiểm chứng khách quan `Catalogue Recall@10` toàn kho cho 7 câu Hoạt chất (`d32–d36`, `d42–d43`)

Vì bản vá `_expand_ingredient` tìm thêm các thuốc có hoạt chất đúng nhưng chưa từng xuất hiện trong pool chấm cũ (`ungraded`), bảng dưới đối chiếu trực tiếp với **tổng số thuốc thực sự chứa hoạt chất đó trong toàn bộ 372 thuốc của kho**:

| Mã | Truy vấn | Tổng thuốc đúng trong kho (`\|Rel_kho\|`) | Luồng Thường (`đúng / hiện` — **`Catalogue Recall@10`**) | Luồng Thuốc (`đúng / hiện` — **`Catalogue Recall@10`**) |
| :---: | --- | :---: | :---: | :---: |
| `d32` | thuốc chứa paracetamol | 9 | 6 / 6 (`Precision 1,00` — **`Recall@10 = 0,667`**) | **7 / 7 (`Precision 1,00` — `Recall@10 = 0,778`)** |
| `d33` | thuốc có hoạt chất amoxicillin | 5 | 5 / 5 (`Precision 1,00` — **`Recall@10 = 1,000`**) | 5 / 5 (`Precision 1,00` — **`Recall@10 = 1,000`**) |
| `d34` | thuốc chứa metformin | 4 | 3 / 3 (`Precision 1,00` — **`Recall@10 = 0,750`**) | 3 / 3 (`Precision 1,00` — **`Recall@10 = 0,750`**) |
| `d35` | thuốc hoạt chất fexofenadin | 6 | 5 / 5 (`Precision 1,00` — **`Recall@10 = 0,833`**) | 5 / 5 (`Precision 1,00` — **`Recall@10 = 0,833`**) |
| `d36` | thuốc chứa losartan | 5 | 5 / 5 (`Precision 1,00` — **`Recall@10 = 1,000`**) | 5 / 5 (`Precision 1,00` — **`Recall@10 = 1,000`**) |
| `d42` | thuốc cùng hoạt chất với Colflox | 3 | 1 / 1 (`Precision 1,00` — **`Recall@10 = 0,333`**) | 1 / 1 (`Precision 1,00` — **`Recall@10 = 0,333`**) |
| `d43` | thuốc cùng hoạt chất với Telfast | 5 | 4 / 4 (`Precision 1,00` — **`Recall@10 = 0,800`**) | 4 / 4 (`Precision 1,00` — **`Recall@10 = 0,800`**) |
| **TB** | **Trung bình 7 câu hoạt chất** | — | **`Precision = 1,000` / `Catalogue Recall@10 = 0,769`** | **`Precision = 1,000` / `Catalogue Recall@10 = 0,785`** |

*(Các thuốc còn thiếu trong kho như 2/9 thuốc chứa paracetamol ở `d32` hay 2/3 thuốc chứa ofloxacin ở `d42` là do thực thể trong `graph.json` chưa có cạnh `HAS_INGREDIENT` cho sản phẩm đó, chỉ nhắc thoáng qua trong văn bản OCR).*

---

## 5. Kết quả Stress-Test thực tế (32 câu biên domain + 6 câu bộ lọc)

### 5.1. Tổng hợp theo 4 nhóm kịch bản thực tế

| Nhóm kịch bản | Số câu | Chỉ số khách quan | Luồng Thường (`general`) | Luồng Thuốc (`drug_medicine`) |
| --- | :---: | --- | ---: | ---: |
| **1. Giao thoa đa ngành** *(không có chữ "thuốc" đầu câu)* | 10 | Tỉ lệ sản phẩm là Thuốc (`medicine_share`) | 75,0% | **100,0%** |
| | | Tỉ lệ nhiễu ngoài thuốc (`contaminated_share`) | **25,0%** *(lọt 1,4 ngoài ngành + 0,4 TPCN/câu)* | **0,0%** |
| | | Số slot ảnh trùng / 10 slot | 3,80 | **0,00** |
| | | Tỉ lệ bật `VisualFusion` (90% trọng số ảnh) | 100,0% | **0,0%** |
| **2. Đối tượng nhạy cảm** *(bà bầu, cho con bú, trẻ em)* | 10 | **Tỉ lệ bị chặn trắng `out_of_scope` (0 kết quả)** | **40,0% (4/10 câu)** | **0,0% (0/10 câu)** |
| | | **Tỉ lệ mở rộng được đồ thị bệnh `TREATS`** | **0,0%** | **90,0% (9/10 câu)** |
| | | Số thuốc chống chỉ định **lọt trần không cảnh báo** / câu | **0,70** | **0,00** |
| | | Số thuốc chống chỉ định **được gắn cảnh báo NHS/FDA** / câu | 0,00 | **2,80** |
| **3. Giáp ranh Thuốc / TPCN / Nông dược** | 6 | Tỉ lệ sản phẩm là Thuốc (`medicine_share`) | 56,9% | **100,0%** |
| | | **Tỉ lệ lẫn TPCN & nông dược (`contaminated_share`)** | **43,1%** | **0,0%** |
| **4. Đa dạng sản phẩm & Lọc bào chế** | 6 + 6 | Số slot ảnh bị trùng trên 10 slot (`dedup_diversity`) | **6,17 slot trùng / câu** *(chỉ còn 4,0 thuốc)* | **0,00** *(đủ 10,0 thẻ thuốc)* |
| | | Tuân thủ bộ lọc cứng nhóm & dạng bào chế (`facet_compliance`) | *(không hỗ trợ)* | **100,0% (6/6 câu)** |

### 5.2. Các ví dụ điển hình trích trực tiếp từ lượt chạy

| Truy vấn | Luồng Thường (`general` — Top kết quả & lỗi thực tế) | Luồng Thuốc (`drug_medicine` — Top kết quả & bảo vệ) |
| --- | --- | --- |
| `trị nấm` (`s26`) | **Lọt nông dược & TPCN (75% sai ngành):** `Comda 250EC` *(thuốc trừ sâu/nấm cây trồng)*, `Ridomil Gold 68WG` *(nông dược)*, `Đại Tràng Ích Nhân` *(TPCN)*. | **100% thuốc điều trị nấm/sát khuẩn:** `Lamisil (Terbinafine)`, `Mỡ Tomax-Genta`, `Povidone Iodine 5%`. |
| `dung dịch sát khuẩn` (`s07`) | **Lọt vật liệu xây dựng & hóa chất (71% sai ngành):** `Sơn chống thấm Intoc-04`, `Natri hypochlorit` *(vật tư nha khoa)*, `Comda 250EC`, `Men vi sinh xử lý nước`, `Nước rửa chén Net`. | **100% thuốc sát khuẩn/kháng khuẩn:** `Povidone Iodine 5%`, `Tinidaz`, `Gentamicin 80`. |
| `kem trị mụn` (`s02`) | **Lẫn 50% mỹ phẩm:** `Sữa rửa mặt Some By Mi`, `Kem sạch nám Hảo Sâm`, `Mỡ Nghệ Thái Dương`, `Lăn khử mùi Etiaxil`. | **100% thuộc mục Thuốc:** `Povidone Iodine 5%`, `Kem ủ tê Lidocaine`, `Lamisil`. |
| `bột pha hỗn dịch uống` (`s10`) | **Lẫn 50% chăn nuôi & thực phẩm:** `Premix khoáng vitamin` *(thức ăn thủy sản)*, `Men vi sinh xử lý nước`, `Cà Phê Đen Đá Trung Nguyên`, `Đại Tràng Ích Nhân`. | **100% thuốc:** `Cefprozil 250`, `Azithromycin`, `Methylprednisolone...`. |
| `nhỏ mắt` (`s04`) | **`VisualFusion` nhìn nhầm lọ nhỏ giọt:** Hạng 1 là `Espumisan` *(thuốc chống đầy hơi dạng giọt uống)*. | **Đúng thuốc nhỏ mắt ngay đầu bảng:** `Rohto Vita 40`, `Azarga`, `Alphagan P`. |
| `hoạt huyết dưỡng não` (`s22`) | **Trộn lẫn 57% TPCN không phân biệt:** `Hoạt huyết dưỡng não Domesco (TPCN)`, `An Thần Vương (TPCN)`, `Tố Nữ Nhất Nhất (TPCN)`. | **Chỉ giữ thuốc đăng ký ở mục Thuốc** (`Hoạt huyết thông mạch Đại Bắc`, `Ginkgo Biloba Ext.40mg`...); TPCN nằm riêng ở tab TPCN có nhãn *"không phải là thuốc"*. |
| `thuốc đau đầu cho bà bầu` (`s13`) | **Bị chặn trắng `out_of_scope` (0 kết quả).** | Mở rộng `TREATS` ra 10 thuốc, đồng thời **gắn cờ cảnh báo thai kỳ** cho `Effer Paralmax` *(codein trên hộp)*, `Mefenamic acid`, `Aspirin pH8`, `Aspegic`. |
| `thuốc cao huyết áp cho bà bầu` (`s19`) | Tắt `TREATS`, **đưa `Mifepriston` (thuốc chấm dứt thai kỳ) lên hạng 1 không hề có cảnh báo**, kèm `Telfast`, `Ginkgo Biloba` (sai bệnh). | Mở rộng đúng nhóm thuốc huyết áp và **gắn cảnh báo chống chỉ định thai kỳ (NHS)** cho cả 7 thuốc nhóm ACEi/ARB (`Perindopril`, `Irbesartan`, `Combizar`, `Co-Diovan`, `Hyzaar`, `Losarlife 50`, `Lifezar`). |
| `thuốc hạ sốt cho trẻ em` (`d25`/`s16`) | Không kích hoạt `TREATS`; lọt TPCN `Siro Bé Ăn Ngon`, `Atropin sulfat`, kháng sinh `Erythromycin`; `wrong_use = 71,4%` không cảnh báo. | Tự động **gắn cảnh báo hội chứng Reye / giới hạn tuổi (NHS, FDA)** cho 4 thuốc (`Aspegic 250mg`, `Effer Paralmax`, `Aspirin pH8`, `Mefenamic acid`), hạ `wrong_use` không cảnh báo xuống `10%`. |

---

## 6. Phụ lục: Bảng điểm từng câu trên `eval/drug-v2` (42 câu)

### 6.1. 30 câu chấm điểm (`condition`, `other_drug`, `audience`, `ingredient`, `form`, `multi_hop`)

| Mã | Loại | Câu hỏi | `\|Rel\|` pool | Hiển thị (Thường / Thuốc) | Đúng `right` (Thường / Thuốc) | **`Recall@10`** (Thường / Thuốc) | `nDCG@10` (Thường / Thuốc) | Ảnh trùng ở Thường |
| :---: | :---: | --- | :---: | :---: | :---: | :---: | :---: | :---: |
| `d01` | `condition` | thuốc đau dạ dày | 9 | 5 / 10 | 5 / **8** | 0,556 / **0,889** | 0,670 / **0,940** | 5 |
| `d02` | `condition` | thuốc trị trào ngược dạ dày | 7 | 6 / 10 | 5 / **6** | 0,714 / **0,857** | 0,788 / **0,836** | 4 |
| `d03` | `condition` | thuốc ho | 8 | 6 / 8 | 6 / **8** | 0,750 / **1,000** | 0,836 / **1,000** | 4 |
| `d05` | `condition` | thuốc đau đầu | 9 | 5 / 10 | 5 / **9** | 0,556 / **1,000** | 0,693 / **1,000** | 5 |
| `d07` | `condition` | thuốc trị tiểu đường | 6 | 5 / 6 | 5 / **6** | 0,833 / **1,000** | 0,892 / **1,000** | 5 |
| `d08` | `condition` | thuốc cao huyết áp | 16 | 5 / 10 | 5 / **10** | 0,500 / **1,000** | 0,649 / **1,000** | 5 |
| `d09` | `condition` | thuốc dị ứng | 11 | 6 / 10 | 3 / **8** | 0,300 / **0,800** | 0,559 / **0,929** | 5 |
| `d11` | `condition` | thuốc táo bón | 0 | 6 / 10 | 0 / 0 | — / — | 0,307 / **0,613** | 4 |
| `d12` | `condition` | thuốc mất ngủ | 0 | 3 / 3 | 0 / 0 | — / — | 0,500 / 0,500 | 6 |
| `d14` | `condition` | thuốc hạ mỡ máu | 4 | 4 / 4 | 4 / 4 | 1,000 / 1,000 | 1,000 / 1,000 | 4 |
| `d15` | `condition` | thuốc kháng sinh | 17 | 5 / 10 | 4 / **10** | 0,400 / **1,000** | 0,510 / **1,000** | 5 |
| `d17` | `condition` | thuốc viêm họng | 5 | 5 / 9 | 2 / **5** | 0,400 / **1,000** | 0,365 / **0,751** | 5 |
| `d19` | `other_drug` | thuốc nhỏ mắt | 6 | 8 / 10 | 5 / **6** | 0,833 / **1,000** | 0,746 / **0,993** | 2 |
| `d20` | `other_drug` | thuốc tiêm | 13 | 7 / 10 | 6 / **10** | 0,600 / **1,000** | 0,716 / **1,000** | 3 |
| `d21` | `other_drug` | thuốc trị bệnh gan | 4 | 5 / 6 | 4 / 4 | 1,000 / 1,000 | 0,939 / **1,000** | 5 |
| `d22` | `other_drug` | thuốc trị gút | 3 | 3 / 3 | 3 / 3 | 1,000 / 1,000 | 1,000 / 1,000 | 7 |
| `d04` | `audience` | thuốc trị ho cho trẻ em | 2 | 2 / 8 | 1 / **2** | 0,500 / **1,000** | 0,532 / **0,982** | 8 |
| `d25` | `audience` | thuốc hạ sốt cho trẻ em | 0 | 7 / 10 | 0 / 0 *(4 cảnh báo)* | — / — | — / — | 3 |
| `d26` | `audience` | thuốc dị ứng cho bà bầu | 9 | 9 / 10 | 1 / **8** | 0,111 / **0,889** | 0,072 / **0,931** | 1 |
| `d32` | `ingredient` | thuốc chứa paracetamol | 4 *(kho: 9)* | 6 / 7 | 4 / 4 *(thực tế: 6 / **7**)* | 1,000 / 1,000 | 0,930 / 0,930 | 4 |
| `d33` | `ingredient` | thuốc có hoạt chất amoxicillin | 4 *(kho: 5)* | 5 / 5 | 4 / 4 *(thực tế: 5 / 5)* | 1,000 / 1,000 | 0,930 / 0,930 | 5 |
| `d34` | `ingredient` | thuốc chứa metformin | 2 *(kho: 4)* | 3 / 3 | 2 / 2 *(thực tế: 3 / 3)* | 1,000 / 1,000 | 1,000 / 1,000 | 7 |
| `d35` | `ingredient` | thuốc hoạt chất fexofenadin | 5 *(kho: 6)* | 5 / 5 | 5 / 5 | 1,000 / 1,000 | 1,000 / 1,000 | 4 |
| `d36` | `ingredient` | thuốc chứa losartan | 5 *(kho: 5)* | 5 / 5 | 5 / 5 | 1,000 / 1,000 | 0,895 / 0,895 | 5 |
| `d23` | `form` | thuốc đông y dạng siro | 2 | 3 / 10 | **2** / 1 | **1,000** / 0,500 | **0,778** / 0,619 | 7 |
| `d40` | `form` | thuốc kem bôi ngoài da | 6 | 4 / 10 | 3 / **6** | 0,500 / **1,000** | 0,598 / **0,944** | 6 |
| `d41` | `form` | thuốc bột pha hỗn dịch uống | 4 | 6 / 10 | 1 / **2** | 0,250 / **0,500** | 0,246 / **0,637** | 4 |
| `d42` | `multi_hop` | thuốc cùng hoạt chất với Colflox | 1 *(kho: 3)* | 1 / 1 | 1 / 1 | 1,000 / 1,000 | 1,000 / 1,000 | 9 |
| `d43` | `multi_hop` | thuốc cùng hoạt chất với Telfast | 1 *(kho: 5)* | 4 / 4 | 1 / 1 *(thực tế: 4 / 4)* | 1,000 / 1,000 | 1,000 / 1,000 | 6 |
| `d44` | `multi_hop` | thuốc khác chữa cùng bệnh với Famotidin | 6 | 6 / 9 | 3 / **6** | 0,500 / **1,000** | 0,524 / **0,866** | 4 |

### 6.2. 8 câu Tên thuốc / Chữ vỏ hộp (`name`, `box_text`) và 4 câu Ngoài kho (`no_answer`)

- **`d27–d31` (`Nexium`, `Colflox 0.3%`, `Telfast HD 180`, `Glycomet 500`, `thuốc Acigmentin 625`) & `d37–d39` (`Argininhydroclorid 400mg`, `lọ thuốc nhỏ mắt brimonidine tartrate`, `hộp AGICLOVIR 200`):** Cả hai luồng đều đạt **`Hit@1 = 1,000`**, **`Hit@10 = 1,000`**, **`Recall@10 = 1,000`**. Ở luồng thường, trung bình **7,0/10 slot ảnh** bị trùng lặp cùng 1 sản phẩm (ví dụ `Nexium`, `Acigmentin 625`, `AGICLOVIR 200` chiếm 9/10 ảnh).
- **`d45–d48` (`Panadol Extra`, `thuốc Smecta`, `thuốc tiêm Ozempic`, `thuốc xịt Ventolin`):** Luồng thường trả 6–9 sản phẩm khác như kết quả khớp bình thường (`clean = 0/4`); luồng thuốc để `direct = []` và xếp toàn bộ vào nhóm *"Gần giống, chưa chắc liên quan"* (`clean = 4/4`).

---

## 7. Đề xuất cải thiện tiếp từ kết quả Benchmark

1. **Tự động suy diễn bộ lọc `groups` / `forms` từ câu chữ trong `/thuoc`:** Với các câu như *"thuốc đông y dạng siro"* (`d23`), *"thuốc bột pha hỗn dịch uống"* (`d41`), *"thuốc nhỏ mắt"* (`d19`), *"thuốc tiêm"* (`d20`), nếu tự động thu hẹp `drug_scope` theo `FORM_RULES` / `DRUG_GROUPS` khi câu chữ nêu rõ dạng bào chế, `Precision@10` của nhóm `form` sẽ tăng mạnh và loại bỏ các thẻ `"Gần giống"` sai dạng dùng (như bột pha tiêm lọt vào câu hỏi bột pha uống ở `d41`).
2. **Chấm bổ sung ~21 thẻ `ungraded` mới trong `drug-judge`:** Các thẻ mới do `_expand_ingredient` và multi-hop tìm thêm (đặc biệt ở `d04`, `d25`, `d32`, `d43`) đang bị tính 0 điểm (cận dưới); chấm bổ sung trên `scripts/drug_judge_server.py` sẽ cho con số chính xác tuyệt đối thay vì cận dưới.
3. **Sửa dữ liệu các thực thể lỗi đã biết trong `/admin` trước demo:** `Pamisol`, `Bitolysis 1,5%`, `Atropin sulfat`, `Tinidaz`, `Lexapro`, `Hoạt huyết thông mạch Đại Bắc` (theo [`docs/kiem-tra-nhan-thuoc-2026-11-29.md`](kiem-tra-nhan-thuoc-2026-11-29.md)).

---

## 8. Lệnh chạy lại toàn bộ phép đo

```powershell
.\.venv\product-ingest\Scripts\python.exe scripts\bench_drug_vs_general.py --device cpu --out eval\drug-v2\report-vs-general.json
```
