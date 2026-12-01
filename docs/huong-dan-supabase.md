# Cấu hình Supabase cho đăng nhập

Đăng ký và đăng nhập bằng email + mật khẩu. Email được xác nhận bằng **mã 6 chữ số** do Supabase tạo và kiểm tra.

Web chỉ cần **Project URL** và **publishable key** (Dashboard → Connect, hoặc Project Settings → API Keys).
Secret key / service role key **không cần** và không bao giờ đặt trong web.

## 1. Project

1. Project region **Southeast Asia (Singapore)**.
2. **Project Settings → JWT Keys**: dùng asymmetric signing key (để API verify bằng JWKS). Kiểm tra
   `https://<ref>.supabase.co/auth/v1/.well-known/jwks.json` trả về ít nhất một key.
3. **Authentication → Sessions**: JWT expiry = 900 giây.
4. **Authentication → URL Configuration**: Site URL `http://localhost:3000`.
5. **Authentication → Sign In / Providers → Email**: bật "Confirm email"; **Email OTP length** = 6; **Email OTP
   expiration** = 600 giây; **Minimum password length** = 8; bật **Require current password when updating** nếu có.
6. **Authentication → Hooks**: nếu đã bật hook **Send Email** thì tắt đi, nếu không Supabase sẽ không dùng SMTP.

Hằng số trong `apps/web/lib/auth.ts` (độ dài mã, độ dài mật khẩu) phải khớp cấu hình trên dashboard.

## 2. Gmail SMTP và mẫu email

1. Gmail hệ thống: bật 2-Step Verification, rồi tạo App Password tên `Supabase` tại
   https://myaccount.google.com/apppasswords (16 ký tự).
2. **Authentication → Emails → SMTP Settings**: host `smtp.gmail.com`, port `465`, username và sender là địa chỉ Gmail,
   password là App Password, sender name `V-Lookup`.
3. **Templates → Confirm signup** (subject: `{{ .Token }} là mã xác nhận V-Lookup`). Chỉ hiển thị mã, **không** có link:

   ```html
   <p>Mã xác nhận tài khoản V-Lookup của bạn:</p>
   <p style="font-size:28px;font-weight:bold;letter-spacing:4px">{{ .Token }}</p>
   <p>Mã có hiệu lực trong 10 phút. Nếu bạn không đăng ký, hãy bỏ qua email này.</p>
   ```

4. **Templates → Reset password** (subject: `{{ .Token }} là mã đặt lại mật khẩu V-Lookup`):

   ```html
   <p>Mã đặt lại mật khẩu V-Lookup của bạn:</p>
   <p style="font-size:28px;font-weight:bold;letter-spacing:4px">{{ .Token }}</p>
   <p>Mã có hiệu lực trong 10 phút. Nếu bạn không yêu cầu, hãy bỏ qua email này.</p>
   ```

## 3. Biến môi trường

| File | Biến |
| --- | --- |
| `.env` | `SUPABASE_URL`, `REQUIRE_LOGIN` (mặc định `true`) |
| `apps/web/.env.local` | `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`, `NEXT_PUBLIC_API_URL` |

Luôn mở web local bằng `http://localhost:3000` (không dùng `127.0.0.1:3000`): cookie của phiên đăng nhập gắn với đúng
host này.

Phân quyền `admin` / `user`: xem mục **Admin** trong [README](../README.md).

API kiểm tra token tại chỗ, nên sau khi đăng xuất, token cũ vẫn dùng được tới khi hết hạn (15 phút nếu JWT expiry là
900 giây).

## 4. Lỗi thường gặp

| Triệu chứng | Nguyên nhân thường gặp |
| --- | --- |
| Không nhận được email | Sai App Password, chưa bật 2-Step Verification, hook Send Email còn bật, hoặc mail nằm trong Spam. Xem Logs → Auth |
| Email có link, không có mã | Template chưa dùng `{{ .Token }}`, hoặc chưa bấm Save |
| Mã luôn bị báo sai | OTP length trên dashboard không phải 6, nhập mã cũ sau khi gửi lại, hoặc quá 10 phút |
| API luôn trả 401 dù đã đăng nhập | JWKS rỗng vì project còn dùng legacy HS256 secret; hoặc sai `SUPABASE_URL` nên lệch issuer |
| Trình duyệt báo lỗi CORS khi gọi API | Thiếu `http://localhost:3000` trong `CORS_ORIGINS` của API |
