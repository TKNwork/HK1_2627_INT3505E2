import unittest

from app import app


class HealthEndpointTest(unittest.TestCase):
    def test_health_reports_ok(self):
        response = app.test_client().get("/healthz")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "ok"})
