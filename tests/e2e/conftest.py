import socket
import threading
import time
import urllib.request
import pytest


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="session")
def live_server(built_artifact):
    import uvicorn
    from vcl.viewer.app import create_app
    from vcl.viewer.repository import ArtifactRepository

    app = create_app(ArtifactRepository(built_artifact))
    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            urllib.request.urlopen(base + "/api/health", timeout=0.5)
            break
        except Exception:
            time.sleep(0.1)
    else:
        raise RuntimeError("live_server did not start in time")

    yield base
    server.should_exit = True
    thread.join(timeout=5)
