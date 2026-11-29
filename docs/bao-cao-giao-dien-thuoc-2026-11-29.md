# Giao diện tra thuốc `/thuoc`: tình trạng ngày 29/11

## 1. Tóm tắt

- Trang `/thuoc` đã làm xong, kể cả tìm bằng ảnh hộp.
- Cách xếp hạng search chữ không đổi trong lượt làm giao diện, nên bộ câu đang chấm vẫn giữ nguyên.
- Trang chấm ở <http://127.0.0.1:8015>. Lúc kiểm tra sau khi làm xong giao diện, chưa có câu nào được lưu.
- **Chưa commit gì.**

> ⚠️ **Chấm xong rồi mới mở `/thuoc`.** Trang này cho thấy thứ tự của search mới và công dụng do AI gắn, xem trước sẽ làm điểm mất khách quan.

## 2. Trang mới có gì

- **Hai tab Thuốc và TPCN**, tìm riêng từng mục. Tab TPCN luôn ghi "không phải là thuốc".
- **Thẻ sản phẩm** ghi lý do xuất hiện. Công dụng và hoạt chất **chưa duyệt có viền nét đứt**.
- **Kết quả chỉ gần giống** nằm riêng dưới "Gần giống, chưa chắc liên quan".
- **Khung chi tiết:** ảnh, trang nguồn, đồ thị quan hệ, nút tìm sản phẩm cùng hoạt chất hoặc công dụng. Tab TPCN chỉ có nút cùng thành phần.
- **Ảnh hộp:** chỉ tìm trong mục đang mở. Nếu mục kia có ảnh giống hơn, trang báo và cho chuyển.
- **Bộ lọc** theo nhóm và dạng bào chế.
- Trang chính có thêm link **"Tra thuốc"**.

## 3. Đã kiểm tra

| Hạng mục | Kết quả |
|---|---|
| Test | 366 test đạt |
| Typecheck, build web | Đạt |
| Lint | Phần Python đã kiểm tra thì sạch |
| Trình duyệt | Màn hình máy tính và 390 px, giao diện tối, chuyển tab bằng phím, tải ảnh, chuyển mục, khung chi tiết, đồ thị |
| Tốc độ search chữ (trên máy này) | Trung vị khoảng 111 ms (25 lượt, 5 câu) |
| Tốc độ search ảnh (trên máy này) | Trung vị khoảng 129 ms |

- Kiểm tra trình duyệt dùng web thử với **đăng nhập giả trên máy** (đã tắt), không đụng Supabase thật.
- Ảnh thử lấy từ chính kho, nên **không chứng minh độ chính xác** của search ảnh.
- **Chưa kiểm tra:** đăng nhập thật, kéo thả và dán ảnh, ảnh chụp bằng điện thoại.

Các lỗi phát hiện khi kiểm tra và đã sửa:
- Nút "cùng hoạt chất" không ra kết quả khớp trực tiếp.
- Thông báo ghi "không có sản phẩm nào khớp hoạt chất" trong khi thẻ bên dưới có đúng hoạt chất đó.
- Thẻ ghi "ảnh giống" trong khi tiêu đề ghi chưa thấy sản phẩm nào thật sự giống.

## 4. Cần biết trước demo

### 4.1. Tìm chỉ bằng tên hoạt chất chưa tốt
- "thuốc chứa omeprazole", "thuốc chứa cefixim" và "collagen" (tab TPCN) chỉ ra nhóm "gần giống", dù có sản phẩm ghi Collagen.
- **Đừng demo kiểu câu này.**
- Dạng **"thuốc cùng hoạt chất với <tên thuốc>"** chạy được: thử 23 thuốc, câu nào cũng có kết quả khớp. Các kết quả này **chưa được chấm đúng sai**.
- Bộ drug-v2 có 5 câu hoạt chất. Có điểm gốc rồi mới sửa.

### 4.2. Có thể xếp nhầm mục
- "Magnesium B6" và "Berberin (viên)" đang ở mục Thuốc, nhưng ảnh hiển thị là lọ GNC và Nature's Bounty, trông giống TPCN.
- Việc này **chưa được xác minh**. Cần kiểm tra trong `/admin`.
- Kiểm tra cùng lúc **"Bitolysis 1,5%"**: đang bị xếp là thuốc xịt mũi chữa viêm mũi dị ứng. Theo [bài của Vinmec](https://www.vinmec.com/vie/bai-viet/cong-dung-thuoc-bitolysis-15-vi), đây là dung dịch thẩm phân phúc mạc.

### 4.3. Con số "4/4" ở câu không có đáp án
- Giao diện nay đã tách nhóm "gần giống".
- Search cũ không có cơ chế này, nên **đừng trình bày 4/4 so với 0/4 là độ chính xác tăng**.

## 5. Việc cần làm

- [ ] **Chấm 30 câu (321 thẻ)** ở <http://127.0.0.1:8015>. Mức chấm xem ở [README của drug-v2](../eval/drug-v2/README.md).
- [ ] Chạy tính điểm sau khi chấm.
- [ ] Xem giao diện `/thuoc` sau khi đã chấm xong.
- [ ] Thử vài ảnh hộp thuốc chụp thật bằng điện thoại.
- [ ] Kiểm tra phân loại của Magnesium B6, Berberin (viên) và Bitolysis 1,5%.
- [ ] Quyết định commit checkpoint (không push, không kèm các file CSV).

## 6. Lệnh chạy

Chạy từ thư mục gốc của dự án:

```powershell
cd D:\Search-Engine-for-image-V_lookup-
```

Bật lại trang chấm, chỉ khi trang đã tắt:

```powershell
.\.venv\product-ingest\Scripts\python.exe scripts\drug_judge_server.py --judge human-1
```

Tính điểm sau khi chấm:

```powershell
.\.venv\product-ingest\Scripts\python.exe scripts\evaluate_drug.py
```

Xem giao diện (tắt backend và web cũ trước nếu đang chạy), rồi mở <http://127.0.0.1:3000/thuoc>:

```powershell
.\scripts\start_demo.ps1
```

## 7. Việc tiếp theo được đề xuất

Dựng **trang chấm mẫu quan hệ trong đồ thị** (khoảng 100 công dụng và 50 hoạt chất) để có số đo độ đúng của đồ thị.
