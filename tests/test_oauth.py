import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from devin_mcp_doctor.cli import main


@pytest.fixture
def metadata_server(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    requests, routes = [], {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append((self.path, self.headers.get("Authorization"), self.headers.get("X-API-Key")))
            if self.path in routes:
                body = json.dumps(routes[self.path]).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_error(404)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", routes, requests
        finally:
            server.shutdown()
            thread.join()


def run_check(tmp_path, capsys, url, *args):
    file = tmp_path / ".mcp.json"
    file.write_text(json.dumps({"mcpServers": {"example": {
        "url": url, "transport": "sse",
        "headers": {"Authorization": "Bearer never-send-this", "X-API-Key": "never-send-this"},
    }}}), encoding="utf-8")
    code = main(["--path", str(file), "--json", *args])
    out = capsys.readouterr().out
    assert "never-send-this" not in out
    return code, json.loads(out)["servers"][0]["oauth"]


@pytest.mark.parametrize("auth_path, supported", [
    ("/.well-known/oauth-authorization-server/tenant", True),
    ("/tenant/.well-known/openid-configuration", False),
])
def test_metadata_discovery(tmp_path, capsys, metadata_server, auth_path, supported):
    origin, routes, requests = metadata_server
    resource = origin + "/mcp"
    issuer = origin + "/tenant"
    routes["/.well-known/oauth-protected-resource/mcp"] = {
        "resource": resource, "authorization_servers": [issuer],
    }
    routes[auth_path] = {"issuer": issuer}
    if supported:
        routes[auth_path]["registration_endpoint"] = origin + "/never-post-here"
    code, oauth = run_check(tmp_path, capsys, resource)
    assert code == (0 if supported else 1)
    assert oauth["dcr"] == ("supported" if supported else "not_advertised")
    assert requests[0][0] == "/.well-known/oauth-protected-resource/mcp"
    assert requests[-1][0] == auth_path
    assert all(path.startswith(("/.well-known/", "/tenant/.well-known/"))
               and auth is None and api_key is None for path, auth, api_key in requests)


def test_metadata_unavailable_or_unrelated_is_not_a_dcr_failure(tmp_path, capsys, metadata_server):
    origin, routes, requests = metadata_server
    resource = origin + "/mcp"
    routes["/.well-known/oauth-protected-resource"] = {
        "resource": origin + "/something-else", "authorization_servers": [origin],
    }
    code, oauth = run_check(tmp_path, capsys, resource, "--probe")
    assert code == 0
    assert oauth["dcr"] == "unknown"
    assert [path for path, _, _ in requests] == [
        "/.well-known/oauth-protected-resource/mcp", "/.well-known/oauth-protected-resource",
    ]


@pytest.mark.parametrize("suffix, flags, status", [
    ("/mcp", ("--offline",), "skipped"),
    ("/${MCP_ENV:-mcp}", (), "unknown"),
    ("/mcp?token=never-send-this", (), "unknown"),
])
def test_probes_skip_offline_and_sensitive_urls(tmp_path, capsys, metadata_server, suffix, flags, status):
    origin, _, requests = metadata_server
    code, report = run_check(tmp_path, capsys, origin + suffix, *flags)
    assert code == 0
    assert report["dcr"] == status
    assert requests == []
