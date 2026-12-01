# 1/12/2026: đo luồng chữ trên domain đồ thị (xuất xứ, hãng, quan hệ sản phẩm)

**Bộ đo:** [eval/graph-v1](../eval/graph-v1/README.md) (sha256 `99d13d1d…`), công cụ `scripts/bench_graph.py`. **Kết quả gốc:** `data/processed/products-v1/eval/runs/graph-v1-2026-12-01/` (ngoài git).
**Mã:** nhánh `chore/products-v1-cleanup`, commit `f590e2e`, cộng bản sửa **chưa commit** ở mục 0.
**Môi trường:** Qdrant local (cùng 30.331 id với Bizfly; payload chỉ khác 2 trường không dùng để lọc hay xếp hạng, vector chưa so), bge-m3 chạy CPU fp16 (API chạy GPU fp16), tắt trộn ảnh. Không đo độ trễ.

Bộ này **thay cho phần luồng chữ** của phép so 3 chế độ ngày 30/11. Phép so đó hỏi "loại hàng + hãng" và đòi đúng một sản phẩm, nên không đo khả năng dùng quan hệ.

---

## 0. Cập nhật sau khi sửa (1/12, cùng ngày)

Mục 1 đến 3 bên dưới là kết quả **trước khi sửa**. Mục này là số **sau khi sửa**, trên cùng bộ câu.

**Đã đổi:**
1. Cụm chỉ xuất xứ ("xuất xứ", "xuất sứ", "nguồn gốc", "sản xuất tại", "nhập khẩu từ", "made in"…) không còn chặn câu địa danh. Gỡ theo **cả cụm**, không thêm từ đơn vào danh sách đệm.
2. Tìm theo **nước** qua cạnh `ORIGIN`, chỉ khi tên nước đứng ngay sau cụm chỉ xuất xứ. "Nước hoa Pháp", "vé máy bay đi Nhật Bản" giữ nguyên.
3. "X xuất xứ ở đâu" trả thêm trường `origin_answer` lấy từ cạnh `ORIGIN` của đúng sản phẩm được nêu tên. Không đổi thứ tự kết quả. Đồ thị không ghi thì nói là chưa ghi. Web hiện thành một ô, kèm ghi chú chưa được người duyệt.

| Phần | R@10 trước → sau | P trước → sau | Đi đúng quan hệ | Sau: chênh R@10 so với không đồ thị (CI 95%) |
|---|---|---|---|---|
| **Tất cả** (1.007 câu) | 0,688 → **0,775** | 0,761 → **0,885** | 76% → 94% | +0,437 (0,395 đến 0,480) |
| **Xuất xứ** (372) | 0,447 → **0,682** | 0,582 → **0,916** | 50% → **100%** | +0,379 (0,332 đến 0,428) |
| O1 đặc sản | 0,866 → 0,933 | 0,887 → 0,978 | 75% → 100% | |
| O2 nơi trong nước | 0,396 → **0,948** | 0,299 → 0,989 | 0% → 100% | |
| O3 theo nước | 0,244 → **0,633** | 0,260 → 0,942 | 0% → 100% | |

Hit@1: tất cả 0,798 → 0,892; xuất xứ 0,677 → 0,930. Các phần hãng, công dụng, hoạt chất, xe tương thích không đổi.
**Tra cứu "X xuất xứ ở đâu"** (75 câu): nêu đúng xuất xứ trong đồ thị 0% → **100%**, không câu nào trả lời về sản phẩm khác. "Đúng" ở đây là đúng theo đồ thị.

**Kiểm tra hồi quy** (so kế hoạch truy vấn trước và sau, trên 3.374 câu):
- 10 bộ cũ (category-v1, descriptive-v1, drug-v1, drug-v2, hops-v1, oos-v1, s1-names-v1, showcase-v1, silver dev, silver test): **0 câu đổi**. hops-v2-holdout không được đọc.
- 30 câu bẫy viết trước khi sửa ("nguồn gốc loài người", "giấy chứng nhận xuất xứ hàng hoá", "nước hoa Pháp"…): **0 câu đổi**.
- graph-v1: 186 câu đổi, đúng các nhóm cần sửa. Ô trả lời xuất xứ chỉ xuất hiện ở 75 câu tra cứu.
- Test: 549 câu pass ở lượt chạy toàn bộ; sau khi chỉnh một dòng quá dài, chạy lại test liên quan đều pass. TypeScript đạt. `ruff` còn 1 lỗi có sẵn ở `s3_storage.py`.

**Giới hạn của số sau sửa:**
- Là **số dev**: cách sửa được rút ra từ chính các câu sai của bộ này. Bằng chứng không làm hỏng câu khác là phần hồi quy, không phải bộ này.
- O3 bị chặn bởi số sản phẩm hiện được: trung bình 4,3 sản phẩm, nên R@10 tối đa 0,673. 3 câu "Nhật Bản" (83 sản phẩm) giảm R@10 (0,8 → 0,5; 0,8 → 0,6; 0,7 → 0,5): trước đó tìm nội dung tình cờ hiện nhiều sản phẩm đúng hơn.
- Câu theo nước **không** có cụm xuất xứ ("hàng Nhật Bản") vẫn là tìm nội dung.
- Ô trả lời **chưa được xem trên trình duyệt**.

## 0b. Chấm 60 cạnh xuất xứ bằng model

Lấy ngẫu nhiên 60/695 cạnh. Chấm mù qua 9router (`scripts/judge_origin_edges.py`): model nhận tên, mô tả và URL, không biết nhãn do ai gắn. Chi tiết từng cạnh: `eval/graph-v1/origin-edge-judgments.csv`.

| Người chấm | Đúng | Sai | Không rõ | Đúng / đã quyết (CI 95%) |
|---|---|---|---|---|
| **Codex** `cx/gpt-6.2-sol` (chính) | 41 | 4 | 15 | 91,1% (79,3 đến 96,5) |
| Gemini `ag/gemini-3.8-flash-medium` | 44 | 6 | 10 | 88,0% (76,2 đến 94,4) |

- **Cả hai cùng xác nhận đúng: 40/60 = 66,7% (CI 54,1 đến 77,3).** Cả hai cùng gọi sai: 3/60 (5%). Hai model đồng ý 85%.
- Không được bỏ phần "không rõ" khi trình bày: 91% chỉ tính trên 45 cạnh Codex quyết được.
- Trong 41 cạnh Codex cho là đúng, 14 dựa vào **hiểu biết của model**, không dựa vào mô tả được cho.
- **Đây không phải người duyệt.** Model không mở được trang nguồn. Cạnh do một model Gemini gắn, nên Gemini chấm là tự chấm; hai model cũng có thể sai giống nhau. Đồ thị vẫn ghi `reviewed = false`.

Lỗi hay gặp là lấy **quốc tịch thương hiệu** làm xuất xứ. 3 cạnh cả hai gọi sai (đề xuất của model, chưa kiểm chứng):

| # | Sản phẩm | Đồ thị ghi | Model đề xuất |
|---|---|---|---|
| 15 | Schwalbe Marathon Mondial | Đức | Indonesia |
| 33 | Bỉm Bobby siêu mỏng L | Nhật Bản | Việt Nam |
| 50 | Thánh đăng ngữ lục (mộc bản Vĩnh Nghiêm) | Ninh Bình | Bắc Giang |

Thêm 4 cạnh một bên gọi sai: bồn cầu INAX AC-4005 (Codex), và 3 cạnh chỉ Gemini gọi sai: "Chạm nổi thấp chạm chìm", "Cây giống xoài Đài Loan", "Kệ bia Sài Gòn, 333…". **Chưa sửa cạnh nào.**

---

## 1. Kết quả chung

1.007 câu quan hệ từ 299 mục (không tính 2 nhóm tra cứu). Đơn vị là sản phẩm trong 10 ảnh đầu.

| Phần | Số câu | Có đồ thị: P | R@10 | Hit@1 | Không đồ thị: P | R@10 | Hit@1 | Chênh R@10 (CI 95%) | Đi đúng quan hệ |
|---|---|---|---|---|---|---|---|---|---|
| **Tất cả** | 1.007 | **0,761** | **0,688** | **0,798** | 0,254 | 0,339 | 0,345 | +0,364 (0,318 đến 0,412) | 76% |
| **Xuất xứ** | 372 | 0,582 | **0,447** | 0,677 | 0,238 | 0,300 | 0,301 | +0,169 (0,116 đến 0,228) | **50%** |
| Hãng | 200 | 0,832 | 0,854 | 0,755 | 0,319 | 0,409 | 0,430 | +0,445 (0,314 đến 0,580) | 100% |
| Công dụng | 150 | 0,756 | 0,623 | 0,833 | 0,296 | 0,323 | 0,327 | +0,300 (0,206 đến 0,391) | 76% |
| Hoạt chất | 150 | 0,975 | 0,941 | 0,980 | 0,238 | 0,375 | 0,393 | +0,566 (0,468 đến 0,662) | 98% |
| Xe tương thích | 135 | 0,917 | 0,896 | 0,956 | 0,171 | 0,324 | 0,304 | +0,572 (0,446 đến 0,699) | 85% |

"Chênh" tính trung bình theo mục, nên có thể lệch nhẹ so với hiệu hai cột (trung bình theo câu).

**Cách đọc:** đáp án lấy từ chính đồ thị. Bảng này cho thấy tìm kiếm thường không tự suy ra được quan hệ, và luồng đồ thị thực thi quan hệ tốt đến đâu. Nó **không** chứng minh cạnh trong đồ thị đúng (mục 4).

---

## 2. Phần xuất xứ

| Nhóm | Ví dụ | Số câu | Có đồ thị P / R@10 | Không đồ thị P / R@10 | Đi đúng quan hệ |
|---|---|---|---|---|---|
| O1 đặc sản của một nơi | "đặc sản Buôn Ma Thuột" | 40 | **0,887 / 0,866** | 0,524 / 0,637 | 75% |
| O4 cùng vùng với một sản phẩm | "sản phẩm cùng xuất xứ với Tranh gốm Phù Lãng" | 81 | **0,800 / 0,570** | 0,071 / 0,152 | 100% |
| O5 cùng nước với một sản phẩm | "sản phẩm cùng xuất xứ với Poco F2 Pro" | 75 | **0,885 / 0,365** | 0,063 / 0,031 | 100% |
| O2 sản phẩm của một nơi trong nước | "sản phẩm xuất xứ từ Bình Định" | 100 | 0,299 / 0,396 | 0,345 / **0,497** | **0%** |
| O3 sản phẩm của một nước | "sản phẩm xuất xứ từ Pháp" | 76 | 0,260 / 0,244 | 0,300 / **0,287** | **0%** |

**Kết luận:** hỏi bằng "đặc sản <nơi>" hoặc đi từ một sản phẩm thì đồ thị hoạt động. Hỏi thẳng **"sản phẩm xuất xứ từ <nơi>" thì không câu nào đi qua đồ thị**, và kết quả còn kém hơn tìm kiếm thường.

### Tra cứu một sản phẩm ("X xuất xứ ở đâu", 75 câu)

Tìm đúng sản phẩm ở hạng 1: 100%. **Nêu được xuất xứ trong kết quả tìm kiếm: 0%.** Theo mã giao diện, khi mở một ảnh có đồ thị quan hệ gồm cả xuất xứ (chưa kiểm trên trình duyệt). Để so sánh, câu hỏi hãng ("X là của hãng nào") nêu được hãng ở 100% câu.

---

## 3. Nguyên nhân lỗi

| # | Lỗi | Ảnh hưởng | Nguyên nhân | Mức kiểm chứng |
|---|---|---|---|---|
| 1 | "sản phẩm xuất xứ từ / nguồn gốc / xuất sứ <nơi trong nước>" | O2: 0/100 câu đi qua đồ thị; thêm "đặc sản xuất xứ từ" của O1 | `_names_only_goods` chỉ cho qua khi mọi từ ngoài địa danh là từ đệm hoặc loại hàng. `PLACE_FILLER` (`pipeline.py:252`) thiếu "xuất", "nguồn", "gốc", "sứ" | **Đã xác nhận bằng phép thử** (dưới) |
| 2 | Câu theo **nước** | O3: 0/76 | `index_places` (`enrichment.py:1011`) cố ý chỉ lập chỉ mục nơi ở Việt Nam (thiết kế ngày 25/11) | Đọc mã |
| 3 | Gõ **không dấu** "san pham xuat xu ..." | O2 và O3: R@10 0,00 | Không đi qua đồ thị rồi bị ngưỡng ngoài phạm vi từ chối | Trạng thái trong trace |
| 4 | "X xuất xứ ở đâu" không trả giá trị | O6 | Chưa có luồng tra cứu thuộc tính xuất xứ | Trace: tìm nội dung thường |
| 5 | "**hàng thương hiệu** X" | 0/25 có kết quả | Nhận đúng quan hệ hãng nhưng không còn đích. Chưa tìm nguyên nhân | Quan sát |
| 6 | "**phụ tùng lắp cho** <dòng xe>" | R@10 0,46, trong khi "phụ kiện dùng cho" đạt 0,98 | Không đi qua quan hệ xe tương thích. Chưa tìm nguyên nhân | Quan sát |
| 7 | "sản phẩm có công dụng X" | không đi qua quan hệ công dụng | Chỉ cách hỏi bắt đầu bằng "thuốc" đi qua đồ thị (80% và 76%) | Quan sát |
| 8 | "hãng sản xuất X còn bán gì" | vẫn hiện X | Đã biết từ 30/11 | Quan sát |

**Phép thử lỗi 1** (chỉ đổi trong bộ nhớ của một tiến trình riêng, **chưa sửa mã**): thêm 4 từ "xuất, sứ, nguồn, gốc" vào `PLACE_FILLER`.

| Nhóm | Đi qua đồ thị | P | R@10 | Hit@1 |
|---|---|---|---|---|
| O2 (100 câu) | 0% → 100% | 0,299 → 0,989 | 0,396 → **0,948** | 0,460 → 1,000 |
| "đặc sản xuất xứ từ" (10 câu) | 0% → 100% | 0,600 → 0,967 | 0,663 → 0,933 | 0,700 → 1,000 |

Đây **chưa phải bản sửa đã kiểm chứng**. Nới danh sách từ đệm làm cổng lọc dễ mở hơn. Bản đầu của tính năng địa danh từng làm hỏng 26/44 câu đánh giá có địa danh. Trước khi dùng phải chạy lại mọi bộ câu có địa danh và các câu ngoài phạm vi (không đụng hops-v2-holdout). Số 0,948 là số dev.

### Vì sao O4 và O5 có P cao nhưng R@10 thấp

Hai lý do, cả hai đều do thiết kế:
- **Ít sản phẩm được hiện:** trung bình 2,2 (O4) và 3,7 (O5). Với số hiện đó, R@10 tối đa chỉ là 0,58 và 0,38.
- **Chỉ giữ cùng nhóm hàng** với sản phẩm gốc. Nếu đáp án chỉ tính cùng nhóm, R@10 là **0,919** (O4) và 0,581 (O5).

---

## 4. Chất lượng đồ thị

| Quan hệ | Cạnh | Sản phẩm | Giá trị | Giá trị chỉ có 1 sản phẩm | **Người đã duyệt** | Giá trị có ghi trong chữ của sản phẩm |
|---|---|---|---|---|---|---|
| **ORIGIN** | 695 | 695 | 157 | 90 | **0%** | 74% |
| MADE_BY | 723 | 723 | 414 | 271 | 99% | 100% |
| TREATS | 2.451 | 1.202 | 1.405 | 1.063 | 0% | 57% |
| HAS_INGREDIENT | 761 | 524 | 546 | 424 | 0,1% | 83% |
| FITS | 286 | 151 | 250 | 230 | 0% | 78% |

- **Cạnh xuất xứ chưa cạnh nào được người duyệt.** Chưa có số về độ đúng.
- "Có ghi trong chữ" chỉ là dấu hiệu có căn cứ. Không ghi chưa chắc sai, có ghi chưa chắc đúng (có thể là địa chỉ nhà sản xuất).
- Cạnh còn **thiếu**: "Gạch Tuynel Bình Định" không có cạnh xuất xứ. Tìm theo tên, có 19 sản phẩm mang tên một nơi đã biết mà không có nhãn xuất xứ, trong đó có trùng chữ nhầm ("Đồng hồ" với "Đông Hồ"). Chưa đo mức thiếu trong mô tả.
- Mỗi sản phẩm chỉ có tối đa một xuất xứ; 90/157 nơi chỉ có một sản phẩm.

**Việc cần người làm:** chấm 60 cạnh trong `eval/graph-v1/origin-edge-sample.csv` (đúng, sai, không rõ). Kết quả cho tỉ lệ đúng của cạnh xuất xứ kèm khoảng tin cậy.

---

## 5. Giới hạn

- Đáp án là cạnh của đồ thị: **tự kiểm** phần thực thi, thiên lợi cho luồng đồ thị so với tìm kiếm thường.
- Câu sinh từ mẫu, không phải câu người dùng thật. Nhiều cách hỏi của một mục không phải mẫu độc lập (CI đã gom theo mục).
- Câu theo sản phẩm chỉ dùng sản phẩm có tên không trùng.
- Một số nhóm ít mục: O1 có 10, "đặc sản cùng vùng" có 6 câu.
- Một số câu công dụng đọc gượng vì lấy nguyên nhãn đồ thị ("thuốc trị kháng sinh").
- Đã sửa bộ đo một lần sau lượt đầu do 2 lỗi đáp án (xem README). Số tổng R@10 lượt đầu 0,656, sau sửa 0,688; hai lượt khác bộ câu nên không so như cải thiện.
- Chạy một lần, CPU. Chưa đối chiếu từng câu với API trên GPU.

## 6. Nên làm tiếp (theo thứ tự)

1. Khởi động lại API và xem ô trả lời xuất xứ trên trình duyệt.
2. Người kiểm lại các cạnh bị model gọi sai, rồi sửa trong `/admin`.
3. Hiện nhiều sản phẩm hơn cho câu theo nước và "cùng xuất xứ".
4. Tìm nguyên nhân lỗi 5 và 6 ở mục 3.
5. Rà cạnh xuất xứ của hàng công nghiệp mang thương hiệu nước ngoài.
