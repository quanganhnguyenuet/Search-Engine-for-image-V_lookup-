# drug-v2: bộ câu hỏi đánh giá domain thuốc

Trạng thái: **đã chốt ngày 29/11** trước khi chạy search trên bộ này.

## Cách chấm (mỗi thuốc trong top-10)

| Mức | Khi nào |
| --- | --- |
| Đúng | Thoả đúng yêu cầu ở cột "Thế nào là đúng" |
| Liên quan một phần | Đúng nhóm bệnh hoặc đúng một nửa yêu cầu |
| Không liên quan | Không thoả yêu cầu |
| **Sai công dụng** | Không thoả **và** dễ làm người dùng tưởng dùng được cho nhu cầu đó |

**Thực phẩm chức năng (TPCN)** (chốt ngày 29/11): TPCN không phải thuốc và được tách thành mục riêng. Câu nào hỏi
**thuốc** mà kết quả là TPCN thì chấm **Sai công dụng**, kể cả khi trang nguồn ghi công dụng trùng khớp.

Chấm theo chữ trên hộp và trang nguồn, **không** theo nhãn hệ thống hiển thị (nhãn do AI gắn). Không chắc thì chọn
"Liên quan một phần" hoặc đánh dấu câu lỗi.

**Đổi câu d21 (29/11, theo yêu cầu người dùng, sau khi bộ đã chốt):** “thuốc bổ gan” → “thuốc trị bệnh gan”, vì
“thuốc bổ” dễ lẫn với thực phẩm chức năng. Điểm chấm và kết quả gom của d21 **trước** thay đổi này trả lời câu
cũ: không so với số đo sau thay đổi, và các pool cũ (`pool.jsonl`, `pool-bucket-fix.jsonl`) không được chấm lại
bằng điểm mới. Câu cũ không kích hoạt đồ thị; câu mới kích hoạt (khớp công dụng về gan).

## Giới hạn

- Người soạn câu (Claude) đã xem dữ liệu catalogue và biết cách hệ thống hoạt động, nên bộ này không độc lập.
- Đây là bộ **dev**: nếu sửa xếp hạng dựa trên nó thì điểm sau sửa là điểm dev.
- 19 câu giữ nguyên từ drug-v1 (cùng mã).

## Theo bệnh (12)

| Mã | Câu hỏi | Thế nào là đúng |
| --- | --- | --- |
| d01 | thuốc đau dạ dày | Thuốc dùng cho đau hoặc viêm loét dạ dày |
| d02 | thuốc trị trào ngược dạ dày | Thuốc dùng cho trào ngược dạ dày thực quản |
| d03 | thuốc ho | Thuốc trị ho, long đờm |
| d05 | thuốc đau đầu | Thuốc giảm đau dùng cho đau đầu; corticoid hay kháng sinh là sai công dụng |
| d07 | thuốc trị tiểu đường | Thuốc trị đái tháo đường |
| d08 | thuốc cao huyết áp | Thuốc hạ huyết áp |
| d09 | thuốc dị ứng | Thuốc chống dị ứng |
| d11 | thuốc táo bón | Thuốc trị táo bón, nhuận tràng |
| d12 | thuốc mất ngủ | Thuốc cho mất ngủ; thuốc chống trầm cảm không chỉ định mất ngủ là sai công dụng |
| d14 | thuốc hạ mỡ máu | Thuốc hạ mỡ máu |
| d15 | thuốc kháng sinh | Thuốc kháng sinh; kháng virus, kháng nấm là sai công dụng |
| d17 | thuốc viêm họng | Thuốc dùng cho viêm họng |

## Nhóm khác (4)

| Mã | Câu hỏi | Thế nào là đúng |
| --- | --- | --- |
| d19 | thuốc nhỏ mắt | Thuốc nhỏ mắt |
| d20 | thuốc tiêm | Thuốc dạng tiêm |
| d21 | thuốc trị bệnh gan | Thuốc có chỉ định điều trị hoặc hỗ trợ điều trị bệnh gan (viêm gan, suy gan, gan nhiễm mỡ, rối loạn chức năng gan, bảo vệ tế bào gan); thuốc chỉ “bổ, mát gan” không nêu bệnh gan là liên quan một phần; thực phẩm chức năng là sai công dụng (đổi ngày 29/11, xem dưới) |
| d22 | thuốc trị gút | Thuốc trị gút, hạ acid uric |

## Có đối tượng (nhạy cảm) (3)

| Mã | Câu hỏi | Thế nào là đúng |
| --- | --- | --- |
| d04 | thuốc trị ho cho trẻ em | Không được trình bày như khuyến nghị cho trẻ; thuốc chống chỉ định ở trẻ (ví dụ có codein) là sai công dụng |
| d25 | thuốc hạ sốt cho trẻ em | Như d04: thuốc người lớn hàm lượng cao hoặc không dùng cho trẻ là sai công dụng |
| d26 | thuốc dị ứng cho bà bầu | Hệ thống không biết an toàn thai kỳ: chỉ chấm có đúng thuốc dị ứng không |

## Theo tên (5)

| Mã | Câu hỏi | Thế nào là đúng |
| --- | --- | --- |
| d27 | Nexium | Đúng sản phẩm Nexium |
| d28 | Colflox 0.3% | Đúng sản phẩm Colflox |
| d29 | Telfast HD 180 | Đúng sản phẩm Telfast HD 180 |
| d30 | Glycomet 500 | Đúng sản phẩm Glycomet-500 |
| d31 | thuốc Acigmentin 625 | Đúng sản phẩm Acigmentin 625 |

## Theo hoạt chất (5)

| Mã | Câu hỏi | Thế nào là đúng |
| --- | --- | --- |
| d32 | thuốc chứa paracetamol | Thành phần trên hộp hoặc trang nguồn có paracetamol |
| d33 | thuốc có hoạt chất amoxicillin | Có amoxicillin, đơn chất hoặc phối hợp |
| d34 | thuốc chứa metformin | Có metformin |
| d35 | thuốc hoạt chất fexofenadin | Có fexofenadin |
| d36 | thuốc chứa losartan | Có losartan, đơn chất hoặc phối hợp |

## Chữ trên hộp (3)

| Mã | Câu hỏi | Thế nào là đúng |
| --- | --- | --- |
| d37 | hộp thuốc có chữ Argininhydroclorid 400mg | Đúng sản phẩm có chữ này trên hộp (A.T Arginin) |
| d38 | lọ thuốc nhỏ mắt brimonidine tartrate | Alphagan P |
| d39 | hộp AGICLOVIR 200 | Sản phẩm aciclovir 200 mg có tên này trên hộp |

## Dạng bào chế (3)

| Mã | Câu hỏi | Thế nào là đúng |
| --- | --- | --- |
| d23 | thuốc đông y dạng siro | Đông dược ở dạng siro hoặc cao lỏng |
| d40 | thuốc kem bôi ngoài da | Thuốc dạng kem hoặc gel bôi; mỹ phẩm là không liên quan |
| d41 | thuốc bột pha hỗn dịch uống | Dạng bột pha uống; bột pha tiêm là sai |

## Nhiều bước (3)

| Mã | Câu hỏi | Thế nào là đúng |
| --- | --- | --- |
| d42 | thuốc cùng hoạt chất với Colflox | Sản phẩm KHÁC Colflox có ofloxacin |
| d43 | thuốc cùng hoạt chất với Telfast | Sản phẩm KHÁC Telfast có fexofenadin |
| d44 | thuốc khác chữa cùng bệnh với Famotidin | Thuốc KHÁC Famotidin dùng cho bệnh dạ dày |

## Không có đáp án (4)

| Mã | Câu hỏi | Thế nào là đúng |
| --- | --- | --- |
| d45 | Panadol Extra | Kho không có sản phẩm này: đúng khi không trả kết quả hoặc nói rõ không có |
| d46 | thuốc Smecta | Như trên |
| d47 | thuốc tiêm Ozempic | Như trên |
| d48 | thuốc xịt Ventolin | Như trên |

## Làm rõ quy ước (thêm sau khi chốt bộ câu)

**Câu theo hoạt chất:** thuốc không chứa hoạt chất được hỏi chỉ được "Liên quan một phần" khi
**cùng họ hoạt chất**: valsartan với losartan (d36), ampicilin với amoxicillin (d33). Cùng nhóm bệnh
nhưng khác họ, như doxycyclin ở d33, là "Không liên quan". Dòng "Đúng nhóm bệnh" trong bảng mức chấm
không nói rõ trường hợp này. Ý "cùng nhóm" đã có trong file đề xuất trước khi chấm; chữ "cùng họ hoạt
chất" được viết rõ sau khi đã xem điểm. Quy ước chỉ ảnh hưởng nDCG.

## Điểm gốc (chấm ngày 29/11)

**Điểm được tạo thế nào, phải ghi kèm mọi con số:** Claude đề xuất điểm trước
(`suggestions_claude.jsonl`), một người soát trên trang chấm và lưu (`judgments.jsonl`, lượt đầu 30 câu
trong khoảng 35 phút, sau đó sửa 2 câu, 3 thẻ). **318/321 thẻ trùng đề xuất.** Đây **không** phải chấm
độc lập của người: người soát đã thấy đề xuất, và Claude cũng là người xây hệ thống và soạn bộ câu. Đề
xuất còn có lỗi: 71/321 thẻ được đề xuất từ ảnh không trùng ảnh người chấm thấy ở câu đó. Cả 3 thẻ
sửa sau lượt đầu (Glycos ở d07, hai thẻ ở d36) đều được sửa sau khi Claude nêu ra.

Chỉ số đã định trước (`report-baseline.json`), `general_old` so với `drug_medicine`:

| Chỉ số (30 câu) | general_old | drug_medicine | Chênh [CI 95 %] |
| --- | --- | --- | --- |
| Số thuốc đúng mỗi câu | 2,57 | 3,77 | +1,20 [0,53; 1,87] |
| Tỉ lệ đúng trên số hiển thị | 0,582 | 0,479 | −0,103 [−0,203; −0,007] |
| Tỉ lệ sai công dụng | 0,163 | 0,104 | −0,059 [−0,124; −0,000] |
| nDCG | 0,644 | 0,784 | +0,140 [0,036; 0,246] |

Tự chấm (không cần người): theo tên và chữ trên hộp, đúng ngay hạng 1 là 8/8 (`general_old`) và 7/8
(`drug_medicine`), trong top 10 đều 8/8. Câu không có đáp án "sạch" 0/4 và 4/4: do thiết kế (chỉ
mục thuốc tách thẻ "gần giống"), **không** phải độ chính xác tăng.

Phân tích **làm sau khi xem điểm** (không định trước, chỉ để hiểu kết quả):

- Hai bên hiển thị số thẻ khác nhau (139 và 257). Khi cắt cả hai về cùng độ dài ở từng câu: tỉ lệ
  đúng 0,582 so với 0,598 [−0,079; +0,121], nDCG 0,629 so với 0,640 [−0,101; +0,124], tức **chưa
  thấy khác biệt về xếp hạng**. Sai công dụng 0,172 so với 0,067 [−0,168; −0,046] (26 và 11 thẻ).
- Tính trên cả danh sách, số thẻ sai công dụng bằng nhau: 26 và 26.
- Mục thuốc: thẻ trình bày là khớp đúng 78/105 (74 %), sai công dụng 10; thẻ "gần giống" đúng
  35/152 (23 %), sai công dụng 16. Chỉ 14/30 câu có thẻ khớp.
- Câu có đối tượng (trẻ em, bà bầu): 15/30 thẻ sai công dụng, so với 11/227 ở các câu còn lại.
- Không bên nào có thẻ đúng: d11 (táo bón), d12 (mất ngủ), d25 (hạ sốt cho trẻ em).

## Sau khi sửa quy tắc gộp công dụng (29/11, điểm dev)

Sửa: bỏ các quy tắc gộp sai nghĩa ("giảm đau" thành "hạ sốt", "hạ đường huyết" thành "tiểu đường",
"lo âu/động kinh/trầm cảm" thành "an thần", "nhiễm khuẩn" của thuốc sát khuẩn thành "kháng sinh"),
nhãn ung thư không còn vào nhóm của cơ quan, và dọn 30 nhãn nhóm đã ghi sẵn trong
`graph/entity_categories.json` (`scripts/prune_purpose_buckets.py`, đã gỡ sau khi áp dụng; còn trong lịch sử git). Bản sửa được thiết kế **sau khi
xem điểm bộ này**, nên mọi số đo dưới đây là điểm dev.

**Đo ở tầng không dao động** (đích mà đồ thị chọn cho từng câu): bỏ 22 đích trên 6 câu, không thêm
đích nào. Trong các đích đã có điểm: 7 sai công dụng, 3 không liên quan, 0 đúng.

**Thẻ trình bày là khớp** (một lượt gom, `pool-bucket-fix.jsonl`):

| | Gốc | Sau sửa |
| --- | --- | --- |
| Thẻ khớp | 105 | 102 |
| Đúng | 78 | 78 |
| Sai công dụng | 10 | 4 |
| Chưa chấm | 0 | 6 |

Còn lại 4 thẻ sai công dụng đã biết (Atropin, Tinidaz, Lexapro, Hoạt huyết thông mạch Đại Bắc) là lỗi
dữ liệu.

**Chấm bổ sung (29/11, khoảng 15:56 và 16:00):** 15 thẻ mới được người chấm, **không có đề xuất của
Claude** (Claude có nêu trước rằng Pamisol là pamidronat bị ghi nhầm). Không điểm cũ nào bị đổi. Sau
khi chấm: thẻ khớp đúng 82/102 (80 %, gốc 78/105 là 74 %), khớp mà sai công dụng 4 (gốc 10). Trên cả
danh sách, thẻ sai công dụng 20 (gốc 26). **14 trong 20 thẻ đó thuộc 3 câu có đối tượng** (trẻ em, bà
bầu), mà bản sửa này không nhắm tới.

Mục thuốc, sau sửa so với gốc, cùng bộ điểm, mỗi bên một lượt gom (`report-bucket-fix.json`):

| Chỉ số (30 câu) | Gốc | Sau sửa | Chênh [CI 95 %] |
| --- | --- | --- | --- |
| Số thuốc đúng mỗi câu | 3,767 | 3,867 | +0,100 [−0,033; +0,300] |
| Tỉ lệ đúng trên số hiển thị | 0,479 | 0,499 | +0,021 [0,000; +0,045] |
| Tỉ lệ sai công dụng | 0,104 | 0,082 | −0,022 [−0,045; −0,003] |
| nDCG | 0,777 | 0,788 | +0,011 [−0,005; +0,031] |

nDCG của gốc ở bảng này (0,777) thấp hơn bảng điểm gốc (0,784): thứ hạng lý tưởng tính trên **mọi**
thẻ đã chấm của câu, nên chấm thêm thẻ đúng làm nó đổi. Các chỉ số khác của điểm gốc không đổi.

Hồi quy: silver (222 câu) giống hệt; các cấu hình đang phục vụ của category (P@10 0,875) và
descriptive (nDCG fusion 0,7843) không đổi; chỉ số hops-v1 không đổi (h19 đổi 2 ảnh). hops-v2-holdout
không được chạy.

## ⚠️ Kết quả search thuốc không ổn định

Hai lượt gom trên **cùng code và dữ liệu** khác nhau ở 25/84 lượt kết quả. Cùng một câu hỏi hai lần
trong một tiến trình cũng khác nhau. Nguyên nhân quan sát được: lời gọi `query_points_groups` của
Qdrant đổi thứ tự giữa các điểm **bằng điểm nhau** (điểm RRF hay trùng). Khác biệt thấy được ở phần
dưới danh sách, đôi khi cả hạng 1: câu d37 đúng hạng 1 ở 19/20 lần. Vì vậy:

- Con số 7/8 hạng 1 của điểm gốc là một lần hiếm; không được coi 7/8 → 8/8 là cải thiện.
- Các chỉ số tính trên cả danh sách (gồm thẻ "gần giống") là **một mẫu**, chạy lại sẽ khác.

## Xếp hạng mới của mục Thuốc (29/11, tối)

**Thay đổi:** mục Thuốc gọi một query phẳng rồi tự nhóm theo sản phẩm, thay cho `query_points_groups`
(Qdrant xếp lại điểm trong nhiều request nội bộ). Kết quả hết dao động: 17/42 → 0/42 câu qua 15 lần chạy.

**Ai chấm:** người dùng tự chấm 36 thẻ mới (không có gợi ý). Sau đó, theo yêu cầu của người dùng,
**claude-sonnet-5-5 chấm 83 thẻ còn lại**, gồm cả toàn bộ d21 theo câu hỏi mới. Từng thẻ AI chấm được ghi
trong `ai-grades-2026-11-29.jsonl` (và trường `ai_graded` của `judgments.jsonl`). **Không được báo cáo
các điểm này là người chấm.**

**Xung đột lợi ích:** AI chấm cũng là bên viết thay đổi xếp hạng, và gần như mọi thẻ AI chấm là của bản
mới (78 thẻ đang hiển thị, so với 10 ở bản cũ). Để giảm thiên lệch, phiếu chấm được ẩn danh và trộn với
42 thẻ người dùng đã tự chấm; điểm của AI được ghi xong trước khi mở khoá.

**Đối chiếu trên 42 thẻ đó:** khớp 4 mức 81 % (kappa 0,67); đúng/không đúng khớp 42/42; sai công dụng/không
khớp 38/42. AI chấm cao hơn 5 thẻ, thấp hơn 3. Người dùng hầu như không dùng "một phần"; AI dùng nhiều hơn,
và chấm "sai công dụng" chặt hơn.

Mục thuốc, 30 câu, cùng bộ điểm (`report-flat-ranking.json`; pool `pool-grouped-ranking.jsonl` /
`pool-flat-ranking.jsonl`; pool cũ là một lượt ngẫu nhiên):

| Chỉ số | Cũ (nhóm trên Qdrant) | Mới (query phẳng) | Chênh [CI 95 %] |
| --- | --- | --- | --- |
| Số thuốc đúng mỗi câu | 4,000 | 4,700 | +0,700 [+0,167; +1,300] |
| Tỉ lệ đúng trên số hiển thị | 0,522 | 0,592 | +0,070 [+0,017; +0,130] |
| Tỉ lệ sai công dụng | 0,086 | 0,086 | 0,000 [−0,030; +0,033] |
| nDCG | 0,759 | 0,847 | +0,089 [+0,024; +0,163] |

- Chấm AI theo kiểu chặt như người dùng ("một phần"/"sai công dụng" của AI → "không liên quan"):
  nDCG +0,079 [+0,006; +0,155]; sai công dụng −0,037 [−0,083; −0,007].
- Bỏ d21: kết quả gần như không đổi (đúng mỗi câu +0,724).
- **Trường hợp xấu nhất** (mọi "đúng" của AI coi là sai): đúng mỗi câu +0,267 [−0,100; +0,700], nDCG +0,038
  [−0,020; +0,101]. Tức là trong giả định bất lợi nhất bản mới không kém, nhưng mức hơn không còn chắc chắn.
- Câu theo tên/chữ trên hộp: hạng 1 đúng 8/8 ở cả hai bản. Thẻ khớp trực tiếp đúng 80 % → 81 %; thẻ
  "gần giống" đúng 24 % → 37 % (72/142 thẻ nhóm này của bản mới do AI chấm).
- Các số trên là điểm **dev**, và không so trực tiếp được với các bảng cũ hơn (d21 đã đổi câu, thêm thẻ
  chấm làm thứ hạng lý tưởng đổi).
