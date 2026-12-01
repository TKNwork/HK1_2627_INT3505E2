# Bài 2 · Bảo mật Flask API bài đăng

Buổi 6 cung cấp [hợp đồng OpenAPI](../../api_session_06/homework-buoi-6/openapi.yaml). Bài này triển khai `POST /auth/login`, `POST /auth/refresh`, `GET /posts/{id}` và bổ sung `POST /posts`, `PATCH /posts/{id}`, `DELETE /posts/{id}`. SQLite lưu tài khoản, bài đăng và hash của refresh token. API kiểm quyền theo scope và chủ sở hữu. Admin có thể đọc bài riêng tư, còn sửa và xóa thuộc quyền tác giả.

## Bốn lớp bảo vệ

| Lớp | Cách triển khai | Cách kiểm tra |
| --- | --- | --- |
| Secrets | Đọc `JWT_SECRET` từ môi trường, yêu cầu tối thiểu 32 byte. | Ứng dụng từ chối khởi động khi thiếu khóa. Login và gọi API bằng khóa ngẫu nhiên trong lần chạy thử. |
| HTTPS và headers | Flask-Talisman ép HTTPS, bật HSTS, CSP và `nosniff`. Phản hồi API dùng `Cache-Control: no-store`. | `curl` kiểm tra redirect và các header trên HTTPS. |
| Rate limit | Flask-Limiter giới hạn login 5 lần/phút theo IP và tạo bài 10 lần/phút theo user đã xác thực. | Lần tạo thứ 11 trả `429` và `Retry-After`. User khác vẫn tạo được bài. |
| JWT và dữ liệu đầu vào | JWT kiểm chữ ký HS256, hạn, issuer, audience, loại token và scope. JSON bài đăng kiểm các trường, kiểu, độ dài, visibility và kích thước body. | `curl` nhận `401` khi thiếu hoặc sai token, `403` khi thiếu quyền đối tượng, `400` khi dữ liệu sai và `201` khi tạo hợp lệ. |

Bài dùng HS256 theo ví dụ Buổi 10 và scrypt của Werkzeug để lưu mật khẩu. Access token có hạn 15 phút. Refresh token được xoay vòng trong giao dịch SQLite và dùng lại token cũ sẽ thu hồi phiên refresh. Đây là bản triển khai cho bài thực hành với hồ sơ token giản lược so với thiết kế Buổi 6.

## Chạy toàn bộ kiểm thử `curl`

Trong PowerShell, từ thư mục `b2`, với Python 3.12+ và `curl` đã cài:

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe verify_curl.py
```

Script tự tạo khóa, tài khoản và database tạm, rồi mở HTTP và HTTPS trên loopback để kiểm thử. Chứng chỉ HTTPS tự ký chỉ dùng trong lần chạy thử này. Script in kết quả từng ca và thoát với mã lỗi nếu một ca thất bại. Xem [kết quả chạy thực tế](curl-results.txt).

## Chạy API để thử thủ công

```powershell
$env:JWT_SECRET = .venv/Scripts/python.exe -c "import secrets; print(secrets.token_urlsafe(32))"
.venv/Scripts/python.exe -m flask --app app create-user student@example.invalid
.venv/Scripts/python.exe app.py
```

API lắng nghe tại `https://127.0.0.1:8443`. Dùng `curl.exe -k -i https://127.0.0.1:8443/posts/1` để kiểm tra ca thiếu token. Gửi JSON `email` và `password` đến `/auth/login`, rồi dùng `Authorization: Bearer <access_token>` cho các endpoint `/posts`. Body tạo bài gồm `content` và tùy chọn `visibility` (`public` hoặc `private`).

Database mặc định ở `instance/b2.sqlite3`. Đặt `B2_DATABASE_PATH` để dùng đường dẫn khác. `B2_TRUSTED_HOSTS` là danh sách host phân tách bằng dấu phẩy, mặc định là `127.0.0.1,localhost`. Ứng dụng dựa vào HTTPS scheme từ WSGI server. Khi cần chia sẻ rate limit giữa nhiều tiến trình, đặt `RATELIMIT_STORAGE_URI` trỏ đến Redis. Mặc định bản chạy cục bộ dùng bộ nhớ của một tiến trình.
