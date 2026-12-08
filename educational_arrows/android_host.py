"""Android entry points for the bundled local HTTP/UCI service."""
from __future__ import annotations

import os
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

_LOCK = threading.RLock()
_SERVER = None
_THREAD = None
_SERVER_MODULE = None
_DEFAULT_PORT = 18765


def start_server(web_root: str, port: int = _DEFAULT_PORT) -> int:
    """Start one loopback-only server and return its local TCP port."""
    global _SERVER, _THREAD, _SERVER_MODULE
    with _LOCK:
        os.environ["PYCHESS_EMBEDDED_UCI"] = "1"
        from educational_arrows import server as server_module

        _SERVER_MODULE = server_module
        if _SERVER is not None and _THREAD is not None and _THREAD.is_alive():
            return int(_SERVER.server_address[1])

        server_module.WEB_ROOT = Path(web_root).resolve()
        if getattr(server_module.ENGINE, "embedded", False):
            server_module.ENGINE.close()
        server_module.ENGINE = server_module.EngineBridge(embedded=True)

        httpd = ThreadingHTTPServer(("127.0.0.1", int(port)), server_module.Handler)
        httpd.daemon_threads = True
        httpd.block_on_close = False
        thread = threading.Thread(
            target=httpd.serve_forever,
            name="pychess-android-http",
            daemon=True,
        )
        _SERVER = httpd
        _THREAD = thread
        thread.start()
        return int(httpd.server_address[1])


def pause_searches() -> None:
    """Stop CPU-intensive analysis when Android moves the Activity to background."""
    with _LOCK:
        if _SERVER_MODULE is not None:
            _SERVER_MODULE.ENGINE.invalidate()


def stop_server() -> None:
    """Release the local HTTP server and its embedded UCI worker."""
    global _SERVER, _THREAD
    with _LOCK:
        httpd, thread = _SERVER, _THREAD
        _SERVER = None
        _THREAD = None
    if httpd is not None:
        httpd.shutdown()
        httpd.server_close()
    if _SERVER_MODULE is not None:
        _SERVER_MODULE.ENGINE.close()
    if thread is not None and thread is not threading.current_thread():
        thread.join(timeout=2.0)
