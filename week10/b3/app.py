from time import sleep

from flask import Flask
from prometheus_flask_exporter import PrometheusMetrics


app = Flask(__name__)
PrometheusMetrics(
    app,
    group_by="url_rule",
    excluded_paths=[r"^/healthz$", r"^/metrics$"],
    buckets=(0.01, 0.025, 0.05, 0.075, 0.1, 0.15, 0.25, 0.35, 0.5, 0.75, 1, 2),
)


@app.get("/healthz")
def health():
    return {"status": "ok"}


@app.get("/api/orders/<int:order_id>")
def get_order(order_id):
    # Fixed fixtures exercise normal, slow, and unavailable responses in the demo.
    if order_id == 3:
        sleep(0.08)
        return {"error": "order service unavailable"}, 503
    if order_id in (1, 2):
        sleep(0.32 if order_id == 2 else 0.04)
        return {"id": order_id, "status": "confirmed"}
    return {"error": "order not found"}, 404
