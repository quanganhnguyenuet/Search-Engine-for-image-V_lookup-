# Chạy backend và frontend để test

Mọi lệnh chạy bằng **PowerShell**, từ thư mục gốc của dự án:

```powershell
cd D:\Search-Engine-for-image-V_lookup-
```

Cần 2 terminal (backend và frontend), thêm 1 terminal nếu chạy test tự động. Chạy qua tunnel, Render hoặc bản
production: xem [huong-dan-khoi-dong.md](huong-dan-khoi-dong.md).

## 1. Trước khi chạy

1. Mở **Docker Desktop** và chờ nó chạy xong.
2. Bật Qdrant rồi kiểm tra:

   ```powershell
   docker compose up -d qdrant
   curl.exe http://127.0.0.1:6333/readyz
   ```

   Kết quả đúng: `all shards are ready`.
3. Cổng 8000 và 3000 phải trống. Lệnh sau **không in gì** là đúng:

   ```powershell
   Get-NetTCPConnection -State Listen -LocalPort 8000, 3000 -ErrorAction SilentlyContinue
   ```

## 2. Terminal 1: backend

```powershell
$env:SEARCH_ENABLED = "true"
$env:PYTHONPATH = "packages/retrieval/src"
.\.venv\product-ingest\Scripts\python.exe -m uvicorn visualseek_api.main:app --app-dir services/api/src --host 127.0.0.1 --port 8000
```

Chờ dòng `Application startup complete` (nạp model và dữ liệu, trên máy này khoảng 25 giây). Rồi kiểm tra ở một
terminal khác:

```powershell
curl.exe http://127.0.0.1:8000/api/v1/health
```

Kết quả đúng: `{"service":"visualseek-api","status":"ok",...}`.

- Tài liệu API ở <http://127.0.0.1:8000/docs> (không có khi `APP_ENV=production`). Gọi search ở đó mà không đăng
  nhập sẽ trả **401**, như vậy là đúng.
- Sửa code backend hoặc `packages/retrieval` xong phải bấm `Ctrl+C` rồi chạy lại: lệnh trên không tự nạp lại.

## 3. Terminal 2: frontend

```powershell
cd apps\web
npm ci          # chỉ lần đầu, hoặc khi package.json thay đổi
npm run dev
```

Mở <http://localhost:3000> và đăng nhập bằng tài khoản của bạn. Trang `/admin` cần tài khoản admin.

- `npm run dev` cho cả máy khác trong cùng mạng LAN truy cập. Muốn chỉ máy này truy cập, thay bằng
  `npx next dev --hostname 127.0.0.1 --port 3000`.
- **Không** dùng `npm run dev -- --hostname ...`: PowerShell 5.1 làm mất dấu `--` và frontend không khởi động.

## 4. Test các thay đổi mới

### 4.1. Câu theo đối tượng: trang `/thuoc`, mục **Thuốc**

| Gõ | Kết quả đúng |
| --- | --- |
| `thuốc hạ sốt cho trẻ em` | Khung cảnh báo vàng. Tiêu đề "6 thuốc cần kiểm tra". Nhóm đỏ thu gọn "Nên tránh hoặc cần bác sĩ quyết định cho trẻ em (4)": Aspegic, Effer Paralmax, Aspirin pH8, Mefenamic acid |
| `thuốc trị ho cho trẻ em` | Nhóm đỏ có Terpin Codein |
| `thuốc đau đầu cho bà bầu` | Có kết quả theo công dụng. Nhóm đỏ có 4 thuốc (Aspirin, Aspegic, Effer Paralmax, Mefenamic acid) |
| `thuốc táo bón khi mang thai` | "Chưa có thuốc nào để đề xuất". Nhóm đỏ (2) và nhóm "Gần giống" (8) đều **thu gọn** |
| `thuốc dị ứng cho bà bầu` | Có cảnh báo vàng, **không** có nhóm đỏ (bảng chưa phủ thuốc dị ứng) |
| `thuốc hạ sốt` | Không có cảnh báo đối tượng. Danh sách "khớp" như câu thường |

Kiểm tra thêm:

- Mỗi thẻ trong nhóm đỏ có lý do và link **Nguồn**, bấm vào mở tab mới.
- Bấm **Xem chi tiết** một thẻ đỏ: có mục "Cảnh báo cho đối tượng bạn hỏi".
- Thu hẹp cửa sổ cỡ điện thoại (F12, chế độ thiết bị, rộng 390 px): không bị cuộn ngang.

> **Lỗi đã biết:** hai câu hạ sốt cho trẻ em và đau đầu cho bà bầu vẫn hiện **Pamisol** trong danh sách chính. Đây
> là lỗi dữ liệu (thuốc tiêm pamidronat bị ghi thành paracetamol), cần sửa trong `/admin`. Bảng cảnh báo chưa được
> dược sĩ duyệt và còn sót thuốc: thẻ không bị đánh dấu **không** có nghĩa là an toàn.

### 4.2. Trang tìm kiếm chính: chỉ tải thêm khi cần

Phần này mới được kiểm tra qua API, **chưa bấm trên trình duyệt**, nên cần test kỹ. Mở F12, chọn tab **Network**,
lọc chữ `search`, rồi gõ và tìm `tai nghe Razer`. Frontend gọi backend ở cổng khác, nên trình duyệt có thể hiện thêm
dòng `preflight` cạnh mỗi request: bỏ qua các dòng đó.

| Thao tác | Kết quả đúng |
| --- | --- |
| Chỉ tìm | Đúng 1 request `text` |
| Mở "Chi tiết kỹ thuật" ở cuối trang | Thêm 1 request `text`, phần gửi đi có `"branch_scores":true`. Cột Dense, Sparse hiện "Đang tải…" rồi hiện điểm. **Ảnh và thứ tự trên trang không đổi** |
| Đóng rồi mở lại bảng | Không có request mới |
| Bấm vào một ảnh | Thêm 1 request `similarity`. "Câu truy vấn ↔ ảnh" hiện "Đang tính…" rồi hiện số |
| Bấm mũi tên sang ảnh khác | Không gọi `similarity` lần nữa |
| Tìm câu khác khi bảng đang tải | Trang hiện kết quả của câu mới, không lẫn điểm của câu cũ |

### 4.3. Kết quả mục Thuốc ổn định

Ở `/thuoc`, tìm `thuốc đau dạ dày` 3 lần: danh sách và thứ tự phải giống hệt nhau.

### 4.4. Qdrant local

Mở <http://127.0.0.1:6333/dashboard>, vào collection `products_v1_images`: trạng thái xanh, khoảng 30.302 điểm.
Con số này thay đổi khi bạn thêm ảnh trong `/admin`.

## 5. Test tự động

```powershell
$env:PYTHONPATH = "packages/retrieval/src;services/api/src"
.\.venv\product-ingest\Scripts\python.exe -m pytest scripts/tests services/api/tests packages/retrieval/tests --basetemp="$env:TEMP\vlookup-pytest"
```

Kết quả đúng: `402 passed`. Phải có `--basetemp`: thiếu nó, máy này báo 61 lỗi `PermissionError` vì không có quyền
vào thư mục tạm mặc định của pytest.

Frontend (tắt `npm run dev` trước khi build):

```powershell
cd apps\web
npm run typecheck
npm run build
```

Build có thể tự sửa `next-env.d.ts`. Nếu `git status` báo file này thay đổi, trả nó về:
`git checkout -- apps/web/next-env.d.ts` (chạy từ thư mục gốc).

## 6. Tắt

Bấm `Ctrl+C` ở terminal backend và frontend. Cứ để Qdrant chạy. **Không chạy `docker compose down -v`**: lệnh này
xoá toàn bộ dữ liệu Qdrant.

Nếu cổng còn bị giữ, tìm tiến trình rồi tắt (đổi 8000 thành 3000 cho frontend):

```powershell
Get-NetTCPConnection -State Listen -LocalPort 8000 | Select-Object OwningProcess
Stop-Process -Id <số ở cột OwningProcess>
```

## 7. Lỗi thường gặp

| Hiện tượng | Cách xử lý |
| --- | --- |
| Backend báo không kết nối được cổng 6333 | Mở Docker Desktop, rồi `docker compose up -d qdrant` |
| Web báo "Chưa kết nối được máy chủ tìm kiếm" | Backend chưa chạy, hoặc chưa tới dòng `Application startup complete` |
| `/thuoc` không có cảnh báo đối tượng hay nhóm đỏ | Backend đang chạy mã cũ: tắt rồi chạy lại. Rồi tải lại trang (Ctrl+F5) |
| "Câu truy vấn ↔ ảnh" báo "Không tính được cho câu này" | Backend đang chạy mã cũ (chưa có `/search/similarity`), hoặc request lỗi: xem tab Network |
| Search trả 401 | Đăng xuất rồi đăng nhập lại |
| `Thiếu NEXT_PUBLIC_SUPABASE_URL ...` | Kiểm tra file `apps\web\.env.local` |
| Backend sập khi nạp model, hoặc báo `CUDA out of memory` | Card 4 GB: đóng chương trình khác đang dùng GPU, không chạy backend cùng lúc với script đo |
