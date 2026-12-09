import http.client
import json
import unittest
from pathlib import Path

from educational_arrows import android_host
from educational_arrows import server as app


class TestAndroidEmbeddedHost(unittest.TestCase):
    def test_embedded_server_and_uci_engine(self):
        web_root = Path(__file__).resolve().parents[1] / "web"
        base_url = android_host.start(str(web_root), 0)
        port = int(base_url.rsplit(":", 1)[1].rstrip("/"))
        try:
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
            connection.request("GET", "/api/health")
            health_response = connection.getresponse()
            health = json.loads(health_response.read())
            connection.close()
            self.assertEqual(health_response.status, 200)
            self.assertTrue(health["ok"])

            payload = json.dumps({
                "fen": app.START_FEN,
                "history": [],
                "from": "e2",
                "depth": 1,
                "clientId": "android-embedded-test",
                "requestId": 1,
            })
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            connection.request(
                "POST",
                "/api/analyze",
                body=payload,
                headers={"Content-Type": "application/json"},
            )
            response = connection.getresponse()
            result = json.loads(response.read())
            connection.close()

            self.assertEqual(response.status, 200, result)
            self.assertTrue(result["complete"])
            self.assertEqual(result["legalMoveCount"], 2)
            self.assertGreaterEqual(len(result["moves"]), 1)
            self.assertTrue(all(item.get("uci") for item in result["moves"]))
        finally:
            android_host.stop()


if __name__ == "__main__":
    unittest.main()
