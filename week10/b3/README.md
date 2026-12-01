# Bài 3 · Monitoring Flask API

Docker Compose chạy Flask, Prometheus và Grafana. `prometheus_flask_exporter` xuất metrics tại `/metrics`, nhóm theo mẫu URL và bỏ qua health check. Prometheus scrape mỗi 5 giây. Grafana nạp datasource và dashboard từ các tệp cấu hình trong dự án.

| Panel | Dữ liệu |
| --- | --- |
| Request rate | Số request mỗi giây |
| HTTP 5xx rate | Tỷ lệ request trả HTTP 5xx |
| Request duration p95 | Độ trễ p95 và đường ngưỡng 250 ms |
| Request duration p99 | Độ trễ p99 |

Các panel dùng cửa sổ 30 giây để dễ quan sát bài demo. `FlaskApiHighP95Latency` chuyển sang `firing` nếu p95 trên 250 ms và lưu lượng ít nhất 0,5 request/giây trong 15 giây liên tiếp. Xem quy tắc trong [rules.yml](prometheus/rules.yml).

## Chạy và kiểm chứng

Từ thư mục `b3`, với Docker Compose và Python đã cài:

```powershell
docker compose up -d --build
docker compose exec -T prometheus /bin/promtool check config /etc/prometheus/prometheus.yml
```

1. Mở [Prometheus Targets](http://127.0.0.1:9093/targets), đợi `flask-api` ở trạng thái `UP`.
2. Chạy `python traffic.py`. Script phát request trong khoảng 2 phút và chuyển qua các giai đoạn tải thấp, tải cao, phản hồi chậm và lỗi HTTP 503 mô phỏng.
3. Mở [dashboard Grafana](http://127.0.0.1:3103/d/flask-red/flask-api-red) và [Prometheus Alerts](http://127.0.0.1:9093/alerts). Khi giai đoạn chậm qua đi, alert trở về `inactive` sau khi cửa sổ đo trượt qua các request chậm. Truy vấn `ALERTS{alertname="FlaskApiHighP95Latency",alertstate="firing"}` ở chế độ Graph để xem lại các lần alert đã kích hoạt.

[Dashboard PNG](dashboard.png) được xuất từ Grafana với dữ liệu Prometheus thu trong lần chạy demo. Lần chạy tạo 626 request, gồm 545 phản hồi HTTP 200 và 81 phản hồi HTTP 503. Cả bốn truy vấn panel trả 24 điểm dữ liệu và Prometheus đã ghi nhận alert ở trạng thái `firing`.

Để xuất ảnh mới, mở dashboard khi đã có dữ liệu, chọn khoảng thời gian cần chụp rồi dùng **Capture full size screenshot** trong Chrome hoặc Edge DevTools.

Chạy `docker compose down` để dừng các dịch vụ. Volume Prometheus lưu dữ liệu qua lần khởi động lại. Các cổng chỉ lắng nghe trên loopback của máy chạy Docker Compose.
