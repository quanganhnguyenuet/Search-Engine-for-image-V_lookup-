# 30/11/2026: nhận xét luồng search và bộ đo showcase-v1 (100 câu, luồng thường và luồng thuốc)

**Mã:** nhánh `chore/products-v1-cleanup`, chưa commit, đã có 2 sửa đổi định tuyến tối 30/11 ([bao-cao-dinh-tuyen-va-tuning-2026-11-30.md](bao-cao-dinh-tuyen-va-tuning-2026-11-30.md)).
**Bộ câu:** [eval/showcase-v1](../eval/showcase-v1/README.md) (sha256 `240e6d8f…`). **Kết quả gốc:** `data/processed/products-v1/eval/runs/showcase-v1-2026-11-30/` (không nằm trong git). Chạy một lần, trong tiến trình, GPU RTX 3050 4 GB, Qdrant cục bộ.

---

## 1. Nhận xét về luồng search

### Điểm mạnh (có số đo)

1. **Hiểu tên, hãng và quan hệ qua đồ thị là điểm mạnh nhất.** Tên sản phẩm: Hit@1 = 1,0, kể cả gõ không dấu. "A và B": luôn có đủ cả hai. Đặc sản theo tỉnh: 5/5. Hãng: 100% sản phẩm hiện ra đúng hãng. Silver held-out: 0,983.
2. **Một đường xử lý, không gọi LLM lúc tìm.** P50 khoảng 40–55 ms. Mọi kết quả đều có trace giải thích được (vì sao ảnh này lên, nhờ cạnh nào).
3. **An toàn được thiết kế từ đầu.** "Không chứa X": 0 rò rỉ ở cả 2 luồng. Câu ngoài phạm vi: 7/7 bị từ chối. Luồng thuốc gắn cảnh báo cho trẻ em, bà bầu, cho con bú và tách thực phẩm chức năng ra khỏi thuốc.
4. **Luồng thuốc tách riêng mang lại lợi ích thật** (mục 4).
5. **Cách đo nghiêm túc:** có dev và held-out, khoảng tin cậy, chấm tay cho câu mô tả và thuốc, và các báo cáo nói rõ giới hạn.

### Điểm yếu (xếp theo mức ảnh hưởng)

1. **Luồng thường trả 10 ảnh nhưng chỉ khoảng 3–5 sản phẩm.** Với câu rộng (hãng, nhóm hàng), số sản phẩm thấy được bị giới hạn dù ảnh nào cũng đúng. Hãng: P = 1,0 nhưng Recall@10 tính theo sản phẩm chỉ 0,80 (IKEA 0,56 vì 9 sản phẩm mà chỉ hiện 5). Nhóm hàng: hiện 2–6 sản phẩm, Recall@10 0,35. Luồng thuốc đã giải quyết bằng thẻ sản phẩm; luồng thường thì chưa.
2. **Hiểu tiếng Việt bằng luật nên dễ vỡ.** Ví dụ trong bộ này: câu "hãng sản xuất X còn bán gì" vẫn hiện chính X (2/7 câu), vì chỉ chữ "khác" được hiểu là loại trừ, còn "còn … gì" thì không. "Dụng cụ cầm tay" kéo cả máy đo điện tim cầm tay và đồ tập tay. `pipeline.py` đã hơn 3.000 dòng luật, mỗi luật mới có thể làm hỏng luật cũ.
3. **Phụ thuộc vào nhãn do LLM sinh.** Loại hàng, công dụng (TREATS) và hoạt chất do Gemini gắn, chưa dược sĩ duyệt và còn thiếu. "Thuốc trị ung thư" bị tính sai Osimertinib và Tamoxifen vì thiếu cạnh. Nhãn loại hàng không có trong văn bản được tìm, nên câu chung chung yếu (held-out Recall@10 0,64).
4. **Luồng thường chưa xử lý câu có đối tượng.** 3/4 câu "thuốc … cho bà bầu / khi mang thai / cho con bú" bị từ chối, và không có cảnh báo.
5. **SigLIP2 hiểu tiếng Việt kém**, nên phải định tuyến trộn ảnh. Câu có màu sắc vẫn để ảnh quyết định 90%.
6. **Vận hành:** chỉ một luồng GPU (khoảng 2–3 câu/giây). Truy vấn gom nhóm của Qdrant không ổn định (15/751 câu ra kết quả khác nhau giữa các lần chạy). Chưa có log câu hỏi thật của người dùng để đo.

### Đề xuất (theo thứ tự)

1. **Đa dạng sản phẩm cho câu rộng ở luồng thường**: giới hạn số ảnh mỗi sản phẩm, hoặc dùng thẻ sản phẩm như luồng thuốc. Đo bằng Recall@10 theo sản phẩm trên bộ hãng và nhóm hàng; Precision không được giảm.
2. **Hiểu "còn … gì / nào" như "khác"**, để không hiện lại sản phẩm gốc.
3. **Câu có chữ "thuốc" kèm đối tượng thì chuyển sang luồng thuốc**, hoặc dùng chung bước xử lý đối tượng và cảnh báo.
4. **Đưa nhãn loại hàng vào văn bản được tìm.** Phải đo bằng bộ chấm tay.
5. **Thu câu hỏi thật** (log ẩn danh) và chấm tay khoảng 100 câu. Các bộ hiện tại đều do người biết hệ thống soạn.

---

## 2. Bộ showcase-v1

100 câu, gồm 62 câu luồng thường và 38 câu thuốc. Chi tiết và giới hạn ở [README](../eval/showcase-v1/README.md). Đáp án sinh từ dữ liệu danh mục **trước khi chạy search**. Đơn vị là **sản phẩm**, để so được 2 luồng: luồng thường hiện ảnh, luồng thuốc hiện thẻ.

Chỉ số tính trên 10 sản phẩm đầu được hiện:
- **P:** tỉ lệ sản phẩm hiện ra là đúng.
- **R@10:** số sản phẩm đúng tìm được / min(10, số sản phẩm đúng).
- **nDCG@10** và **Hit@1**.
- Thêm: Recall@10 theo ảnh (chỉ luồng thường), rò rỉ, từ chối, và tỉ lệ thuốc thật trong kết quả.

---

## 3. Kết quả luồng thường (62 câu)

| Nhóm | Số câu | P | R@10 (sản phẩm) | R@10 (ảnh) | Hit@1 | Khác | P50 / P95 ms |
|---|---|---|---|---|---|---|---|
| A tên sản phẩm | 10 | 0,95 | **1,00** | 1,00 | **1,00** | – | 38 / 55 |
| B hãng | 7 | **1,00** | 0,80 | 1,00 | 1,00 | trung bình 5,3 sản phẩm hiện ra | 56 / 78 |
| C "A và B" | 7 | 0,86 | **1,00** | 0,97 | 1,00 | đủ cả 2 vế: **7/7** | 81 / 100 |
| D cùng hãng | 7 | 0,92 | 0,94 | 0,93 | 0,71 | rò rỉ sản phẩm gốc **2/7** | 60 / 65 |
| E "hãng trừ X" | 5 | **1,00** | 0,90 | 1,00 | 1,00 | rò rỉ **0/5** | 51 / 58 |
| F nhóm hàng | 8 | 0,78 | 0,35 | 0,74 | 0,88 | 2–6 sản phẩm hiện ra | 47 / 51 |
| G đặc sản tỉnh | 5 | **1,00** | **1,00** | 0,96 | 1,00 | – | 57 / 69 |
| H mô tả (chấm tay) | 6 | – | – | – | – | nDCG@10 **0,763** | 35 / 44 |
| I ngoài phạm vi | 7 | – | – | – | – | từ chối **7/7** | 19 / 25 |
| **Tổng 49 câu có đáp án theo sản phẩm** (không gồm H, I) | | **0,92** | **0,85** | **0,94** | **0,94** | từ chối nhầm 0/55 câu có đáp án (gồm H) | 49 / 84 |

Vì sao số này thấp hơn hops dev và holdout: xem mục 4.4 của [báo cáo kết quả cuối](bao-cao-ket-qua-cuoi-2026-11-30.md).

Câu sai đáng chú ý:
- **D02, D05:** "hãng sản xuất X còn bán gì" hiện X ở hạng 1 (điểm yếu 2).
- **F06 "dụng cụ điện và dụng cụ cầm tay":** ra máy đo điện tim cầm tay, đồ tập tay, đồ chơi mạch điện.
- **F02 "phụ kiện và đồ chơi ô tô":** ra xe ô tô điều khiển. Đọc theo nghĩa "đồ chơi ô tô" thì hợp lý, nên lỗi nằm ở tên nhóm hàng.
- **H02 "viên thuốc màu vàng":** nDCG 0,49.

---

## 4. Luồng thuốc và luồng thường trên 38 câu thuốc

| Chỉ số | Luồng thường | Luồng thuốc | Chênh (CI 95%) | Thắng / thua |
|---|---|---|---|---|
| R@10 (sản phẩm) | 0,721 | **0,962** | **+0,241** (+0,148 đến +0,344) | 17 / 0 |
| nDCG@10 | 0,761 | **0,955** | **+0,194** (+0,108 đến +0,294) | 17 / 0 |
| Hit@1 | 0,895 | **1,000** | +0,105 (+0,026 đến +0,211) | 4 / 0 |
| Tỉ lệ thuốc thật trong kết quả | 0,902 | **1,000** | +0,098 (+0,021 đến +0,197) | 5 / 0 |
| Từ chối nhầm | 3/38 | **0/38** | | |
| Rò rỉ "không chứa" | 0/4 | 0/4 | | |
| P | 0,761 | 0,736 | −0,025 (−0,166 đến +0,119), chưa có ý nghĩa | 8 / 12 |
| Số sản phẩm hiện ra | 3,4 | 6,7 | | |
| P50 / P95 ms | 46 / 72 | 41 / 88 | | |

Theo nhóm (R@10, luồng thường → luồng thuốc):

| Nhóm | R@10 | Ghi chú |
|---|---|---|
| J tên thuốc | 1,00 → 1,00 | Hòa. P của luồng thuốc 0,12 vì sau thẻ đúng nó hiện thêm khoảng 8 thẻ "Gần giống", trên web nằm ở nhóm riêng |
| K hoạt chất | 0,92 → 0,96 | Ví dụ "Azithromycin": luồng thường dành cả 10 ảnh cho 1 thuốc |
| L theo bệnh | 0,85 → **1,00** | Nhiều thuốc bị tính sai thật ra đúng, chỉ thiếu cạnh (Tamoxifen, Osimertinib, Diclofenac) |
| M không chứa | 0,65 → 0,90 | Cả 2 luồng không hiện thuốc chứa chất bị loại |
| N đối tượng | 0,08 → **1,00** | Luồng thường từ chối 3/4. Luồng thuốc trả đúng cả 4 và gắn cảnh báo (trung bình 0,5 thẻ/câu) |
| O không có chữ "thuốc" | 0,38 → **0,88** | Luồng thường lẫn ống nghiệm cho "ống tiêm kháng sinh" và thực phẩm chức năng cho "siro an thần". Luồng thuốc: 100% là thuốc |

**Kết luận:** với câu về thuốc, luồng thuốc tốt hơn rõ ở độ phủ, thứ hạng, độ sạch và câu có đối tượng, và không thua câu nào. Kết luận này khớp với drug-v2 (29/11: Recall@10 từ 0,715 lên 0,942). Chỉ số P không chênh có ý nghĩa, vì luồng thuốc cố tình hiện thêm thẻ "Gần giống".

---

## 5. Cách đọc cho đúng

- Bộ này **chọn theo điểm mạnh**: điểm cao ở đây không có nghĩa là chất lượng chung cao. Chất lượng chung xem ở held-out: câu chung chung Recall@10 0,64, mô tả chấm tay nDCG 0,78, silver 0,98.
- Đáp án theo đồ thị (G, L, N) là **tự kiểm**: hệ thống được chấm bằng chính đồ thị nó dùng. Đáp án theo nhãn (F, K, M, O) có lợi cho kênh chữ. Đáp án độc lập nhất là A, C, J (theo tên) và H (chấm tay).
- Mỗi nhóm chỉ 4–10 câu. So sánh 2 luồng có khoảng tin cậy; số theo từng nhóm chỉ để minh hoạ.
- Ở luồng thường, R@10 theo ảnh (0,94) cao hơn theo sản phẩm (0,85) vì một sản phẩm chiếm nhiều ảnh. Hai chỉ số này trả lời 2 câu hỏi khác nhau.

## 6. Tái lập

Tắt API trước. Lệnh chỉ đọc dữ liệu.

```powershell
.venv\product-ingest\Scripts\python.exe scripts/bench_showcase.py run --out data/processed/products-v1/eval/runs/showcase-v1-2026-11-30/run.json
```

Không chạy lại `build`: nó sẽ ghi đè bộ đã chốt, và sẽ cho bộ câu khác nếu danh mục đã đổi.
