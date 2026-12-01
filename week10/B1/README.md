# Bài 1 · CI/CD cho Flask API

Flask API cung cấp `GET /healthz` và trả HTTP 200 với JSON `{"status":"ok"}`. Dockerfile dùng hai stage, chạy Gunicorn và dùng tài khoản non-root trong container.

## Chạy kiểm thử

Từ thư mục dự án, với Python 3.12 đã cài:

```sh
python -m pip install -r requirements.txt
python -m unittest -v
```

## Chạy Docker

Sau khi đã tạo commit cho dự án, chạy các lệnh sau từ repo (PowerShell hoặc Bash):

```sh
docker build --tag "flask-api:$(git rev-parse HEAD)" .
docker run --rm --publish 127.0.0.1:8000:8000 "flask-api:$(git rev-parse HEAD)"
```

Ở terminal khác, chạy `curl -i http://127.0.0.1:8000/healthz` để kiểm tra phản hồi HTTP 200.

## GitHub Actions

Đặt nội dung của `B1` ở thư mục gốc repo GitHub cá nhân, gồm cả `.github/workflows/ci.yml`. Khi có push hoặc pull request, workflow cài dependencies, chạy kiểm thử, build `flask-api:<git-sha>` và chạy container để kiểm tra `/healthz`. Xem kết quả của workflow **Flask API CI** trong tab **Actions**.
