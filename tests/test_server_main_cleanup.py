import signal
import sys
import unittest
from unittest.mock import call, patch

import educational_arrows.server as app


class FakeHTTPServer:
    def __init__(self):
        self.serve_called = False
        self.close_called = False

    def serve_forever(self):
        self.serve_called = True

    def server_close(self):
        self.close_called = True


class TestMainCleanup(unittest.TestCase):
    def test_http_server_closes_and_sigterm_handler_restores_if_engine_close_fails(self):
        server = FakeHTTPServer()
        previous_handler = object()
        with patch.object(sys, "argv", ["educational-arrows.server", "--port", "0"]):
            with patch.object(app, "BoundedThreadingHTTPServer", return_value=server):
                with patch.object(
                    app.ENGINE, "close", side_effect=app.ProcessTerminationError("injected")
                ):
                    with patch("signal.getsignal", return_value=previous_handler):
                        with patch("signal.signal") as set_signal:
                            with self.assertRaisesRegex(app.ProcessTerminationError, "injected"):
                                app.main()

        self.assertTrue(server.serve_called)
        self.assertTrue(server.close_called)
        self.assertEqual(set_signal.call_count, 2)
        self.assertEqual(set_signal.call_args_list[1], call(signal.SIGTERM, previous_handler))


if __name__ == "__main__":
    unittest.main()
