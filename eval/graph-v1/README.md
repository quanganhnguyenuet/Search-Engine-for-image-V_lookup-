# graph-v1: bộ đo luồng chữ theo đúng domain đồ thị

Câu hỏi về **xuất xứ, hãng, công dụng, hoạt chất, xe tương thích** giữa các sản phẩm. Mỗi câu chạy 2 lần: luồng chữ thật (có đồ thị) và tìm kiếm thường (bge-m3 + từ khoá, không đồ thị).

| File | Nội dung |
|---|---|
| `queries.jsonl` | 1.157 câu đã chốt: 15 nhóm, tối đa 25 sản phẩm hoặc giá trị mỗi nhóm, mỗi mục hỏi nhiều cách |
| `manifest.json` | seed, số ứng viên mỗi nhóm, fingerprint đồ thị, sha256 |
| `edge-quality.json` | mỗi quan hệ: số cạnh, tỉ lệ đã duyệt, tỉ lệ giá trị có ghi trong chữ của sản phẩm |
| `origin-edge-sample.csv` | 60 cạnh xuất xứ lấy ngẫu nhiên, **chờ người chấm** ở cột cuối |

## Đáp án và đơn vị

Đáp án lấy từ cạnh của đồ thị. Vì vậy bộ này đo **hệ thống có trả đúng những gì đồ thị ghi không**, không đo đồ thị đúng hay sai. Tìm kiếm thường cũng bị thiệt sẵn, vì không biết đồ thị.

Đơn vị là **sản phẩm** trong 10 ảnh đầu. P = tỉ lệ sản phẩm hiện ra là đúng. R@10 = số đúng tìm được / min(10, số đúng). Khoảng tin cậy lấy bootstrap theo mục, các cách hỏi của một mục đi cùng nhau.

Nhóm `lookup` (O6, B3) hỏi giá trị của một sản phẩm. Đáp án là chính sản phẩm đó, và `value_shown` cho biết kết quả có nêu giá trị không. Hai nhóm này không tính vào số tổng.

## Chạy

```powershell
$env:PYTHONPATH = "packages/retrieval/src"
$py = ".venv\product-ingest\Scripts\python.exe"
& $py scripts/bench_graph.py edges
& $py scripts/bench_graph.py run --out data/processed/products-v1/eval/runs/<tên>/run.json
```

Mặc định dùng Qdrant local (`--qdrant-url`). Model chữ chạy trên CPU nên không cần tắt API. Máy cần còn khoảng 4 GB commit; thiếu thì torch sập với `access violation`. Không đo độ trễ.

**Không chạy lại `build`** khi so sánh trước và sau một thay đổi: bộ câu đã chốt, và đồ thị đổi thì `run` sẽ từ chối.

## Lịch sử

- Câu mẫu được viết **trước khi** đọc danh sách từ khoá quan hệ của pipeline.
- Sửa một lần sau lượt chạy đầu (1/12), do 2 lỗi đáp án: (1) công dụng và hoạt chất của hàng không phải thuốc bị hỏi bằng "thuốc ...", ví dụ "thuốc trị chống ồn"; (2) "đặc sản cùng vùng" lấy cả đáp án không phải thực phẩm. Không thêm hay đổi câu mẫu. Chỉ các nhóm T1, I1, O4 thay đổi. Kết quả lượt đầu: `run-v0-flawed-keys.json` (cạnh file kết quả, ngoài git).
- Bộ này **đã được xem từng câu sai**. Sửa pipeline dựa trên nó thì số sau sửa là số dev.
- 1/12: pipeline được sửa phần xuất xứ dựa trên bộ này. `value_shown` tính thêm trường `origin_answer`, và chỉ tính phần nói về đúng sản phẩm được hỏi. Câu hỏi không đổi. Kết quả: `run-before-fix.json`, `run-after-fix.json`.

## Chấm cạnh bằng model

`scripts/judge_origin_edges.py` chấm 60 cạnh trong `origin-edge-sample.csv` qua 9router (cần chạy 9router; tên, mô tả và URL sản phẩm được gửi tới nhà cung cấp model). Ra `origin-edge-judgments.csv` và `.json`. **Không phải người duyệt**, và không ghi gì vào đồ thị.
