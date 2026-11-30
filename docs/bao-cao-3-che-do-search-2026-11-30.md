# Báo cáo 30/11/2026: so sánh 3 chế độ tìm kiếm (chữ, ảnh, chữ + ảnh)

> **Cập nhật tối 30/11:** 2 lỗi ở mục 4.5 đã được sửa và bộ đo đã có thêm đáp án "đúng loại". Số của chữ → ảnh và độ trễ trong bản này là **trước khi sửa**. Số mới và luồng định tuyến nằm ở [bao-cao-dinh-tuyen-va-tuning-2026-11-30.md](bao-cao-dinh-tuyen-va-tuning-2026-11-30.md).

**Mã khi đo:** nhánh `chore/products-v1-cleanup`, HEAD `fbff399` cộng các thay đổi chưa commit.
**Máy:** Windows, RTX 3050 Laptop 4 GB (CUDA), Qdrant cục bộ (gRPC), 30.331 ảnh.
**Công cụ:** `scripts/benchmark_modes.py`. Kết quả gốc: `data/processed/products-v1/eval/runs/modes-2026-11-30/` (không nằm trong git).

---

## 1. Tóm tắt

Bài toán chung: **tìm các ảnh khác của đúng một sản phẩm**. Đo trên 500 sản phẩm tập test, mỗi sản phẩm một câu. Dòng chất lượng dưới đây dùng điều kiện gần người dùng thật nhất: **ảnh giả lập chụp điện thoại + chữ "loại hàng + hãng"**.

| Chế độ | Recall@10 | nDCG@10 | P50 (liên tục) | P95 (liên tục) | P50 (cách 5 giây) | P95 (cách 5 giây) |
|---|---|---|---|---|---|---|
| Chữ → ảnh | 0,613 | 0,599 | 42 ms | 99 ms | 159 ms | 244 ms |
| Ảnh → ảnh | 0,733 | 0,737 | **25 ms** | **33 ms** | **91 ms** | **108 ms** |
| **Chữ + ảnh → ảnh** | **0,841** | **0,838** | 58 ms | 84 ms | 222 ms | 268 ms |

- **Chữ + ảnh có điểm cao nhất trong cả 4 điều kiện đo.** So với ảnh → ảnh, mức hơn dao động từ +0,019 đến +0,108 Recall@10.
- **Mức hơn phụ thuộc vào chữ.** Chỉ ghi loại hàng thì thêm rất ít, và với ảnh sạch thì chưa có ý nghĩa thống kê. Thêm hãng thì tăng rõ.
- **Khi chữ có cả hãng lẫn loại hàng, chữ → ảnh đã rất mạnh** (Recall@10 0,94, ngang chữ + ảnh). Con số này được lợi từ cách sinh câu hỏi, xem mục 5.
- **Độ trễ:** chữ + ảnh chậm hơn ảnh → ảnh khoảng 33 ms khi chạy liên tục. Khi các request cách nhau 5 giây, cả 3 chế độ chậm hơn khoảng 4 lần.

---

## 2. Ba chế độ làm gì

| Chế độ | Endpoint | Cách xếp hạng |
|---|---|---|
| Chữ → ảnh | `POST /api/v1/search/text` | S1 nhận diện, S2 mở rộng graph, S3 hybrid trên Qdrant, S4 trộn vector ảnh cho câu mô tả |
| Ảnh → ảnh | `POST /api/v1/search/image` | cosine SigLIP2 giữa ảnh truy vấn và mọi ảnh trong RAM, gom theo sản phẩm |
| **Chữ + ảnh → ảnh** (mới) | `POST /api/v1/search/composed` | ảnh chọn đối tượng, chữ lái thứ tự (công thức dưới), gom theo sản phẩm như luồng ảnh |

```
điểm = cos_ảnh + std(cos_ảnh) × (1,0 × chữ + 1,0 × được_nhắc_tên)
chữ  = 0,25 × z(SigLIP2 chữ ↔ ảnh) + 0,75 × z(bge-m3 chữ ↔ mô tả)
```

- Cả 3 ma trận đã nằm sẵn trong RAM nên luồng mới **không gọi Qdrant**.
- `được_nhắc_tên`: ảnh thuộc sản phẩm hoặc hãng mà S1/S2 của luồng chữ đọc ra từ câu.
- "trừ X" thì không bao giờ hiện X. "Thuốc không chứa X" giữ nguyên quy tắc an toàn: chỉ hiện thuốc đã kiểm tra được, không kiểm tra được thì không trả kết quả.
- Đặt trọng số chữ và điểm cộng bằng 0 thì kết quả đúng bằng ảnh → ảnh (có unit test).

Trên web: đính ảnh thì tìm bằng ảnh ngay và ảnh được giữ ở ô tìm. Gõ thêm chữ rồi Enter để tìm bằng cả hai. "Bỏ ảnh" để quay về tìm bằng chữ.

---

## 3. Cách đo

| Mục | Chi tiết |
|---|---|
| Truy vấn | 500 sản phẩm tập test (chia nửa theo hash id), mỗi sản phẩm 1 ảnh. 176 sản phẩm có hãng. |
| Đáp án đúng | Ảnh khác của cùng sản phẩm (trung vị 12 ảnh). |
| Chống "chép đáp án" | Ảnh truy vấn và các ảnh gần trùng (cosine ≥ 0,95) bị chặn cho cả 3 chế độ. |
| Chữ | `loại hàng` hoặc `loại hàng + hãng` lấy từ nhãn, **không dùng tên sản phẩm** (11/500 nhãn loại hàng vẫn chứa trọn tên). |
| Ảnh | `sạch`: ảnh trong kho thu về 512 px như web gửi. `chụp điện thoại`: thêm cắt, nghiêng, đổi sáng, mờ, nén JPEG, nền (giả lập). |
| Recall@10 | số ảnh đúng trong top 10 chia cho min(10, số ảnh đúng) |
| nDCG@10 | độ lợi nhị phân (đúng sản phẩm = 1) |
| Độ trễ | thời gian phía client qua đúng route của API, chạy trong tiến trình (không có mạng, không tính bước thu ảnh ở trình duyệt), một người dùng, 5 câu warmup, thứ tự 3 chế độ xáo ngẫu nhiên |

---

## 4. Chất lượng

### 4.1 Cả 4 điều kiện

| Ảnh + chữ | Chế độ | Recall@10 | nDCG@10 | Hit@1 | Có ≥ 1 ảnh đúng trong top 10 |
|---|---|---|---|---|---|
| sạch + loại hàng | chữ | 0,417 | 0,409 | 0,424 | 0,700 |
| | ảnh | 0,802 | 0,805 | 0,814 | 0,866 |
| | chữ + ảnh | **0,822** | **0,817** | 0,814 | 0,862 |
| sạch + loại hàng + hãng | chữ | 0,613 | 0,599 | 0,596 | 0,808 |
| | ảnh | 0,802 | 0,805 | 0,814 | 0,866 |
| | chữ + ảnh | **0,879** | **0,874** | **0,872** | **0,914** |
| điện thoại + loại hàng | chữ | 0,417 | 0,409 | 0,424 | 0,700 |
| | ảnh | 0,733 | 0,737 | 0,748 | 0,814 |
| | chữ + ảnh | **0,778** | **0,776** | **0,776** | 0,816 |
| điện thoại + loại hàng + hãng | chữ | 0,613 | 0,599 | 0,596 | 0,808 |
| | ảnh | 0,733 | 0,737 | 0,748 | 0,814 |
| | chữ + ảnh | **0,841** | **0,838** | **0,840** | **0,874** |

### 4.2 Chênh lệch của chữ + ảnh (bootstrap ghép cặp, CI 95%)

| Điều kiện | So với ảnh: Recall@10 | So với ảnh: nDCG@10 | Thắng / thua (Recall) | So với chữ: Recall@10 |
|---|---|---|---|---|
| sạch + loại hàng | +0,019 (−0,014 đến +0,052), **không ý nghĩa** | +0,012 (−0,020 đến +0,044) | 86 / 61 | +0,404 |
| sạch + loại hàng + hãng | **+0,077** (+0,044 đến +0,111) | +0,070 (+0,037 đến +0,102) | 105 / 43 | +0,267 |
| điện thoại + loại hàng | +0,045 (+0,007 đến +0,082) | +0,039 (+0,001 đến +0,076), sát 0 | 116 / 57 | +0,361 |
| điện thoại + loại hàng + hãng | **+0,108** (+0,070 đến +0,146) | +0,101 (+0,063 đến +0,140) | 137 / 41 | +0,228 |

Mọi chênh lệch so với chữ → ảnh đều có CI nằm hẳn trên 0.

### 4.3 Tách theo sản phẩm có hãng và không có hãng (chữ = loại hàng + hãng nếu có)

Ô ghi theo dạng Recall@10 / nDCG@10.

| Nhóm | Ảnh | Chữ | Ảnh → ảnh | Chữ + ảnh |
|---|---|---|---|---|
| Có hãng (176) | sạch | 0,940 / 0,923 | 0,784 / 0,784 | **0,943 / 0,937** |
| Có hãng (176) | điện thoại | **0,940** / 0,923 | 0,720 / 0,721 | 0,926 / 0,923 |
| Không hãng (324) | sạch | 0,435 / 0,423 | 0,812 / 0,816 | **0,845 / 0,840** |
| Không hãng (324) | điện thoại | 0,435 / 0,423 | 0,741 / 0,746 | **0,796 / 0,792** |

Gợi ý khi dùng:
- **Có ảnh:** dùng chữ + ảnh nếu gõ được hãng hoặc loại hàng.
- **Không có ảnh nhưng biết hãng và loại:** tìm bằng chữ đã đủ tốt.
- **Chỉ có ảnh:** ảnh → ảnh, và đây là luồng nhanh nhất.

### 4.4 Vì sao Recall của chữ → ảnh thấp hơn các báo cáo trước

**Không phải luồng chữ bị tụt so với trước** (nhưng nó có lỗi thật, xem mục 4.5). Chạy lại silver-v1.1 dev trên code hiện tại cho đúng số của ngày 29/11: Recall@10 theo tên 0,985, theo hãng 0,958, nhiều ý 1,000, quan hệ 0,937, từ chối đúng 0,952. Hai bộ đo hai bài toán khác nhau. Câu theo tên của silver nêu tên sản phẩm. Bộ này chỉ nêu loại hàng, thêm hãng nếu có, nhưng đáp án vẫn là **đúng một sản phẩm**.

| Bằng chứng (chữ → ảnh) | Recall@10 |
|---|---|
| Cùng 176 sản phẩm có hãng: chỉ loại hàng, rồi thêm hãng | 0,384 → **0,940** |
| Chỉ loại hàng, cụm từ nằm trong nhãn loại hàng của 1 sản phẩm (271 câu) | 0,559 |
| Chỉ loại hàng, nằm trong nhãn của 2 đến 5 sản phẩm (177 câu) | 0,287 |
| Chỉ loại hàng, nằm trong nhãn của từ 6 sản phẩm (52 câu) | 0,122 |

Nhãn loại hàng là chữ tự do (1.657 nhãn khác nhau cho 2.290 sản phẩm). Vì vậy "1 sản phẩm" không có nghĩa là trong kho chỉ có một món thuộc loại đó.

- **Nhiều câu trả đúng loại nhưng khác sản phẩm.** "Mì gói ăn liền" cần mì Samyang nhưng trả về Kokomi và Modern. "Thuốc kháng sinh" trả về 5 thuốc kháng sinh, trong khi có 41 sản phẩm mang nhãn chứa "kháng sinh". 75% ảnh bị tính sai vẫn cùng **nhóm hàng** với sản phẩm cần tìm. Cùng nhóm hàng chưa chắc cùng loại.
- **Top 10 được chia cho nhiều sản phẩm** (trung vị 4). Có 70% câu chỉ ghi loại hàng có ít nhất một ảnh đúng, nhưng chỉ 16% đạt Recall@10 trọn vẹn.
- **Điểm yếu thật, cải thiện được:** nhãn loại hàng không được đưa riêng vào văn bản dùng để tìm. Ở 247/500 câu, cụm loại hàng không có trong mô tả ảnh nào của sản phẩm cần tìm (Recall@10 0,320). Khi cụm này có trong ít nhất nửa số mô tả thì Recall@10 là 0,600 (142 câu). Đây là tương quan, chưa phải thử nghiệm nhân quả. Nếu thêm nhãn vào văn bản tìm thì **không được** chấm bằng bộ này, vì câu hỏi được sinh từ chính nhãn đó.

### 4.5 Những câu luồng chữ sai thật

Phân loại tự động 500 câu chỉ ghi loại hàng:

| Kết quả | Số câu |
|---|---|
| Đạt Recall@10 trọn vẹn | 82 |
| Có đúng sản phẩm nhưng chia chỗ với sản phẩm khác | 268 |
| Không ảnh nào đúng, kết quả chủ yếu cùng nhóm hàng (lẫn cả câu mơ hồ và câu sai loại) | 107 |
| Không ảnh nào đúng, kết quả chủ yếu hoặc toàn bộ khác nhóm hàng | 27 |
| Không trả kết quả (14 câu bị từ chối "ngoài phạm vi", 2 câu lý do khác) | 16 |

Bảng này không cho biết chính xác có bao nhiêu câu sai thật, muốn biết phải chấm tay. Hai nguyên nhân dưới đây đã được kiểm chứng bằng cách tắt từng thành phần, không chặn ảnh nào, tức đúng những gì người dùng gõ sẽ nhận được.

**A. Từ chối nhầm.** Ngưỡng "ngoài phạm vi" so câu với **tên sản phẩm** gần nhất và từ chối nếu dưới 0,48. Ghi chú trong mã cho biết ngưỡng được hiệu chỉnh trên 21 câu ngoài phạm vi và 20 câu mô tả. Từ chỉ loại hàng ngắn thường có điểm thấp.

| Câu | Điểm | Khi tắt ngưỡng |
|---|---|---|
| Vali | 0,436 | 10/10 ảnh là vali Roncato |
| Son lì | 0,469 | 10/10 ảnh là son lì Shiseido |
| Ví da | 0,440 | 9 ảnh ví da Pierre Cardin, 1 ví hộ chiếu |
| Siro ho | 0,475 | 9 ảnh siro ho, 1 rượu táo mèo |
| Ô tô | 0,455 | chủ yếu ô tô |

Tắt ngưỡng không cứu được mọi câu: "Dịch truyền" ra thuốc tiêm, "Vữa chít mạch" ra bột trét và xi măng. Cũng không thể bỏ ngưỡng, vì đây là phần từ chối câu ngoài phạm vi (silver đạt 0,952).

**B. Lạc đề do trộn vector ảnh.** Câu không có từ chỉ màu, chất liệu hay hình dạng vẫn cho SigLIP2 chữ ↔ ảnh 90% trọng số.

| Câu | Đang trả về | Khi tắt trộn ảnh |
|---|---|---|
| Máy trạm | xe khoan giếng, máy ấp trứng, ổn áp | 8/10 Lenovo ThinkStation P5 |
| Vắc xin | phần lớn thuốc tiêm, 1 vắc xin cho lợn | 10/10 vắc xin (Varivax, BCG) |
| Thiết bị định vị | màn hình ô tô, camera hành trình, kíp nổ điện | 7/10 Apple AirTag |
| Cảm biến trợ lực điện | cảm biến kích nổ, ABS, máy ấp trứng | 6/10 cảm biến cho xe đạp điện |
| Máy phân tích khí máu | 9/10 máy phân tích huyết học (khác loại) | chưa thử |

Trên cả 500 câu, tắt trộn ảnh cho Recall@10 0,433 so với 0,417 hiện tại (chênh 0,015, CI 95% từ −0,015 đến +0,045). Mức này chưa có ý nghĩa thống kê, vì trộn ảnh giúp một số câu và làm hỏng một số câu khác. Trên bộ mô tả thị giác, trộn ảnh vẫn tăng nDCG@10 thêm 0,216 (25/11). Vì vậy **không nên tắt hẳn**. "Dù lượn" và "Bút làm tan sáp màu" sai cả khi bật và khi tắt, chưa tìm nguyên nhân.

**C. Lỗi nhãn trong bộ đo.** Câu "Bình đựng rượu" đòi tìm "Bình hoa pha lê RCR Adagio": tên là bình hoa nhưng nhãn loại hàng ghi bình đựng rượu.

500 câu test này đã được xem từng câu, nên mọi chỉnh sửa phải chọn tham số trên bộ khác (silver dev, `category-v1`, `descriptive-v1` dev).

---

## 5. Giới hạn (cần nói khi trình bày)

- **Chữ được sinh tự động từ nhãn** (loại hàng do Gemini gán, hãng lấy từ graph). Luồng chữ và điểm cộng của luồng chữ + ảnh cũng dùng chính các nhãn này, nên số của hai luồng đó lạc quan hơn câu người dùng thật gõ. Rõ nhất là mức 0,94 của chữ ở nhóm có hãng.
- **Đáp án theo nhãn sản phẩm, không chấm tay.** Biến thể khác màu của cùng sản phẩm vẫn tính là đúng.
- **Bộ đo thiên về ảnh:** "tìm đúng sản phẩm này" mà chỉ có loại hàng thì chữ vốn thiếu thông tin. Điểm mạnh riêng của luồng chữ (quan hệ hãng, địa danh, "không chứa") không được đo ở đây. Các bộ silver, hops, descriptive của 25/11 đo những phần đó, nhưng trên mã cũ hơn và không so ngang được với bảng này.
- **Ảnh "chụp điện thoại" là giả lập** từ ảnh trong kho, không phải ảnh chụp thật.
- **Chưa xử lý:** câu quan hệ không nêu tên, ví dụ ảnh + "cùng hãng", chưa suy ra sản phẩm từ ảnh. Màu sắc trong chữ chỉ dựa vào độ giống của SigLIP2 và bge-m3, chưa đo riêng.
- **Độ trễ:** chạy trong tiến trình. Kịch bản cách 5 giây chỉ có 30 request mỗi chế độ nên P95 còn thô.

---

## 6. Độ trễ

| Chế độ | Liên tục: n | P50 | P95 | Cách 5 giây: n | P50 | P95 |
|---|---|---|---|---|---|---|
| Chữ → ảnh | 1.000 | 42 | 99 | 30 | 159 | 244 |
| Ảnh → ảnh | 1.000 | 25 | 33 | 30 | 91 | 108 |
| Chữ + ảnh → ảnh | 2.000 | 58 | 84 | 30 | 222 | 268 |

Đơn vị ms. Trong lần chạy liên tục, độ trễ ổn định từ đầu đến cuối (chia 5 đoạn, P50 của mỗi chế độ lệch nhau tối đa 4 ms).

Thời gian đi đâu (trung vị phía server, chạy liên tục, ms):

| Giai đoạn | Chữ | Ảnh | Chữ + ảnh |
|---|---|---|---|
| Giải mã ảnh | – | 1,4 | 1,4 |
| SigLIP2 mã hóa ảnh | – | 16,0 | 16,2 |
| bge-m3 mã hóa chữ | 18,2 | – | 17,5 |
| SigLIP2 mã hóa chữ | 6,1 (chỉ câu có fusion) | – | 5,8 |
| S1 + S2 | 1,4 | – | 1,4 |
| Qdrant | 6,7 | – | – |
| So khớp và xếp hạng | – | 3,4 | 8,6 |
| **Tổng** | **38,3** | **21,7** | **55,0** |

**Vì sao khi cách 5 giây lại chậm hơn:** giả thuyết hợp lý nhất là GPU laptop hạ xung lúc rảnh. Tôi chưa đo trực tiếp xung GPU. Số của ảnh → ảnh khi cách 5 giây (91 ms) khớp với số đo qua API thật ngày 28/11 (server khoảng 85 ms). Khi trình bày về trải nghiệm một người dùng, nên dùng cột "cách 5 giây".

---

## 7. Chọn trọng số (chỉ trên tập dev)

400 sản phẩm dev, 2 kiểu chữ, ảnh sạch, 180 cấu hình, chọn theo nDCG@10 trung bình.

| Cấu hình | nDCG@10 (dev) |
|---|---|
| Chỉ ảnh | 0,782 |
| Chỉ điểm cộng nhắc tên (tốt nhất) | 0,810 |
| Chữ chỉ dùng SigLIP2 (tốt nhất) | 0,837 |
| Chữ chỉ dùng bge-m3 (tốt nhất) | 0,872 |
| Không có điểm cộng nhắc tên (tốt nhất) | 0,876 |
| **Được chọn:** chữ 1,0, tỉ lệ SigLIP2 0,25, cộng 1,0 | **0,878** |

- 8 cấu hình đứng đầu chênh nhau trong 0,003, nên kết quả không nhạy với trọng số. **bge-m3 là phần đóng góp chính**, điểm cộng nhắc tên thêm rất ít.
- **Dev lạc quan hơn test.** Mức hơn ảnh → ảnh (nDCG@10, ảnh sạch) trên dev là +0,073 (loại hàng) và +0,120 (thêm hãng), trên test chỉ còn +0,012 và +0,070. Tôi đã chấm lại tập test bằng đúng đường tính của bước chọn trọng số, kết quả lệch dưới 0,003. Vậy đây không phải lỗi đo. Chỉ nên trích dẫn số test. Trọng số không được chỉnh theo test.

---

## 8. Cách tái lập

Tắt API trước, vì 16 GB RAM và GPU 4 GB không đủ cho cả hai. Cả hai lệnh chỉ đọc dữ liệu.

```powershell
$env:PYTHONPATH = "packages/retrieval/src"
.venv\product-ingest\Scripts\python.exe scripts/benchmark_modes.py tune --n 400 --out data/processed/products-v1/eval/runs/modes-2026-11-30/tune-dev.json
.venv\product-ingest\Scripts\python.exe scripts/benchmark_modes.py run --split test --n 500 --paced 30 --think 5 --out data/processed/products-v1/eval/runs/modes-2026-11-30/run-test.json
```

Trang `/admin/settings` được thêm cùng ngày, ngoài phạm vi báo cáo này, và cho đổi trọng số của luồng chữ + ảnh khi API đang chạy. Bộ đo dùng giá trị mặc định trong mã, tức các giá trị ở mục 2.
