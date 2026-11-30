# showcase-v1: 100 câu đo những gì hệ thống làm tốt nhất

Sinh ngày 30/11/2026 bằng `python scripts/bench_showcase.py build` (seed 2026113001), **chỉ từ dữ liệu danh mục**: tên sản phẩm, hãng, nhãn loại hàng, cạnh đồ thị. Lúc sinh không chạy search, nên không câu nào được giữ lại hay bỏ đi vì hệ thống trả lời đúng hay sai. `manifest.json` ghi sha256 của `queries.jsonl`, và `run` từ chối chạy nếu file bị sửa.

Trước khi chốt, tôi sửa luật sinh câu 2 lần sau khi **đọc danh sách câu, chưa chạy search**:
- Thêm câu cho nhóm đối tượng nhạy cảm, vì lần đầu chỉ ra 1 câu.
- Nhóm loại hàng dùng tên nhóm đầy đủ ("đồ dùng" bị cắt cụt), bỏ nhóm `other.*`, và mỗi câu "không chứa" dùng một hoạt chất khác nhau.

## Thành phần

| Phần | Nhóm | Số câu | Đáp án | Nguồn đáp án |
|---|---|---|---|---|
| Thường | A tên sản phẩm (nửa có dấu, nửa không dấu) | 10 | sản phẩm đó | tên (độc lập) |
| | B hãng | 7 | sản phẩm của hãng | cạnh MADE_BY |
| | C "A và B" | 7 | cả 2 sản phẩm | tên |
| | D "sản phẩm khác của hãng làm X" | 7 | hãng trừ X, X là rò rỉ | MADE_BY |
| | E "hãng trừ X" | 5 | hãng trừ X | MADE_BY |
| | F tên nhóm hàng | 8 | sản phẩm thuộc nhóm | nhãn (~98% đúng) |
| | G "đặc sản <tỉnh>" | 5 | món ăn có ORIGIN ở tỉnh | đồ thị (tự kiểm) |
| | H mô tả màu, chất liệu | 6 | điểm chấm tay | descriptive-v1 test |
| | I không nói về hàng | 7 | phải từ chối | – |
| Thuốc | J tên thuốc | 8 | thuốc đó | tên |
| | K "thuốc chứa <hoạt chất>" | 8 | thuốc có hoạt chất | nhãn |
| | L "thuốc trị <bệnh>" | 8 | thuốc có TREATS | đồ thị (tự kiểm, thiếu cạnh) |
| | M "... không chứa X" | 4 | thuốc của bệnh không chứa X; thuốc chứa X là rò rỉ | nhãn + chữ mô tả |
| | N bệnh + đối tượng (trẻ em, bà bầu, mang thai, cho con bú) | 4 | thuốc có TREATS | đồ thị |
| | O câu không có chữ "thuốc" | 6 | thuốc đúng nhóm (bôi, uống, tiêm) | nhãn |

Câu thuốc chạy qua cả luồng thường và luồng thuốc. Bệnh, hoạt chất và tên thuốc của drug-v2 và 32 câu stress (29/11) bị loại khỏi lúc sinh.

## Giới hạn

- Đây là bộ **trình diễn điểm mạnh**, không phải ước lượng chất lượng chung. Muốn biết chất lượng chung, xem các bộ held-out.
- Đáp án nguồn "đồ thị" và "nhãn" dùng chính dữ liệu mà hệ thống dùng, và còn thiếu. Ví dụ Tamoxifen là thuốc ung thư nhưng không có cạnh TREATS, nên bị tính sai.
- Nhóm H lấy lại 6 câu descriptive-v1 test đã chạy một lần tối 30/11.
- Tên nhóm hàng (F) do hệ thống phân loại đặt, không phải câu người dùng thật gõ.
