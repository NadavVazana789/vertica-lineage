import socket
import threading
import time
import urllib.request
import warnings
import pytest


def _free_port():
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _wait_until_up(base, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            urllib.request.urlopen(base + "/api/health", timeout=0.5)
            return True
        except Exception:
            time.sleep(0.1)
    return False


@pytest.fixture(scope="session")
def live_server(built_artifact):
    import uvicorn
    from vcl.viewer.app import create_app
    from vcl.viewer.repository import ArtifactRepository

    app = create_app(ArtifactRepository(built_artifact))

    # _free_port() picks a port then releases it, so another process could grab
    # it before uvicorn rebinds (TOCTOU). Rather than trust one port, retry the
    # whole bring-up on a fresh port if the server doesn't answer /api/health.
    server = None
    thread = None
    base = None
    last_port = None
    for _attempt in range(5):
        last_port = _free_port()
        config = uvicorn.Config(
            app, host="127.0.0.1", port=last_port, log_level="warning")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{last_port}"
        if _wait_until_up(base):
            break
        # Port likely lost to a race (or bind failed); tear down and try again.
        server.should_exit = True
        thread.join(timeout=5)
    else:
        raise RuntimeError(
            f"live_server did not start after 5 attempts (last port {last_port})")

    yield base

    server.should_exit = True
    thread.join(timeout=5)
    if thread.is_alive():
        warnings.warn("live_server thread did not exit within 5s of shutdown")
