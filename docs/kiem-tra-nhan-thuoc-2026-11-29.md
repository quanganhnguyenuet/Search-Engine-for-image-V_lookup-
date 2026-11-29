# Kiểm tra nhãn thuốc: 29/11

## Cách làm

- Rà **cả 318 sản phẩm thuốc**: so nhãn (nhóm, dạng, hoạt chất, công dụng) với chữ trên hộp và trang nguồn
  (đọc đoạn đầu của 2 ảnh mỗi sản phẩm, tra toàn văn với các ca nghi ngờ), cộng kiến thức dược của Claude.
- **Không phải ý kiến dược sĩ.** Danh sách dưới đây là các lỗi rõ nhất, không phải mọi lỗi.
- Đo thêm mức phủ của Wikidata và thử dùng mã ATC để tự phát hiện lỗi (mục 4).

## 1. Sai hoàn toàn hoặc nguy hiểm (sửa trong /admin trước demo)

| Sản phẩm | Hệ thống đang ghi | Thực tế | Nguồn lỗi |
|---|---|---|---|
| **Pamisol** | Paracetamol; hạ sốt, giảm đau | Pamidronat 90 mg/10 ml, truyền tĩnh mạch cho tăng canxi máu, bệnh xương do ung thư ([NPS](https://www.nps.org.au/medicine-finder/pamisol-concentrate-for-infusion)) | AI đoán từ tên, nguồn chỉ có tên |
| **Bitolysis 1,5%** | Xịt mũi, viêm mũi dị ứng | Dịch lọc màng bụng (hộp 2.000 ml) | Trang nguồn chứa mô tả sản phẩm khác |
| **Glycos** | Nhóm "tiểu đường"; nhóm thuốc uống | Glucose truyền, trị **hạ** đường huyết | Quy tắc gộp của code (mục 2) |
| **Prednilone eye drop** | Dạng "hỗn dịch uống" → bộ lọc "Siro, dung dịch uống" | Thuốc nhỏ mắt | AI ghi sai dạng |
| **Tố Nữ Nhất Nhất** | Hoạt chất **estrogen** | Thảo dược "hỗ trợ cơ thể sản sinh estrogen", không chứa estrogen | AI hiểu sai câu quảng cáo |
| **Đậu mèo** | Dược liệu "hút nọc độc rắn, tẩy giun, tráng dương" | Cây có độc; trị rắn cắn bằng cây là nguy hiểm | Nhãn người duyệt theo bài báo |
| **San hô (vị thuốc)** | Đông dược | Trang nguồn nói về san hô bể cá | Thực thể không phải thuốc |
| **Atropin sulfat** | Một sản phẩm vừa tiêm, vừa trị cận thị, dạ dày, hen | Gộp nhầm thuốc tiêm với thuốc nhỏ mắt atropin 0,05% | Gộp thực thể |

## 2. Lỗi do code, không do AI gắn nhãn

> **Đã sửa chiều 29/11** (trừ dòng "co thắt phế quản", giữ nguyên vì không sai rõ ràng). Chi tiết số đo ở
> [README của drug-v2](../eval/drug-v2/README.md).
>
> **Đính chính:** bản đầu của mục này ghi 8/10 thẻ "khớp mà sai công dụng" là do code. Số đúng là **6/10**.
> Atropin và Tinidaz vào nhóm "dạ dày" vì trang nguồn ghi "viêm loét dạ dày", còn Lexapro vì chính mô hình
> ghi "mất ngủ". Ba thẻ này (và Hoạt huyết thông mạch Đại Bắc) là lỗi dữ liệu, **vẫn còn**.
>
> **Pamisol giờ lộ rõ hơn:** sau khi sửa, câu "thuốc đau đầu" còn ít đích hơn nên Pamisol (ghi nhầm là
> paracetamol) được hiện ở nhóm khớp. Phải sửa trong /admin trước demo.
>
> Nguyên nhân của Miracel khác với mô tả bên dưới: bước **nạp đồ thị** rút "ung thư dạ dày" thành "dạ dày".

**Quy tắc gộp công dụng** (`PURPOSE_RULES` trong `enrichment.py`) đưa thuốc vào nhóm sai nghĩa:

| Quy tắc | Hậu quả |
|---|---|
| "giảm đau" → "giảm đau **hạ sốt**" | Thuốc mê Alfentanil, OxyContin (opioid), Salonpas, kem ủ tê, Lidocain tiêm, Triamcinolone, Spasdipyrin, Difflam thành thuốc hạ sốt |
| "hạ đường huyết", "bệnh thận do đái tháo đường" → "tiểu đường" | Glycos và SaVi Telmisartan (huyết áp) thành thuốc tiểu đường |
| "lo âu", "động kinh", "trầm cảm" → "an thần" | Lexapro, Efexor, Harotin, Gabapentin, Clonazepam, Phenobarbital hiện cho câu **mất ngủ** |
| "nhiễm khuẩn", "nhiễm trùng" → "kháng sinh" | Povidone iod (sát khuẩn) thành kháng sinh |
| "co thắt phế quản" → "hen suyễn" | Atropin thành thuốc hen |

**Khớp câu hỏi theo bệnh** (`condition.py`): "dạ dày" khớp cả nhãn "**ung thư** dạ dày", nên thuốc hóa trị
Miracel hiện cho "trào ngược dạ dày" và "cùng bệnh với Famotidin".

Theo điểm drug-v2, **6/10 thẻ "khớp" mà sai công dụng** đến từ lỗi code (Triamcinolone, Telmisartan, Glycos,
Povidone, Miracel ×2).

## 3. Gộp nhầm ảnh hoặc trang nguồn

| Sản phẩm | Nội dung lạc vào |
|---|---|
| Spasdipyrin Mars | Cadimarin (gan), Maloxid P gel |
| Meyerzadin 4 | Meyerbastin (ebastin, dị ứng) |
| Moxilen 250mg | Nefolin (giảm đau) |
| Rabesta-20 | Trang Erecfil (rối loạn cương) |
| Tranxene | Ảnh Abilify, Geodon; trang không phải y khoa |
| Spiramycin 0,75MIU | Eftimoxin (moxifloxacin) |
| Evacef | Cefotaxim tiêm |
| Deworm | Mebendazol lẫn triclabendazol |
| Hoạt huyết dưỡng não DMC | Aspamic (chất tạo ngọt) |
| Hydrocortisonum | Viên Valgesic, kem Enoti, thuốc tiêm gộp chung |
| Tamifine 10mg | Một trang nói về Nufotin (fluoxetin) |
| Ziprasidon, Lidocain | Ảnh **ống mô phỏng dùng cho đào tạo**, không phải thuốc thật |

**Cần bạn xem phân loại:** Hoạt huyết thông mạch Đại Bắc và Thận khí hoàn (đang ở mục Thuốc, nguồn ghi kiểu
TPCN); Levochem (trang của Chemvet, có thể là thuốc thú y). Nguồn quá ít để tin: Sunny Nazal, Synmeton,
Fucavina.

**Đã rõ, không phải lỗi:** Bidisamin 250 (hộp ghi "Thực phẩm bảo vệ sức khỏe", đúng là TPCN); Magnesium B6 và
Berberin (hộp Bidiphar là thuốc, chỉ lẫn ảnh lọ của Mỹ).

## 4. Wikidata phủ được bao nhiêu

Ghép tên hoạt chất trong kho với mục Wikidata theo tên tiếng Anh (cách ghép còn đơn giản):

| | Số lượng |
|---|---|
| Hoạt chất khác nhau trên thuốc người dùng | 309 |
| Khớp được mục thuốc trên Wikidata | 189 (61 %) |
| Có mã ATC (phân loại của WHO) | 183 |
| Có "bệnh được điều trị" (P2175) | 152, trong đó 146 có tên tiếng Việt |
| Thuốc có mã ATC qua ít nhất một hoạt chất | 221/317 (70 %) |

- Chưa khớp chủ yếu là dược liệu, thực phẩm chức năng và vài cách viết (Colchicin, Ceftriaxona, Cinarizin):
  ghép tốt hơn sẽ tăng thêm, nhưng đông dược và TPCN gần như không có trên Wikidata.
- Wikidata **không có tên biệt dược Việt Nam**: phải đi từ hộp thuốc ra hoạt chất, rồi mới tra Wikidata.

**Dùng ATC làm bộ kiểm tra tự động:** so 142 cạnh công dụng có thể đối chiếu, 14 cạnh mâu thuẫn với ATC.
Trong đó có 6/10 thẻ sai công dụng của drug-v2 (Atropin, Tinidaz, Triamcinolone, Telmisartan, Glycos, Lexapro).
Có vài báo nhầm (Becolugel, Rabeact) do chưa khớp đủ hoạt chất.

## 5. Đề xuất

1. **Sửa code** (mục 2): bỏ các quy tắc gộp sai nghĩa; "dạ dày" không khớp nhãn có "ung thư". Đo lại drug-v2
   (điểm dev) và chạy hồi quy.
2. **Sửa dữ liệu** mục 1 trong /admin, rồi áp dụng thay đổi.
3. **ATC từ Wikidata làm lớp chặn:** cạnh công dụng mâu thuẫn ATC không được tính là "khớp"; trang chi tiết
   hiện mã ATC kèm nguồn "WHO ATC qua Wikidata". Chạy lúc nạp API, lưu sẵn kết quả, không gọi mạng khi tìm.
4. **Sau 1/12:** gắn nhãn lại bằng mô hình mạnh hơn với luật "chỉ ghi điều có trong nguồn, kèm trích dẫn, không
   có thì để trống"; đông dược và TPCN chỉ ghi "theo trang bán hàng"; người có chuyên môn duyệt mẫu.
