import http.client
import json
import threading
import unittest
from pathlib import Path

from educational_arrows import android_host
from educational_arrows import server as app


class TestAndroidEmbeddedHost(unittest.TestCase):
    def test_android_embedded_assets_match_the_web_source_assets(self):
        repository_root = Path(__file__).resolve().parents[1]
        web_root = repository_root / "web"
        android_root = repository_root / "android/app/src/main/assets/www"
        for name in ("app.js", "index.html", "style.css"):
            with self.subTest(asset=name):
                self.assertEqual(
                    (android_root / name).read_bytes(),
                    (web_root / name).read_bytes(),
                    f"Android's embedded {name} must remain byte-identical to web/{name}",
                )

    def test_stale_activity_stop_cannot_shutdown_a_newer_owner(self):
        web_root = Path(__file__).resolve().parents[1] / "android/app/src/main/assets/www"
        old_url = android_host.start(str(web_root), 0, "activity-old")
        new_url = android_host.start(str(web_root), 0, "activity-new")
        self.assertEqual(old_url, new_url, "the newer Activity should adopt the running server")

        self.assertFalse(android_host.stop("activity-old"))
        port = int(new_url.rsplit(":", 1)[1].rstrip("/"))
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        connection.request("GET", "/api/health")
        response = connection.getresponse()
        payload = json.loads(response.read())
        connection.close()
        self.assertEqual(response.status, 200)
        self.assertTrue(payload["ok"])
        self.assertTrue(android_host.stop("activity-new"))

    def test_start_waits_until_previous_stop_releases_the_server_socket(self):
        web_root = Path(__file__).resolve().parents[1] / "android/app/src/main/assets/www"
        old_url = android_host.start(str(web_root), 0, "activity-before")
        port = int(old_url.rsplit(":", 1)[1].rstrip("/"))
        httpd = android_host._HTTPD
        original_shutdown = httpd.shutdown
        shutdown_entered = threading.Event()
        allow_shutdown = threading.Event()
        start_finished = threading.Event()
        new_urls = []
        stop_results = []

        def blocked_shutdown():
            shutdown_entered.set()
            if not allow_shutdown.wait(timeout=5):
                raise TimeoutError("test did not release blocked shutdown")
            original_shutdown()

        httpd.shutdown = blocked_shutdown
        stopper = threading.Thread(
            target=lambda: stop_results.append(android_host.stop("activity-before")),
            daemon=True,
        )
        stopper.start()
        self.assertTrue(shutdown_entered.wait(timeout=2))

        def start_new_owner():
            new_urls.append(android_host.start(str(web_root), port, "activity-after"))
            start_finished.set()

        starter = threading.Thread(target=start_new_owner, daemon=True)
        starter.start()
        self.assertFalse(
            start_finished.wait(timeout=0.05),
            "start() must not race the old server's shutdown/server_close sequence",
        )

        allow_shutdown.set()
        stopper.join(timeout=5)
        starter.join(timeout=5)
        self.assertFalse(stopper.is_alive())
        self.assertFalse(starter.is_alive())
        self.assertEqual(stop_results, [True])
        self.assertEqual(len(new_urls), 1)
        self.assertEqual(int(new_urls[0].rsplit(":", 1)[1].rstrip("/")), port)
        self.assertTrue(android_host.stop("activity-after"))

    def test_stop_drains_accepted_requests_and_blocks_late_engine_start(self):
        web_root = Path(__file__).resolve().parents[1] / "android/app/src/main/assets/www"
        request_entered = threading.Event()
        release_request = threading.Event()
        engine_close_entered = threading.Event()
        request_finished = threading.Event()
        stop_finished = threading.Event()
        response_status = []
        stop_results = []

        original_do_get = app.Handler.do_GET
        original_engine_close = app.ENGINE.close

        def delayed_get(handler):
            if handler.path == "/api/health":
                request_entered.set()
                if not release_request.wait(timeout=5):
                    handler.send_error(503, "test request was not released")
                    return
                try:
                    # Simulate an already-accepted request reaching the engine
                    # only after shutdown has begun.
                    android_host._ensure_started_in_process(app.ENGINE)
                except RuntimeError as error:
                    handler._json(503, {"error": str(error)})
                    return
            original_do_get(handler)

        def tracked_engine_close():
            engine_close_entered.set()
            return original_engine_close()

        app.Handler.do_GET = delayed_get
        app.ENGINE.close = tracked_engine_close
        base_url = android_host.start(str(web_root), 0, "activity-drain")
        port = int(base_url.rsplit(":", 1)[1].rstrip("/"))

        def send_request():
            try:
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                connection.request("GET", "/api/health", headers={"Connection": "close"})
                response = connection.getresponse()
                response_status.append(response.status)
                response.read()
                connection.close()
            finally:
                request_finished.set()

        def stop_host():
            try:
                stop_results.append(android_host.stop("activity-drain"))
            finally:
                stop_finished.set()

        request_thread = threading.Thread(target=send_request, daemon=True)
        stop_thread = threading.Thread(target=stop_host, daemon=True)
        try:
            request_thread.start()
            self.assertTrue(request_entered.wait(timeout=2))
            stop_thread.start()
            self.assertTrue(engine_close_entered.wait(timeout=2))
            self.assertTrue(android_host._HOST_STOPPING)
            self.assertFalse(
                stop_finished.wait(timeout=0.05),
                "stop() must wait for accepted non-daemon HTTP handlers to finish",
            )
            release_request.set()
            request_thread.join(timeout=5)
            stop_thread.join(timeout=5)
            self.assertFalse(request_thread.is_alive())
            self.assertFalse(stop_thread.is_alive())
            self.assertTrue(request_finished.is_set())
            self.assertEqual(response_status, [503])
            self.assertEqual(stop_results, [True])
            self.assertTrue(android_host._HOST_STOPPING)
            self.assertIs(
                app.EngineBridge._ensure_started,
                android_host._ORIGINAL_ENSURE_STARTED,
                "the desktop ensure_started implementation may be restored only after handlers drain",
            )
        finally:
            release_request.set()
            if not stop_finished.is_set():
                android_host.stop("activity-drain")
            request_thread.join(timeout=5)
            stop_thread.join(timeout=5)
            app.Handler.do_GET = original_do_get
            app.ENGINE.close = original_engine_close

    def test_embedded_server_and_uci_engine(self):
        web_root = Path(__file__).resolve().parents[1] / "android/app/src/main/assets/www"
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
