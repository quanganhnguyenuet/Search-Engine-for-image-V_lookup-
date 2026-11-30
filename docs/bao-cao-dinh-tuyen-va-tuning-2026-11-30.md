# 30/11/2026 (tối): định tuyến tìm kiếm, sửa 2 lỗi, tuning và đo lại

**Mã:** nhánh `chore/products-v1-cleanup`, chưa commit. **Máy:** RTX 3050 Laptop 4 GB, Qdrant cục bộ, 30.331 ảnh.
**Công cụ:** `scripts/tune_text_search.py` (chọn trên dev, kiểm held-out), `scripts/benchmark_modes.py` (3 chế độ). Kết quả gốc: `data/processed/products-v1/eval/runs/text-tuning-2026-11-30/` và `.../modes-2026-11-30-routing/` (không nằm trong git).

---

## 1. Tóm tắt

- **Vì sao Recall chữ → ảnh trông thấp:** ba lý do. (1) Câu chỉ ghi loại hàng nhưng đáp án là đúng một sản phẩm. (2) Bộ đo tính sản phẩm khác cùng loại là sai. (3) **Hai lỗi thật** của luồng chữ.
- **Đã sửa 2 lỗi:** ngưỡng từ chối nhầm từ chỉ loại hàng, và trộn vector ảnh làm kết quả lạc đề.
- **Held-out (chạy một lần):** câu chung chung tăng Recall@10 từ 0,573 lên **0,642** (+0,069, CI 95% từ +0,039 đến +0,099). Các bộ khác không giảm.
- **Tuning tham số:** 30 cấu hình đổi từng tham số một, không cấu hình nào đạt tiêu chí nhận. Tham số hiện tại giữ nguyên. Phần cải thiện đến từ 2 sửa đổi cấu trúc.
- **Bộ đo** có thêm đáp án "đúng loại", dùng cho câu chung chung.

---

## 2. Khi nào dùng tìm bằng chữ, khi nào trộn ảnh

### 2.1 Chọn chế độ theo đầu vào

| Người dùng đưa | Chế độ | Ghi chú |
|---|---|---|
| Chỉ ảnh | Ảnh → ảnh | SigLIP2, so trong RAM, gom theo sản phẩm. Nhanh nhất |
| Ảnh + chữ | Chữ + ảnh → ảnh | Ảnh chọn đối tượng, chữ lái thứ tự (bge-m3 75%, SigLIP2 25%) |
| Chỉ chữ | Chữ → ảnh | Định tuyến theo bảng 2.2 |

### 2.2 Bên trong luồng chữ → ảnh

| Câu thuộc loại | Xếp hạng bằng | Trộn ảnh |
|---|---|---|
| "Thuốc không chứa X" | graph, chỉ thuốc đã kiểm tra được | không |
| Quan hệ ("hãng làm X còn bán gì", "cùng hãng"), địa danh ("đặc sản Bến Tre"), "lắp cho xe …", "chứa X", "thuốc <bệnh>" | graph + chữ | không |
| Nêu tên sản phẩm hoặc hãng | graph + chữ (bge-m3 + từ khoá) | không |
| Nhiều vế "A và B", lọc hạng thời trang, mục thuốc riêng | chữ, chia chỗ giữa các vế | không |
| Câu không nói về hàng | **từ chối** | – |
| Mô tả có **màu, chất liệu, hình dạng** ("chuột máy tính màu trắng") | trộn: 10% chữ, 90% ảnh | **có** |
| Còn lại (tên loại hàng, mô tả chung) | **chỉ trộn khi hai kênh đồng ý**, nếu không thì chỉ chữ | **tuỳ câu** |

Hai luật mới:

1. **Ngưỡng từ chối.** Câu bị từ chối khi không nêu tên, ở xa mọi tên sản phẩm (cosine < 0,48), **và** cả câu (bỏ các từ hỏi như "cho tôi xem") không được viết nguyên văn trong loại hàng hay tên sản phẩm nào. Phải khớp **cả câu**: "lời bài hát Nối vòng tay lớn" có chứa từ "vòng tay" nhưng vẫn bị từ chối.
2. **Điều kiện đồng ý.** Lấy 10 ảnh đầu mà SigLIP2 chọn theo câu. Nếu **ít nhất 90%** số ảnh đó thuộc nhóm hàng mà 10 ảnh đầu của kênh chữ cũng có thì trộn, nếu không thì chỉ dùng chữ. Lý do: SigLIP2 hiểu nhiều từ tiếng Việt kém, ví dụ "máy trạm" từng ra xe khoan giếng. Khi đó 90% điểm đến từ kênh sai.

Câu gõ **không dấu** không được nhận ra màu hay chất liệu, nên đi theo luật đồng ý.

---

## 3. Chọn luật (chỉ trên dev)

| Bộ dev | Số câu | Nhãn |
|---|---|---|
| silver-v1.1 | 222 | tự động (tên, hãng, nhiều ý, quan hệ, ngoài phạm vi) |
| descriptive-v1 | 56 | **chấm tay**, làm trọng tài cho việc trộn ảnh |
| generic (mới) | 300 | câu chỉ là loại hàng, đáp án là mọi sản phẩm có loại hàng hoặc tên chứa cụm đó. Có lợi cho kênh chữ |
| category-v1 | 63 + 30 | theo nhóm hàng |
| hops-v1 | 40 | chấm tay (câu quan hệ) |
| oos-v1 (mới) + silver ngoài phạm vi | 40 + 21 | phải từ chối |

Mỗi câu chạy với 6 cấu hình (chỉ chữ, và trộn với tỉ lệ chữ 0,1 / 0,3 / 0,5 / 0,7 / 0,9), rồi các luật được so offline. Số trong bảng là chênh trung bình so với **cách cũ**, cân bằng giữa các bộ:

| Luật | Chênh trung bình | Ghi chú |
|---|---|---|
| Không bao giờ trộn | −0,001 | descriptive **−0,214**, trộn ảnh rất cần cho câu mô tả |
| Câu không thuộc tính: tăng tỉ lệ chữ lên 0,5 | +0,028 | descriptive −0,032 (có ý nghĩa), **loại** |
| Đồng ý ≥ 70% / 80% / **90%** / 100% | +0,019 / +0,021 / **+0,023** / +0,021 | không bộ nào giảm đáng kể ở 70–90% |

**Chọn 90%.** Đây là đỉnh, không nằm ở mép lưới. Code thật cho đúng số của bản mô phỏng. Chỉ 11/751 câu cho bộ ảnh khác bản mô phỏng. Cả 11 đều không đủ điều kiện trộn, và chạy lặp lại cùng cấu hình cũng ra bộ ảnh khác (tính không ổn định có sẵn của truy vấn gom nhóm), nhưng recall không đổi.

**Ngưỡng từ chối:** câu loại hàng bị từ chối nhầm giảm từ 2,0% xuống 0. Số câu ngoài phạm vi bị từ chối giữ nguyên (0,850 trên 40 câu mới, 0,952 trên silver). Bộ generic bằng 0 là do cách sinh câu, nên bằng chứng thật là **không nhận thêm câu ngoài phạm vi nào**.

### 3.1 Tuning từng thành phần

| Thành phần | Đã thử | Kết quả |
|---|---|---|
| Luồng chữ (30 cấu hình) | `w_category`, `lexicon_min_share`, `knn_*`, `depth`, `category_prefetch`, `out_of_scope_max`, `dense_seed_*`, `min_group_size`, trọng số graph | **giữ nguyên** |
| Trộn ảnh | số ứng viên chữ 25/100/200, ứng viên ảnh 10/50/100, tỉ lệ chữ theo loại câu | giữ nguyên, câu mô tả vẫn 10% chữ |
| Ảnh → ảnh | lưới margin và số chỗ (leave-one-out, 1.500 câu dev) | cấu hình mạnh nhất +0,008 R@10 nhưng độ phủ sản phẩm −0,013, **giữ nguyên** |
| Chữ + ảnh | 180 cấu hình (sáng nay) | chữ 1,0, SigLIP2 0,25, cộng nhắc tên 1,0 |

Tiêu chí nhận được viết trong mã trước khi chạy: không bộ nào giảm đáng kể, khả năng từ chối không giảm, trung bình tăng ≥ 0,005 và ít nhất một bộ tăng có ý nghĩa. Đáng chú ý:
- `out_of_scope_max` = 0,44 đạt +0,005 nhưng từ chối kém đi, nên **loại**.
- `w_category` giảm xuống thì mất điểm ở nhiều bộ, tăng lên thì descriptive giảm. Mức 0,2 hiện tại là hợp lý.
- Vài cấu hình tăng 0,001–0,002, tức mức nhiễu. Không gộp chúng lại, vì làm vậy là khớp quá vào dev.

---

## 4. Kiểm tra held-out (một lần)

| Bộ | Cũ → Mới | Chênh (CI 95%) |
|---|---|---|
| descriptive-v1 test, chấm tay, nDCG@10 | 0,781 → 0,784 | +0,003 (−0,025 đến +0,038) |
| generic test (300 loại hàng không có trong 500 câu đã xem), Recall@10 | 0,573 → **0,642** | **+0,069** (+0,039 đến +0,099) |
| cùng bộ, nDCG@10 | 0,571 → **0,641** | +0,071 (+0,040 đến +0,100) |
| silver-v1.1 test, Recall@10 | 0,983 → 0,983 | 0 |
| silver test, từ chối ngoài phạm vi | 0,966 → 0,966 | 0 |
| Câu loại hàng bị từ chối nhầm | 1,7% → 0% | – |

Chưa chạy hops-v2-holdout, vì quy tắc của bộ này chỉ cho chạy sau khi commit. Trên hops-v1 (dev) kết quả không đổi.

---

## 5. Bộ đo 3 chế độ sau khi sửa

500 sản phẩm test. Hai loại đáp án:
- **Đúng sản phẩm:** các ảnh khác của chính sản phẩm đó.
- **Đúng loại:** ảnh của mọi sản phẩm có loại hàng hoặc tên chứa cụm loại hàng; khi chữ có hãng thì phải đúng hãng. Trung vị số ảnh đúng mỗi câu là 20 (loại hàng) và 17 (loại + hãng). Đáp án này theo nhãn nên có lợi cho kênh chữ, và bỏ sót từ đồng nghĩa.

500 câu này đã được xem khi tìm lỗi. Luật được chọn trên dev, còn bằng chứng sạch nằm ở mục 4.

Mỗi ô ghi Recall@10 / nDCG@10.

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

Chữ + ảnh hơn ảnh → ảnh theo đáp án đúng loại từ +0,087 đến +0,185 Recall@10, mọi CI đều trên 0.

**Chữ → ảnh trước và sau khi sửa, cùng 500 câu:**

| Chữ | Đúng sản phẩm | Đúng loại | Câu không có kết quả |
|---|---|---|---|
| loại hàng | 0,417 → 0,444 (CI +0,008 đến +0,046) | 0,589 → **0,642** (+0,031 đến +0,076) | 3,2% → 0,4% |
| loại + hãng | 0,613 → 0,623 (chưa có ý nghĩa) | 0,734 → **0,759** (+0,007 đến +0,044) | 2,2% → 0,4% |

Ảnh → ảnh và chữ + ảnh không đổi.

### Độ trễ (ms, P50 / P95)

| Chế độ | Gửi liên tục (300 câu đầu) | Cách 5 giây (30 request) |
|---|---|---|
| chữ | 38 / 87 | 134 / 247 |
| ảnh | 23 / 31 | 82 / 134 |
| chữ + ảnh | 52 / 74 | 207 / 339 |

Từ câu 350 đến 450, cả 3 chế độ cùng chậm hẳn, kể cả ảnh → ảnh vốn không đổi mã (P50 từ 23 lên 49 ms). Đây là nhiễu bên ngoài, nên số "gửi liên tục" lấy từ 300 câu đầu. Tính cả 500 câu thì P95 là 124 / 52 / 147 ms. Luật mới **không làm luồng chữ chậm đi**: lần đo trước là 42 / 99. P95 cột cách 5 giây còn thô vì chỉ có 30 request.

---

## 6. Ví dụ trước và sau (không chặn ảnh nào, như người dùng gõ)

| Câu | Trước | Sau |
|---|---|---|
| Vali | từ chối | 10 ảnh vali Roncato |
| Son lì | từ chối | 10 ảnh son lì Shiseido |
| Ví da | từ chối | 9 ví da, 1 ví hộ chiếu |
| Dịch truyền | từ chối | 8 Lactated Ringers, 2 dây truyền dịch |
| Sách giáo khoa | từ chối | 10 ảnh sách giáo khoa |
| Máy trạm | xe khoan giếng, máy ấp trứng | 8 ThinkStation, 2 trạm bơm truyền |
| Vắc xin | thuốc tiêm, vắc xin lợn | 10 ảnh vắc xin |
| Thiết bị định vị | màn hình ô tô, kíp nổ điện | 7 Apple AirTag |
| Cảm biến trợ lực điện | cảm biến ô tô, máy ấp trứng | 6 cảm biến xe đạp điện, có cảm biến PAS cần tìm |
| chuột máy tính màu trắng | chuột | không đổi (vẫn trộn ảnh) |
| thời tiết Hà Nội ngày mai | từ chối | vẫn từ chối |

---

## 7. Còn sai

| Câu | Hiện tại | Lý do |
|---|---|---|
| Siro ho | 6 ảnh siro ho, **4 ảnh ghế công thái học Sihoo Doro** (trước đây bị từ chối) | kênh chữ thấy tên "Sihoo Doro" gần giống "Siro ho" |
| Ô tô | chủ yếu xe, lẫn hộp số và tượng đặt taplo | câu quá chung |
| Trợ ti | 5 ảnh máy trợ thính, 1 núm vú | "trợ ti" gần "trợ thính" |
| Máy phân tích khí máu | 9/10 máy huyết học (không đổi) | hai kênh cùng nhóm thiết bị y tế; luật đồng ý chỉ xét nhóm hàng, không xét loại cụ thể |
| Dù lượn, Bút làm tan sáp màu | sai cả trước và sau | chưa tìm nguyên nhân |

**Bước tiếp theo đề xuất:** đưa nhãn loại hàng vào văn bản được embed và đánh chỉ mục (cần embed lại và cập nhật Qdrant). Phải đo bằng bộ chấm tay, **không** dùng bộ generic hay 500 câu này vì chúng sinh từ chính nhãn đó.

Trang `/admin/settings` chưa có 2 tham số mới (`scope_by_name`, `fusion_agreement`), nên hệ thống dùng mặc định trong mã.

---

## 8. Tái lập

Tắt API trước. Mọi lệnh chỉ đọc dữ liệu.

```powershell
$d = "data/processed/products-v1/eval/runs/text-tuning-2026-11-30"
$py = ".venv\product-ingest\Scripts\python.exe"
& $py scripts/tune_text_search.py collect --split dev --out $d/dev.json
& $py scripts/tune_text_search.py analyse $d/dev.json
& $py scripts/tune_text_search.py sweep --out $d/sweep-dev.json
& $py scripts/tune_text_search.py collect --split test --out $d/test.json   # chỉ khi đã chốt
& $py scripts/benchmark_modes.py run --split test --n 500 --out data/processed/products-v1/eval/runs/modes-2026-11-30-routing/run-test.json
```
