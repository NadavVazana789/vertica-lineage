# tests/test_viewer_static.py
from fastapi.testclient import TestClient
from vcl.viewer.repository import ArtifactRepository
from vcl.viewer.app import create_app


def _client(path):
    return TestClient(create_app(ArtifactRepository(path)))


def test_index_served_at_root(built_artifact):
    r = _client(built_artifact).get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "vcl viewer" in r.text.lower()


def test_js_and_css_served(built_artifact):
    c = _client(built_artifact)
    js = c.get("/js/api.js")
    assert js.status_code == 200 and "javascript" in js.headers["content-type"]
    css = c.get("/css/styles.css")
    assert css.status_code == 200 and "css" in css.headers["content-type"]


def test_vendor_cytoscape_served(built_artifact):
    r = _client(built_artifact).get("/vendor/cytoscape.min.js")
    assert r.status_code == 200
    assert len(r.content) > 1000  # a real vendored library, not an empty placeholder


def test_api_still_resolves_under_static_mount(built_artifact):
    r = _client(built_artifact).get("/api/schemas")
    assert r.status_code == 200 and "dw" in r.json()
