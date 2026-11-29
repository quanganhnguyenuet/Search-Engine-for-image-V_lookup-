# Khởi động hệ thống V-Lookup

Muốn chạy backend và frontend để thử tính năng: xem [huong-dan-test.md](huong-dan-test.md).

Mọi lệnh chạy bằng **PowerShell** trên Windows, bắt đầu từ thư mục gốc của dự án:

```powershell
cd D:\Search-Engine-for-image-V_lookup-
```

## 1. Hệ thống gồm gì

| Thành phần | Chạy ở đâu | Cổng / địa chỉ |
| --- | --- | --- |
| Backend (FastAPI + bge-m3 + SigLIP2) | Máy có GPU | `127.0.0.1:8000` |
| Frontend (Next.js) | Máy local hoặc Render | `127.0.0.1:3000` hoặc <https://vlookup-web.onrender.com> |
| Vector database | Qdrant 1.20.2 trong Docker trên máy chạy backend | `127.0.0.1:6333` (REST), `6334` (gRPC) |
| Đăng nhập | Supabase | Không cần khởi động |

Chọn **một** trong ba cách chạy:

| Cách | Dùng khi | Mục |
| --- | --- | --- |
| Web trên Render | Người khác truy cập qua internet | 2 |
| Chạy local khi viết code | Sửa code, giao diện tự tải lại | 3 |
| Bản production trên máy | Demo, chỉ chiếu màn hình | 4 |

**Trước mọi cách chạy:** mở Docker Desktop. Container Qdrant tự bật lại cùng Docker. Nếu nó chưa chạy:

```powershell
docker compose up -d qdrant
```

`start_demo.ps1` tự làm bước này. Chạy backend bằng tay (mục 3) thì phải tự làm. Xem collection tại
<http://127.0.0.1:6333/dashboard>.

## 2. Web trên Render, backend trên laptop

Frontend đã chạy sẵn trên Render. Chỉ cần mở backend và tunnel:

```powershell
.\scripts\start_demo.ps1 -Expose api -Tunnel quick
```

1. Script mở backend trong **một cửa sổ mới**. Chờ 1–2 phút cho model nạp xong.
2. Phải thấy 4 dòng `ok`. Sau đó địa chỉ `https://<tên-ngẫu-nhiên>.trycloudflare.com` hiện trong terminal.
3. **Giữ mở cả hai cửa sổ** trong suốt thời gian sử dụng.
4. Nếu địa chỉ khác lần trước: Render → `vlookup-web` → **Environment** → sửa `API_PROXY_URL` (không có `/` ở cuối)
   → **Save, rebuild, and deploy**.
5. Mở <https://vlookup-web.onrender.com> và đăng nhập.

Laptop phải bật, cắm sạc và không ở chế độ ngủ.

### Khởi động lại riêng backend, giữ nguyên địa chỉ tunnel

Không đụng vào terminal đang chạy tunnel. Bấm `Ctrl+C` ở cửa sổ backend rồi đóng nó. Sau đó, ở một terminal khác:

```powershell
.\scripts\start_demo.ps1 -Expose api
```

Phải thấy dòng `Starting the API...`. Nếu thấy `API is already running on :8000; reusing it` thì backend cũ vẫn đang
chạy (mục 6).

## 3. Chạy local khi viết code

Mở **hai terminal**.

**Terminal 1: backend**

```powershell
$env:SEARCH_ENABLED = "true"
$env:PYTHONPATH = "packages/retrieval/src"
.\.venv\product-ingest\Scripts\python.exe -m uvicorn visualseek_api.main:app --app-dir services/api/src --host 127.0.0.1 --port 8000
```

Đợi dòng `Application startup complete`.

**Terminal 2: frontend**

```powershell
cd apps\web
npm ci          # chỉ cần ở lần đầu, hoặc khi package.json thay đổi
npm run dev
```

Mở <http://localhost:3000>.

## 4. Bản production trên máy

Tắt `npm run dev` trước (cổng 3000 phải trống), rồi:

```powershell
.\scripts\start_demo.ps1
```

Script khởi động backend (hoặc dùng backend đang chạy), build frontend, chạy ở <http://127.0.0.1:3000> và tự kiểm tra.

## 5. Kiểm tra hệ thống đã chạy

| Địa chỉ | Kết quả đúng |
| --- | --- |
| <http://127.0.0.1:8000/api/v1/health> | `"status":"ok"` |
| `<địa chỉ tunnel>/api/v1/health` | `"status":"ok"` |
| <https://vlookup-web.onrender.com/api/v1/health> | `"status":"ok"` (Render nối được tới backend) |

`health` chỉ cho biết backend đang chạy. Để chắc search hoạt động, đăng nhập và search thử một câu, ví dụ `panadol`.

## 6. Tắt và xử lý lỗi

Tắt bình thường: bấm `Ctrl+C` ở cửa sổ backend, frontend và tunnel.

Xem tiến trình đang giữ cổng 8000 (đổi thành 3000 cho frontend), rồi tắt nó:

```powershell
Get-NetTCPConnection -State Listen -LocalPort 8000 | Select-Object OwningProcess
Stop-Process -Id <số ở cột OwningProcess>
```

| Hiện tượng | Cách xử lý |
| --- | --- |
| `cloudflared is not installed` dù đã cài | Terminal mở trước khi cài. Chạy `$env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User")` |
| `Port 3000 is in use` | Tắt `npm run dev` hoặc tiến trình giữ cổng 3000 |
| `Could not start Qdrant` hoặc backend báo không kết nối được cổng 6333 | Mở Docker Desktop, chờ chạy xong rồi `docker compose up -d qdrant` |
| Backend sập khi nạp model | Máy thiếu bộ nhớ. Đóng bớt ứng dụng rồi chạy lại |
| `Did not find path entry D:\Conda\bin` | Backend vẫn khởi động được, bỏ qua |
| Web trên Render mở được nhưng search lỗi hoặc mất ảnh | Kiểm tra cửa sổ backend, tunnel và `API_PROXY_URL` |

## 7. Sửa code xong thì làm gì

| Phần đã sửa | Việc cần làm |
| --- | --- |
| Backend hoặc `packages/retrieval` | Khởi động lại backend |
| Frontend, đang chạy `npm run dev` | Không cần làm gì |
| Frontend trên Render | Commit và push lên nhánh `chore/products-v1-cleanup`, đợi Render báo *Live* (tab **Events** của `vlookup-web`) |
| `render.yaml` | Push, rồi kiểm tra trang **Blueprint → Sync** |

Chạy test trước khi push:

```powershell
$env:PYTHONPATH = "packages/retrieval/src;services/api/src"
.\.venv\product-ingest\Scripts\python.exe -m pytest scripts/tests services/api/tests packages/retrieval/tests --basetemp="$env:TEMP\vlookup-pytest"
cd apps\web; npm run build
```

## Dữ liệu Qdrant: chuyển đổi và backup (từ 29/11)

- Dữ liệu nằm trong Docker volume `visualseek_qdrant_data`. **Không chạy `docker compose down -v`** và không xoá volume
  này: `-v` xoá luôn dữ liệu.
- Mọi thay đổi từ `/admin` (upload, import, áp dụng thay đổi) chỉ ghi vào Qdrant local.
- Backup: mở dashboard → Collections → `products_v1_images` → Snapshots → tạo rồi tải về.
- Dự án chỉ dùng Qdrant trong container (từ 29/11 không còn dùng Qdrant Cloud). `scripts/start_demo.ps1` và service
  `api` trong `compose.yaml` luôn trỏ vào container, không phụ thuộc `QDRANT_URL` trong `.env`. Backend chạy tay
  và các script thì đọc `.env`: giữ `QDRANT_URL=http://127.0.0.1:6333`, để trống `QDRANT_API_KEY`.

## 8. Lưu ý an toàn

- Khi tunnel đang mở, **không** đặt `REQUIRE_LOGIN=false`. Chỉ chạy `evaluate_*.py` và `bench_latency.py` sau khi tắt
  tunnel.
- Không đưa file `.env*` hoặc khoá bí mật lên git.
- Tắt tunnel khi không dùng.

## 9. Cài trên máy mới

Tài liệu này giả định máy đã có sẵn: môi trường Python `.venv\product-ingest` (dùng chung torch CUDA của môi trường
Conda), hai model trong cache Hugging Face (backend chạy offline), file `.env` và `apps\web\.env.local`, dữ liệu
trong `data\` (artifact và ảnh, không nằm trong git). Cài từ đầu trên máy khác chưa được kiểm tra.
