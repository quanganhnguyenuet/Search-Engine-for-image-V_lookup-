# Báo cáo kết quả cuối, 30/11/2026: V-Lookup, tìm kiếm ảnh sản phẩm tiếng Việt

**Mã:** nhánh `chore/products-v1-cleanup`, HEAD `fbff399` cộng các thay đổi **chưa commit** (luồng chữ + ảnh, 2 sửa đổi định tuyến, công cụ đo).
**Máy đo:** Windows, RTX 3050 Laptop 4 GB, Qdrant cục bộ, 30.331 ảnh.
**Test:** 534/534 pass.

---

> **Cập nhật 1/12:** số "chữ" ở phép so 3 chế độ không đo luồng chữ trên domain đồ thị (xuất xứ, hãng, quan hệ). Phần đó xem [bao-cao-bench-do-thi-2026-12-01.md](bao-cao-bench-do-thi-2026-12-01.md).

## 1. Tóm tắt

| Hạng mục | Kết quả |
|---|---|
| 3 chế độ tìm kiếm (ảnh giả lập chụp điện thoại, chữ là loại hàng + hãng), Recall@10 tìm đúng một sản phẩm | chữ **0,623** · ảnh **0,733** · chữ + ảnh **0,841** |
| Cùng điều kiện, đáp án "đúng loại" | chữ 0,759 · ảnh 0,735 · chữ + ảnh **0,919** |
| Độ trễ P50 / P95 khi gửi liên tục (ms) | chữ 38 / 87 · ảnh 23 / 31 · chữ + ảnh 52 / 74 |
| Sửa 2 lỗi luồng chữ, held-out câu chung chung, Recall@10 | 0,573 → **0,642** (+0,069, CI 95% +0,039 đến +0,099), các bộ khác không giảm |
| Bộ trình diễn 100 câu, luồng thường (49 câu có đáp án theo sản phẩm) | P 0,92 · Recall@10 theo sản phẩm 0,85 · theo ảnh 0,94 |
| Bộ trình diễn, 38 câu thuốc, luồng thuốc so với luồng thường | Recall@10 **0,962** so với 0,721 (+0,241, CI +0,148 đến +0,344) |
| Câu ngoài phạm vi bị từ chối | 7/7 (showcase), silver test 0,966 |

---

## 2. Luồng tìm kiếm

| Đầu vào hoặc loại câu | Cách xếp hạng |
|---|---|
| Chỉ ảnh | SigLIP2 ảnh ↔ ảnh, so trong RAM, gom theo sản phẩm |
| Ảnh + chữ | ảnh chọn đối tượng, chữ lái thứ tự (bge-m3 75%, SigLIP2 25%), cộng điểm sản phẩm được nhắc tên |
| Chữ nêu tên, hãng, quan hệ, "thuốc <bệnh>", "(không) chứa X", địa danh, "lắp cho xe" | đồ thị + chữ (bge-m3 + từ khoá), không trộn ảnh |
| Chữ nhiều vế "A và B", lọc hạng thời trang, mục thuốc | chữ, không trộn ảnh |
| Chữ có màu, chất liệu, hình dạng | trộn 10% chữ, 90% vector ảnh |
| Chữ còn lại (loại hàng, mô tả chung) | chỉ trộn khi ≥ 90% trong 10 ảnh SigLIP2 chọn thuộc nhóm hàng mà 10 ảnh đầu của kênh chữ cũng có |
| Chữ không nói về hàng | từ chối |

Hai sửa đổi tối 30/11:
1. **Ngưỡng từ chối:** câu là một loại hàng hoặc một phần tên có trong kho thì không bị từ chối. Trước đó "Vali", "Son lì", "Ví da" bị từ chối.
2. **Điều kiện đồng ý trước khi trộn ảnh:** trước đó "Máy trạm" ra xe khoan giếng, "Vắc xin" ra thuốc tiêm.

---

## 3. Chất lượng đo trên dữ liệu chưa dùng để chỉnh

### 3.1 Held-out của 2 sửa đổi (chạy một lần)

| Bộ | Trước → sau |
|---|---|
| descriptive-v1 test, chấm tay, nDCG@10 | 0,781 → 0,784 |
| Câu chung chung mới (300), Recall@10 | 0,573 → 0,642 |
| silver-v1.1 test (298 câu có đáp án), Recall@10 | 0,983 → 0,983 |
| silver test, từ chối ngoài phạm vi | 0,966 → 0,966 |
| Câu loại hàng bị từ chối nhầm | 1,7% → 0% |

### 3.2 hops-v2-holdout (chấm tay, câu quan hệ và nhiều ý)

Số gần nhất đo ngày 29/11 trên commit `4e8e0c3`, tức **trước** 2 sửa đổi tối 30/11:

| Loại câu | P@10 | Recall@10 |
|---|---|---|
| multi-hop | 0,875 | 0,937 |
| multi-intent | 0,930 | 0,957 |

Mã hiện tại chưa chạy trên holdout, vì quy tắc của bộ này chỉ cho chạy sau khi commit. Trên hops-v1 (dev), 2 sửa đổi không làm đổi số.

---

## 4. Kết quả theo bộ

### 4.1 So sánh 3 chế độ (500 sản phẩm test)

Bài toán: cho ảnh và/hoặc cụm "loại hàng (+ hãng)", tìm ảnh của sản phẩm. Mỗi ô ghi Recall@10 / nDCG@10. Đáp án **đúng sản phẩm** là ảnh khác của chính sản phẩm đó. Đáp án **đúng loại** là mọi sản phẩm có loại hàng hoặc tên chứa cụm loại hàng (đúng hãng nếu chữ có hãng).

| Đầu vào | Chế độ | Đúng sản phẩm | Đúng loại |
|---|---|---|---|
| ảnh sạch + loại hàng | chữ | 0,444 / 0,438 | 0,642 / 0,647 |
| | ảnh | 0,802 / 0,805 | 0,813 / 0,824 |
| | chữ + ảnh | **0,822 / 0,817** | **0,901 / 0,903** |
| ảnh sạch + loại + hãng | chữ | 0,623 / 0,610 | 0,759 / 0,762 |
| | ảnh | 0,802 / 0,805 | 0,802 / 0,810 |
| | chữ + ảnh | **0,879 / 0,874** | **0,935 / 0,938** |
| ảnh điện thoại + loại hàng | chữ | 0,444 / 0,438 | 0,642 / 0,647 |
| | ảnh | 0,733 / 0,737 | 0,757 / 0,767 |
| | chữ + ảnh | **0,778 / 0,776** | **0,889 / 0,892** |
| ảnh điện thoại + loại + hãng | chữ | 0,623 / 0,610 | 0,759 / 0,762 |
| | ảnh | 0,733 / 0,737 | 0,735 / 0,744 |
| | chữ + ảnh | **0,841 / 0,838** | **0,919 / 0,921** |

Chữ + ảnh so với ảnh, đáp án đúng sản phẩm: có ý nghĩa thống kê khi có hãng (+0,08 đến +0,11) và khi ảnh chụp điện thoại chỉ kèm loại hàng (+0,045). Với ảnh sạch chỉ kèm loại hàng thì chưa có ý nghĩa (+0,019).

500 câu này đã được xem khi tìm lỗi, nên bằng chứng sạch cho 2 sửa đổi là mục 3.1.

### 4.2 Bộ trình diễn showcase-v1: luồng thường

| Nhóm | Số câu | P | R@10 sản phẩm | R@10 ảnh | Hit@1 |
|---|---|---|---|---|---|
| Tên sản phẩm | 10 | 0,95 | 1,00 | 1,00 | 1,00 |
| Hãng | 7 | 1,00 | 0,80 | 1,00 | 1,00 |
| "A và B" | 7 | 0,86 | 1,00 | 0,97 | 1,00 |
| Sản phẩm khác cùng hãng | 7 | 0,92 | 0,94 | 0,93 | 0,71 |
| "Hãng trừ X" | 5 | 1,00 | 0,90 | 1,00 | 1,00 |
| Tên nhóm hàng | 8 | 0,78 | **0,35** | 0,74 | 0,88 |
| Đặc sản tỉnh | 5 | 1,00 | 1,00 | 0,96 | 1,00 |
| **Tổng** | **49** | **0,92** | **0,85** | **0,94** | **0,94** |

Thêm: câu mô tả chấm tay (6) nDCG@10 0,76; câu ngoài phạm vi từ chối 7/7; "trừ X" không rò rỉ; "cùng hãng" còn hiện sản phẩm gốc ở 2/7 câu.

### 4.3 Bộ trình diễn: luồng thuốc so với luồng thường (38 câu thuốc)

| Chỉ số | Luồng thường | Luồng thuốc | Chênh (CI 95%) |
|---|---|---|---|
| Recall@10 sản phẩm | 0,721 | **0,962** | +0,241 (+0,148 đến +0,344), thắng 17, thua 0 |
| nDCG@10 | 0,761 | **0,955** | +0,194 (+0,108 đến +0,294) |
| Hit@1 | 0,895 | **1,000** | +0,105 (+0,026 đến +0,211) |
| Tỉ lệ thuốc thật | 0,902 | **1,000** | +0,098 (+0,021 đến +0,197) |
| Precision | 0,761 | 0,736 | −0,025 (−0,166 đến +0,119), chưa có ý nghĩa |
| Từ chối nhầm | 3/38 | **0/38** | |
| P50 / P95 ms | 46 / 72 | 41 / 88 | |

Theo nhóm (Recall@10, thường → thuốc): tên thuốc 1,00 → 1,00; hoạt chất 0,92 → 0,96; theo bệnh 0,85 → 1,00; không chứa 0,65 → 0,90; đối tượng (trẻ em, bà bầu…) 0,08 → 1,00; không có chữ "thuốc" 0,38 → 0,88.

Tham chiếu drug-v2 (29/11, bộ dev, mã cũ hơn): Recall@10 luồng thường 0,715, luồng thuốc 0,942.

### 4.4 Vì sao luồng thường ở showcase thấp hơn hops dev và holdout

Tổng 0,85 (showcase, theo sản phẩm) so với khoảng 0,94–0,96 (hops) **không phải hệ thống kém đi**. Hai số đo hai thứ khác nhau.

**a. Khác đơn vị tính.** hops tính Recall@10 theo **ảnh**: 10 ảnh trả về so với tối đa 10 ảnh đúng. showcase tính theo **sản phẩm**, để so được với luồng thuốc. Tính theo ảnh thì showcase đạt 0,939, sát hops.

**b. Luồng thường dành nhiều ảnh cho mỗi sản phẩm.** 10 ảnh thường chỉ chứa 3–5 sản phẩm. Vì vậy mỗi câu có một **trần Recall theo sản phẩm** = số sản phẩm được hiện / min(10, số sản phẩm đúng):

| Nhóm | Sản phẩm đúng (TB) | Được hiện (TB) | Trần | Đạt được |
|---|---|---|---|---|
| Hãng | 6,9 | 5,3 | 0,80 | 0,80 |
| "Hãng trừ X" | 5,0 | 4,0 | 0,90 | 0,90 |
| Cùng hãng | 3,7 | 3,7 | 0,98 | 0,94 |
| Tên nhóm hàng | 21,0 | 5,0 | **0,50** | 0,35 |

Ở 2 nhóm hãng, điểm đạt đúng bằng trần: mất điểm hoàn toàn do hiện ít sản phẩm, không do hiện sai. Precision của cả 2 nhóm là 1,00.

**c. Khác thành phần câu.** showcase có 8 câu "tên nhóm hàng" (ví dụ "phụ kiện xe đạp"), kiểu câu hops không đo theo cách này. Chỉ riêng nhóm này kéo tổng xuống:

| Luồng thường | Số câu | R@10 sản phẩm | R@10 ảnh | P |
|---|---|---|---|---|
| Có cả nhóm hàng | 49 | 0,846 | 0,939 | 0,921 |
| Không tính nhóm hàng | 41 | **0,943** | **0,978** | 0,949 |

Với loại câu tương đương: cùng hãng 0,94 (hops multi-hop 0,937), "A và B" 1,00 (hops multi-intent 0,957; câu showcase dễ hơn vì nêu 2 tên cụ thể).

Bảng "không tính nhóm hàng" chỉ để giải thích. **Số chính thức vẫn là 0,85.** Không nên bỏ nhóm khó ra khỏi tổng.

**d. Khác cách làm đáp án.** hops chấm tay trên **pool** (chỉ những ảnh mà các cấu hình đã trả về mới được chấm), nên Recall của hops là **cận trên**. showcase lấy đáp án từ **toàn bộ** danh mục, nên khắt khe hơn.

**e. Không phải do overfit trên dev.** hops-v1 từng được dùng để sửa từng câu nên có thể lạc quan. Nhưng holdout (không được dùng để chỉnh) vẫn cho số ngang dev (0,947 chung).

**Phần câu thuốc chạy qua luồng thường (0,72)** cũng cùng kiểu. Bỏ 2 nhóm "đối tượng" và "không có chữ thuốc" thì còn 28 câu, R@10 0,885 (trần 0,914). Hai nhóm đó thấp vì luồng thường từ chối câu có đối tượng (3/4) và chỉ hiện vài sản phẩm cho câu rộng.

**Kết luận:** điểm yếu thật mà bộ này lộ ra là **luồng thường hiện quá ít sản phẩm khác nhau cho câu rộng**, cộng với một số câu rộng trả sai loại (ví dụ "dụng cụ cầm tay" ra máy đo điện tim cầm tay).

---

## 5. Độ trễ

| Chế độ | Liên tục, P50 / P95 (ms) | Cách nhau 5 giây (30 request) |
|---|---|---|
| chữ | 38 / 87 | 134 / 247 |
| ảnh | 23 / 31 | 82 / 134 |
| chữ + ảnh | 52 / 74 | 207 / 339 |

Đo trong tiến trình, một người dùng, không tính mạng. Số "liên tục" lấy từ 300 câu đầu; đoạn câu 350–450 bị nhiễu ngoài nên cả 3 chế độ cùng chậm. Khi nói về trải nghiệm một người dùng, nên dùng cột cách 5 giây.

---

## 6. Nhận xét

**Mạnh:** hiểu tên (kể cả không dấu), hãng và quan hệ qua đồ thị; "A và B"; đặc sản theo tỉnh; không gọi LLM lúc tìm, có trace giải thích; "không chứa X" không rò rỉ; từ chối câu ngoài phạm vi; luồng thuốc có thẻ sản phẩm, cảnh báo đối tượng, tách thực phẩm chức năng.

**Yếu:**
1. Luồng thường chỉ hiện 3–5 sản phẩm trong 10 ảnh (mục 4.4).
2. Hiểu tiếng Việt bằng luật: "hãng sản xuất X còn bán gì" vẫn hiện X.
3. Phụ thuộc nhãn LLM, còn thiếu và chưa được dược sĩ duyệt. Nhãn loại hàng không có trong văn bản được tìm.
4. Luồng thường từ chối nhiều câu thuốc có đối tượng và không cảnh báo.
5. Một số câu còn sai: "Máy phân tích khí máu" ra máy huyết học, "Siro ho" lẫn ảnh ghế Sihoo, "Dù lượn".

**Việc nên làm, theo thứ tự:**
1. Đa dạng sản phẩm cho câu rộng ở luồng thường (giới hạn ảnh mỗi sản phẩm, hoặc thẻ sản phẩm). Đo bằng Recall@10 theo sản phẩm, Precision không được giảm. Không chỉnh tham số theo showcase-v1.
2. Hiểu "còn … gì / nào" như "khác".
3. Chuyển câu "thuốc + đối tượng" sang luồng thuốc.
4. Đưa nhãn loại hàng vào văn bản được tìm (cần embed lại). Đo bằng bộ chấm tay.
5. Commit rồi chạy lại hops-v2-holdout.
6. Thu câu hỏi thật của người dùng và chấm tay.

---

## 7. Giới hạn khi trình bày

- showcase-v1 **chọn theo điểm mạnh**, không phải ước lượng chất lượng chung. Mỗi nhóm chỉ 4–10 câu. Đáp án theo đồ thị là tự kiểm, và còn thiếu cạnh (ví dụ Tamoxifen thiếu công dụng trị ung thư nên bị tính sai).
- So sánh 3 chế độ: chữ sinh từ nhãn của hệ thống, đáp án theo nhãn, ảnh "chụp điện thoại" là giả lập.
- drug-v2 và hops-v1 là bộ dev. hops-v2-holdout đo trên mã cũ hơn.
- Không số nào trong báo cáo này đo trên câu hỏi thật của người dùng.

---

## 8. File chi tiết và cách đo lại

| File | Nội dung |
|---|---|
| [bao-cao-3-che-do-search-2026-11-30.md](bao-cao-3-che-do-search-2026-11-30.md) | thiết kế luồng chữ + ảnh, cách đo, chọn trọng số (số chữ là trước khi sửa) |
| [bao-cao-dinh-tuyen-va-tuning-2026-11-30.md](bao-cao-dinh-tuyen-va-tuning-2026-11-30.md) | định tuyến, tuning 30 cấu hình, ví dụ trước/sau |
| [bao-cao-showcase-v1-2026-11-30.md](bao-cao-showcase-v1-2026-11-30.md) | nhận xét luồng search, bộ 100 câu, câu sai |
| [../eval/showcase-v1/README.md](../eval/showcase-v1/README.md) | mô tả bộ 100 câu |

Tắt API trước khi đo. Các lệnh chỉ đọc dữ liệu.

```powershell
$py = ".venv\product-ingest\Scripts\python.exe"
& $py scripts/benchmark_modes.py run --split test --n 500 --out data/processed/products-v1/eval/runs/modes-2026-11-30-routing/run-test.json
& $py scripts/tune_text_search.py collect --split test --out data/processed/products-v1/eval/runs/text-tuning-2026-11-30/test.json
& $py scripts/bench_showcase.py run --out data/processed/products-v1/eval/runs/showcase-v1-2026-11-30/run.json
```

Không chạy lại `bench_showcase.py build`: bộ câu đã chốt.
