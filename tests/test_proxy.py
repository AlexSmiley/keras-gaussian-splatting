"""The Vercel proxy has no ML dependencies; exercise it over a real local HTTP server."""

import importlib.util
import json
import threading
from http.server import HTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

spec = importlib.util.spec_from_file_location(
    "proxy", Path(__file__).resolve().parents[1] / "api" / "index.py"
)
proxy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(proxy)


@pytest.fixture()
def server(monkeypatch):
    monkeypatch.setenv("WORKER_URL", "http://127.0.0.1:9")  # nothing listens here
    monkeypatch.setenv("WORKER_TOKEN", "worker-token")
    monkeypatch.setenv("GENERATION_KEY", "generation-key-123")
    httpd = HTTPServer(("127.0.0.1", 0), proxy.handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}/api"
    httpd.shutdown()


def call(url, method="GET", body=None, headers=None):
    req = Request(url, data=body, method=method, headers=headers or {})
    try:
        with urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except HTTPError as e:
        return e.code, json.loads(e.read())


def test_health(server):
    assert call(server) == (200, {"status": "ok", "worker_configured": True})


def test_unknown_paths_are_not_proxied(server):
    assert call(server + "?path=/admin")[0] == 404
    assert call(server + "?path=/jobs/../../etc/passwd")[0] == 404


def test_generation_needs_the_key(server):
    body = json.dumps({"url": "https://youtu.be/abcdefghijk", "authorized": True}).encode()
    assert call(server + "?path=/jobs", "POST", body)[0] == 403
    assert call(server + "?path=/jobs", "POST", body, {"X-Generation-Key": "wrong"})[0] == 403
    # Correct key passes the gate and reaches the (unreachable) worker.
    assert (
        call(server + "?path=/jobs", "POST", body, {"X-Generation-Key": "generation-key-123"})[0]
        == 502
    )
