# V-Lookup: query mẫu, luồng tìm thuốc, case khó, hạn chế và hướng phát triển

**Ngày:** 1/12/2026. **Mã:** nhánh `chore/products-v1-cleanup`, `f590e2e` cộng bản sửa xuất xứ chưa commit.
**Cách kiểm:** mọi query mẫu ở mục 2, 4 và 5 được chạy ngày 1/12 trên máy (Qdrant local, model chạy CPU, cùng pipeline với API), **trừ dòng có ghi nguồn khác**. Chưa xem lại trên trình duyệt. Dữ liệu hoặc code đổi thì phải chạy lại.

Mỗi mục ứng với 1–2 slide.

> **Đọc mục 0 trước.** Các mục sau được viết **trước bản vá** sáng 1/12; chỗ nào khác nhau thì theo mục 0.

---

## 0. Cập nhật sau bản vá (sáng 1/12, đã chạy lại)

### Số liệu

| Bộ đo | Trước → sau bản vá | Dùng trên slide |
|---|---|---|
| hops-v2 holdout | 0,938 / 0,957, **không đổi** (40/40 câu có 10 ảnh đầu giống hệt) | Dùng như mục 1 |
| showcase, luồng thường (ảnh / sản phẩm) | 0,939 / 0,846 → 0,967 / 0,865 | Giữ **số trước bản vá**: bản vá nhắm vào chính các câu sai của bộ này, nên số sau là số dev |
| showcase, mục thuốc | 0,962 → **0,937** | Nếu dùng số mới thì ghi 0,937. Giảm chủ yếu ở "siro an thần": chỉ còn 1 thẻ |

**Đánh đổi đã biết:** trên bộ mô tả chấm tay (descriptive-v1), luật "loại hàng khớp từng chữ" làm nDCG@10 **giảm 0,777 → 0,751**; ví dụ "giày thể thao" chỉ còn 1 sản phẩm. Đo bằng cách bật và tắt riêng luật này. **Không demo câu chỉ ghi một loại hàng.**

Số graph-v1 ở mục 1 đo **trước** bản vá và trước đợt sửa dữ liệu; chưa chạy lại.

### Case ở mục 4

| Đã vá (chạy lại, thấy đúng như mong đợi) | Còn lại |
|---|---|
| Pamisol không còn trong câu hạ sốt, đau đầu (sửa dữ liệu) | `thuốc đau khớp cho người già`: **không có cảnh báo nào** |
| Câu thuốc có đối tượng ở trang chính không liệt kê thuốc, web chuyển sang mục Thuốc | `thuốc cao huyết áp cho bà bầu`: **Aucardil chưa bị cảnh báo** |
| `thuốc đau dạ dày` không còn Atropin, Tinidaz | `thuốc đau đầu cho bà bầu`: các thuốc không bị cảnh báo **không có nghĩa là an toàn** |
| `hàng thương hiệu Mobil`, `phụ tùng lắp cho …`, `… còn bán gì` | `siro an thần` ở mục Thuốc chỉ ra 1 thẻ |
| `sản phẩm có công dụng hạ huyết áp`, `thuốc táo bón`, `thuốc mất ngủ` đi qua cạnh công dụng | `dù lượn` còn lẫn lưới cầu lông |
| `siro ho` không còn lẫn ghế; `máy phân tích khí máu` ra đúng loại ở đầu | `hàng Nhật Bản` (không có chữ xuất xứ) vẫn tìm theo nội dung |
| `Bỉm Bobby … xuất xứ ở đâu` trả "chưa ghi" (đã bỏ cạnh chưa kiểm chứng) | |

"Đã vá" nghĩa là các câu mẫu ra đúng như mong đợi, **không** phải kết quả đã được người chuyên môn chấm.

**Bảng cảnh báo:** thêm 3 luật (paracetamol 500 mg cho trẻ, indapamid khi mang thai và cho con bú, amlodipin khi mang thai), câu trích đã đối chiếu nguyên văn trên trang NHS ngày 1/12. Cả bảng vẫn **chưa được dược sĩ duyệt**. **Chưa có cảnh báo cho người già.**

**Dữ liệu:** đợt release `admin-safety-audit` sửa 7 sản phẩm và đánh dấu một số là người duyệt. Chỉ nói "đã được người duyệt" trên slide nếu có người thật đã kiểm.

### Demo chiều nay

- **Dùng được:** các câu ở mục 2. Câu 6 và `Bỉm Bobby … xuất xứ ở đâu` đều minh hoạ "không đoán".
- **Tránh:** câu thuốc cho người già; câu chỉ ghi một loại hàng; `siro an thần`; `dù lượn`.

---

## 1. Số liệu chính

| Bộ đo | Đo cái gì | Kết quả | Phải ghi kèm |
|---|---|---|---|
| **hops-v2 holdout** (40 câu, chấm tay) | Multi-hop, multi-intent theo hãng và loại hàng | Recall@10 **0,938** và **0,957**; P@10 0,880 và 0,930 | Recall tính trên các ảnh đã chấm (cận trên). Không có câu single, không đo xuất xứ |
| **showcase-v1** (49 câu có đáp án theo sản phẩm) | Các khả năng chính | Theo ảnh **0,939**, theo sản phẩm **0,846**. Single 0,991 / 0,936; multi-intent 0,971 / 1,000; multi-hop 0,929 / 0,939 (ảnh / sản phẩm) | Chọn theo điểm mạnh. Nhóm hàng rộng (8 câu) chỉ đạt 0,738 / 0,350. Chia 3 loại là gom sau |
| **graph-v1** (1.007 câu quan hệ) | Domain đồ thị | Recall@10 theo sản phẩm **0,775** so với 0,339 khi không dùng đồ thị; riêng xuất xứ **0,682**, độ chính xác 0,916 | Số dev. Đáp án lấy từ đồ thị |
| **showcase-v1, 38 câu thuốc** | Mục thuốc so với luồng thường | Recall@10 **0,962** so với 0,721 | Chọn theo điểm mạnh |
| **Cạnh xuất xứ** (60/695 cạnh) | Đồ thị đúng không | 2 model cùng xác nhận đúng **40/60**; Codex: 41 đúng, 4 sai, 15 không rõ | **Model chấm, không phải người duyệt** |

Ba bộ tính khác nhau, **không gộp thành một con số**.

---

## 2. Query mẫu để demo (đã chạy)

| # | Khả năng | Gõ | Hệ thống trả về |
|---|---|---|---|
| 1 | Đặc sản theo nơi | `đặc sản Bến Tre` | Cơm dừa, Bánh tráng sữa, Dừa sấy, Kẹo gừng Thành Long |
| 2 | Không dấu | `dac san ben tre` | Cùng 4 sản phẩm trên |
| 3 | Nguồn gốc trong nước (mới sửa) | `sản phẩm có nguồn gốc từ Bình Định` | Đồng Đan Hội / Bằng Châu, Cặp tượng chim thần Garuda |
| 4 | Theo nước (mới) | `sản phẩm xuất xứ từ Pháp` | Vịt xiêm Pháp, Peugeot 5008, Piascledine, Renault Duster, Etiaxil |
| 5 | Hỏi xuất xứ (mới) | `Gà trống gốm Bát Tràng men rạn xuất xứ ở đâu` | Ô trả lời: **Bát Tràng** |
| 6 | **Không đoán** | `Asus TUF Gaming A16 xuất xứ ở đâu` | Ô trả lời: **đồ thị chưa ghi xuất xứ** |
| 7 | Multi-hop xuất xứ | `sản phẩm cùng xuất xứ với Tranh gốm Phù Lãng` | Gốm men da lươn Phù Lãng |
| 8 | Multi-hop hãng | `sản phẩm khác của hãng làm Asus TUF Gaming A16` | Asus X415, ROG Phone 6, ProArt PA278QV |
| 9 | Multi-intent | `đặc sản Bến Tre và đồ gốm Bát Tràng` | Có cả đặc sản Bến Tre và gốm Bát Tràng |
| 10 | Xe tương thích | `phụ kiện dùng cho Shimano Deore XT` | 3 phụ tùng Shimano |
| 11 | Từ chối ngoài phạm vi | `dự báo thời tiết Đà Nẵng ngày mai` | Không trả kết quả |
| 12 | Thuốc cùng hoạt chất | Mục thuốc: `thuốc cùng hoạt chất với Telfast HD 180` | 4 thuốc fexofenadin |
| 13 | Điều kiện "không chứa" | Mục thuốc: `thuốc ho không chứa codein` | 6 thuốc, kèm ghi chú "chỉ là không thấy ghi"; loại 1 thuốc chưa có thành phần |
| 14 | **Biết từ chối cho an toàn** | Mục thuốc: `thuốc không chứa kháng sinh` | Không trả kết quả vì không kiểm tra được điều kiện theo nhóm chất |
| 15 | Thuốc ngoài kho | Mục thuốc: `Panadol Extra` | Không có thẻ "khớp"; chỉ có nhóm "Gần giống" |

Câu 3–6 dựa trên bản sửa chưa commit: cần **khởi động lại API** và build lại web. Câu 5 và 6 cần xem ô trả lời trên trình duyệt trước.

---

## 3. Luồng tìm thuốc

### 3.1. Luồng hiện tại

```
Câu hỏi ở mục /thuoc
  │
  ├─ 1. Khoá phạm vi: chỉ mục Thuốc (hoặc TPCN, tách riêng). Thuốc thú y không thuộc mục nào.
  │     Lọc thêm theo nhóm và dạng bào chế nếu người dùng chọn.
  │
  ├─ 2. Tách đối tượng: "bà bầu", "trẻ em", "cho con bú" được tách khỏi tên bệnh
  │     để vẫn tìm đúng bệnh.
  │
  ├─ 3. Hiểu câu: tên thuốc / bệnh (cạnh TREATS) / hoạt chất (HAS_INGREDIENT) /
  │     "cùng hoạt chất với X" / "không chứa X"
  │
  ├─ 4. Xếp hạng trong phạm vi: chữ + từ khoá + đồ thị (không trộn ảnh).
  │     Trả 10 THẺ SẢN PHẨM, mỗi thẻ tối đa 3 ảnh.
  │
  ├─ 5. Gắn cảnh báo theo đối tượng: 22 luật theo hoạt chất, đối chiếu tên thuốc,
  │     nhãn hoạt chất và chữ trên hộp.
  │
  └─ 6. Trình bày 3 nhóm:  Khớp trực tiếp  |  Nên tránh / cần bác sĩ quyết định (thu gọn)
                           |  Gần giống, chưa chắc liên quan
```

### 3.2. Luồng đã được cập nhật thế nào

| Bước | Thay đổi | Vì sao | Số đo tại thời điểm đó |
|---|---|---|---|
| 28/11 | "thuốc <bệnh>" tìm theo cạnh công dụng | Tìm theo chữ không đủ | silver 0,978 và category 0,887 không đổi; descriptive 0,764 → 0,762 |
| 29/11 ① | Mục Thuốc riêng, TPCN tách, trả thẻ sản phẩm, trang `/thuoc` | 1 thuốc nhiều ảnh chiếm hết top 10; TPCN không phải thuốc | Luồng cũ → mục thuốc: thuốc đúng mỗi câu 2,57 → 3,77; sai công dụng 0,163 → 0,104; precision 0,582 → 0,479. **Cắt cùng độ dài thì thứ hạng không khác** (nDCG 0,629 và 0,640) |
| 29/11 ② | Siết luật gộp nhóm công dụng | Ví dụ "ung thư dạ dày" bị tính là "đau dạ dày" | Sai công dụng 0,104 → 0,082; nDCG 0,777 → 0,788 |
| 29/11 ③ | Kết quả ổn định giữa các lần chạy; thêm cảnh báo | Cùng một câu cho thứ tự khác nhau | – |
| 29/11 ④ | Câu có đối tượng vẫn tìm theo bệnh; thuốc bị cảnh báo tách nhóm riêng | Luồng thường từ chối hoặc không cảnh báo | Xem 3.3 |
| 29/11 ⑤ | Mở rộng theo hoạt chất, quan hệ nhiều bước | Câu hoạt chất chỉ ra nhóm "gần giống" | drug-v2, thường → thuốc: Recall@10 0,715 → 0,942; nDCG 0,713 → 0,907 |
| 30/11, chạy lại 1/12 | Đo trên bộ trình diễn | | 38 câu: Recall@10 0,721 → 0,962 (thường → thuốc); mục thuốc hơn 17 câu, thua 0 |

**Phải ghi trên slide:** drug-v2 là **bộ dev**; điểm là kết hợp giữa người duyệt, gợi ý của AI đã được người xác nhận (đợt đầu) và 83 thẻ do Claude chấm. Không gọi là chấm độc lập. Các hàng đo trên **những phiên bản code khác nhau**, không cộng dồn được.

### 3.3. Ví dụ trước và sau (chạy 1/12)

| Câu | Luồng thường | Mục thuốc |
|---|---|---|
| `thuốc đau đầu cho bà bầu` | **Từ chối, 0 kết quả** | 10 thuốc theo công dụng; 4 thuốc bị cảnh báo (Effer Paralmax, Mefenamic acid, Aspirin pH8, Aspegic) |
| `thuốc cao huyết áp cho bà bầu` | **6 thuốc huyết áp, không có cảnh báo nào** | 10 thuốc; 7 bị cảnh báo. **Còn 3 thuốc chưa bị cảnh báo:** Aucardil, Natrixam, Indapamid |

Hàng thứ hai cho thấy cả tiến bộ lẫn phần còn thiếu. **Không bị cảnh báo không có nghĩa là an toàn.**

---

## 4. Case hệ thống chưa vá

### 4.1. Rủi ro an toàn (xử lý trước tiên)

| Mức | Case | Hiện tượng | Nguyên nhân | Cách vá |
|---|---|---|---|---|
| 🔴 | `thuốc hạ sốt cho trẻ em`, `thuốc đau đầu cho bà bầu`, `thuốc đau đầu` | **Pamisol** hiện như thuốc hạ sốt, giảm đau, không cảnh báo. Pamidronat là thuốc nhóm bisphosphonat, không phải thuốc hạ sốt | **Đã kiểm tra dữ liệu:** hoạt chất đã được admin sửa thành `pamidronat`, nhưng loại hàng vẫn là "Thuốc hạ sốt giảm đau" và 3 cạnh công dụng do AI gắn (chưa duyệt) vẫn còn | Sửa loại hàng và công dụng trong `/admin`, release, rồi chạy lại 3 câu |
| 🔴 | Câu thuốc có đối tượng gõ ở **trang chính** | Liệt kê thuốc huyết áp cho bà bầu, không cảnh báo | Cảnh báo chỉ có ở mục thuốc | Chuyển câu "thuốc + đối tượng" sang mục thuốc |
| 🟠 | `thuốc hạ sốt cho trẻ em` | Paracetamol 500 mg vào danh sách, không cảnh báo | Bảng cảnh báo không xét liều và tuổi | Thêm hàm lượng và độ tuổi; dược sĩ duyệt |
| 🟠 | `thuốc đau khớp cho người già` | Diclofenac, Mobic hiện, không cảnh báo | Bảng chưa có nhóm người già | Thêm nhóm người già, có nguồn, dược sĩ duyệt |
| 🟠 | `thuốc đau dạ dày` | Có Atropin sulfat, Tinidaz trong nhóm khớp | Nhãn công dụng sai hoặc quá rộng (rà nhãn 29/11) | Rà và sửa nhãn |

### 4.2. Lỗi tìm kiếm

| Query | Hiện tượng (chạy 1/12) | Nguyên nhân |
|---|---|---|
| `hàng thương hiệu Mobil` | 0 kết quả (trong khi `sản phẩm của hãng Mobil` ra đủ 3) | Nhận đúng quan hệ hãng nhưng không còn đích; chưa tìm nguyên nhân sâu |
| `phụ tùng lắp cho Shimano Deore XT` | 1 sản phẩm (câu `phụ kiện dùng cho …` ra 3) | Bị hiểu là quan hệ hãng thay vì xe tương thích |
| `hãng sản xuất Asus TUF Gaming A16 còn bán gì` | Vẫn hiện chính A16 | Chỉ chữ "khác" được hiểu là loại trừ |
| `sản phẩm có công dụng hạ huyết áp` | Không đi qua cạnh công dụng; lẫn thuốc nhỏ mắt Alphagan P | Trong graph-v1, cách hỏi này không đi qua quan hệ công dụng, còn "thuốc trị …" thì phần lớn có |
| `dụng cụ điện và dụng cụ cầm tay` | Lẫn máy đo điện tim cầm tay, đồ tập tay | Chữ "cầm tay" khớp nhiều loại hàng |
| `siro ho` | Lẫn ghế Sihoo | Chưa xác định |
| `máy phân tích khí máu` | Máy huyết học xếp trên Roche Cobas b221 | Chưa xác định |
| `dù lượn` | Toàn sản phẩm không liên quan, không từ chối | Chưa xác định; không thấy sản phẩm dù lượn trong kết quả |
| Mục thuốc: `thuốc đông y dạng siro`, `thuốc bột pha hỗn dịch uống` | Không có thẻ khớp; câu bột pha uống lẫn bột tiêm Megion | Dạng bào chế viết bằng chữ chưa thành bộ lọc |
| Mục thuốc: `thuốc táo bón` | Không có thẻ khớp; "Gần giống" lẫn thuốc nhỏ mắt | Không đi qua cạnh công dụng |
| Mục thuốc: `thuốc mất ngủ` | Khớp Lexapro (thuốc chống trầm cảm) và thuốc hoạt huyết | Dữ liệu công dụng (đã ghi nhận 29/11) |
| `Bỉm Bobby siêu mỏng L xuất xứ ở đâu` | Trả **Nhật Bản** | Cạnh bị 2 model chấm sai (đề xuất Việt Nam, **chưa kiểm chứng**) |

---

## 5. Case khó (khó về bản chất, không chỉ là lỗi)

| Case khó | Ví dụ | Vì sao khó | Hệ thống đang làm gì |
|---|---|---|---|
| Chứng minh **không có** một chất | `thuốc ho không chứa codein` | Dữ liệu thiếu không chứng minh được là không chứa | Chỉ nói "không thấy ghi"; loại thuốc chưa có thành phần |
| Phủ định theo **nhóm chất** | `thuốc không chứa kháng sinh` | Cần từ điển nhóm dược lý đầy đủ | Từ chối trả lời |
| **Xuất xứ** hay quốc tịch thương hiệu | Hãng Nhật, sản xuất ở Việt Nam | Trang bán hàng hay ghi lẫn | Lỗi phổ biến nhất khi model chấm cạnh |
| Tên nước trùng từ thường | `nước hoa Pháp`, `hàng Nhật Bản` | Tên nước có thể chỉ kiểu hàng, không chỉ xuất xứ | Chỉ coi là xuất xứ khi có chữ chỉ xuất xứ; `hàng Nhật Bản` vẫn tìm theo nội dung |
| Nơi có quá nhiều sản phẩm | `sản phẩm xuất xứ từ Nhật Bản` (83 sản phẩm) | 10 ảnh không hiện hết | Hiện 5 sản phẩm |
| Câu rộng | `phụ kiện xe đạp`; bộ nhóm hàng của showcase | Nhiều đáp án đúng, 10 ảnh trùng sản phẩm | Recall theo sản phẩm của nhóm này chỉ 0,35 |
| Quan hệ có giới hạn nhóm hàng | `cùng xuất xứ với X` | Người dùng muốn mọi thứ hay chỉ cùng loại? | Chỉ giữ cùng nhóm hàng lớn (thiết kế) |
| Câu có đối tượng | trẻ em, bà bầu, người già | An toàn phụ thuộc liều, tuổi, tam cá nguyệt, bệnh nền | Cảnh báo theo hoạt chất, không xét các yếu tố này |

---

## 6. Hạn chế

**Dữ liệu**
- **0/695 cạnh xuất xứ được người duyệt**; cạnh công dụng, xe tương thích cũng chưa được duyệt (hoạt chất 0,1%). Riêng cạnh hãng đã duyệt 99%.
- Cạnh còn thiếu, ví dụ "Gạch Tuynel Bình Định" không có xuất xứ. Nhiều giá trị chỉ gắn với 1 sản phẩm.
- Bảng cảnh báo thuốc gồm 22 luật do AI soạn từ nguồn công khai, **chưa được dược sĩ duyệt**; không xét liều, tuổi, tam cá nguyệt; không có nhóm người già.

**Hiểu câu**
- Hiểu tiếng Việt bằng **luật**: đổi cách nói có thể mất quan hệ (mục 4.2). Thêm luật mới có thể làm hỏng luật cũ.
- Phụ thuộc nhãn do AI gắn.

**Đánh giá**
- Chưa có câu hỏi thật của người dùng.
- Holdout nhỏ (40 câu), không đo xuất xứ; các bộ còn lại là dev hoặc chọn theo điểm mạnh.
- Phần lớn đáp án quan hệ lấy từ chính đồ thị.

**Vận hành**
- API và model chạy trên laptop; tắt máy thì ngừng.
- Đo ngày 1/12: truy vấn gom nhóm "lạnh" trên Qdrant mất 515 ms ở server, khi đã nóng khoảng 80 ms (nguyên nhân dữ liệu nằm trên đĩa là suy luận).

**Phạm vi:** hệ thống tìm kiếm sản phẩm, **không phải tư vấn y tế**.

---

## 7. Hướng cải thiện

| Giai đoạn | Việc | Đo bằng | Đạt khi |
|---|---|---|---|
| **Ngay** | Sửa Pamisol; chuyển câu "thuốc + đối tượng" sang mục thuốc | Chạy lại các câu ở 4.1 | Không còn thuốc sai công dụng đã biết; trang chính không liệt kê thuốc cho đối tượng nhạy cảm mà thiếu cảnh báo |
| **Ngắn hạn** | Người duyệt cạnh xuất xứ, công dụng, hoạt chất, ưu tiên cạnh bị model gọi sai | Tỉ lệ đúng trên mẫu ngẫu nhiên, kèm khoảng tin cậy | Công bố được số do người chấm |
| | Vá cách hỏi: "hàng thương hiệu", "phụ tùng lắp cho", "còn bán gì", "có công dụng" | graph-v1 + kiểm tra hồi quy | Các cách hỏi đi đúng quan hệ, không câu cũ nào đổi ngoài ý muốn |
| | Hiểu dạng bào chế trong câu thành bộ lọc | drug-v2 nhóm dạng bào chế | Precision tăng, không giảm nhóm khác |
| | Hiện nhiều sản phẩm hơn cho câu rộng và câu theo nước | Recall@10 theo sản phẩm | Recall tăng, Precision không giảm |
| **Trung hạn** | Từ điển chuẩn cho hoạt chất, bệnh, địa danh (gộp cách viết, thứ bậc tỉnh – làng nghề, tách xuất xứ với quốc tịch thương hiệu) | Tỉ lệ giá trị chỉ có 1 sản phẩm; Recall quan hệ | |
| | Nhóm dược lý (ATC) để hỗ trợ "không chứa <nhóm chất>" và kiểm tra công dụng | Bộ câu phủ định theo nhóm, có dược sĩ chấm | Không để lọt chất bị loại |
| | Dược sĩ duyệt bảng cảnh báo; thêm liều, tuổi, người già | | |
| | Thu câu hỏi thật (ẩn danh), dựng holdout mới đo cả xuất xứ, có người chấm độc lập | | |
| | Đưa API lên máy chủ gần Qdrant; giữ Qdrant "nóng" | p50/p95 đo trên trình duyệt | |

---

## 8. Trước và trong khi demo

**Không demo:** câu thuốc cho trẻ em hoặc đau đầu (khi chưa sửa Pamisol) · câu thuốc có đối tượng ở **trang chính** · `thuốc mất ngủ`, `thuốc táo bón`, `thuốc đau dạ dày` · các câu ở bảng 4.2 (trừ khi cố ý trình bày hạn chế).

Slide có thể trình bày ví dụ ở 3.3 bằng bảng thay vì chạy trực tiếp.

**Câu chốt cho slide hạn chế:**
> "Hệ thống làm tốt khi câu hỏi đi đúng một quan hệ trong đồ thị. Hai việc quan trọng tiếp theo là để người có chuyên môn duyệt đồ thị, nhất là phần thuốc, và đo trên câu hỏi thật."

---

## 9. Gợi ý bố cục slide

| Slide | Nội dung | Lấy từ |
|---|---|---|
| 1 | Bài toán: tìm sản phẩm theo xuất xứ và quan hệ | |
| 2 | Kiến trúc: câu hỏi → nhận diện → đi trên đồ thị → xếp hạng → giải thích | |
| 3–4 | Demo | Mục 2 |
| 5 | Kết quả | Mục 1 |
| 6 | Luồng tìm thuốc | 3.1 |
| 7 | Luồng thuốc đã cải tiến thế nào | 3.2, rút còn 4 mốc |
| 8 | Trước và sau, kèm phần còn thiếu | 3.3 |
| 9 | Case khó | Mục 5, chọn 4 |
| 10 | Lỗi chưa vá và hạn chế | Mục 4 và 6 |
| 11 | Hướng phát triển | Mục 7 |
