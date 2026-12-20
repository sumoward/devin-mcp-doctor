import errno
import json
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from devin_mcp_doctor.cli import main
from devin_mcp_doctor.oauth import connect_address, probe_metadata


@pytest.fixture
def metadata_server():
    requests, routes = [], {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append((self.path, self.headers.get("Authorization"), self.headers.get("X-API-Key")))
            if routes.get(self.path) == "truncated-chunk":
                self.send_response(200)
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                self.wfile.write(b"4\r\n{")
                return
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
    code, oauth = run_check(tmp_path, capsys, resource, "--allow-private-probes")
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
    code, oauth = run_check(tmp_path, capsys, resource, "--probe", "--allow-private-probes")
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
    code, report = run_check(tmp_path, capsys, origin + suffix, "--allow-private-probes", *flags)
    assert code == 0
    assert report["dcr"] == status
    assert requests == []


def test_loopback_http_blocked_by_default(tmp_path, capsys, metadata_server):
    origin, _, requests = metadata_server
    code, report = run_check(tmp_path, capsys, origin + "/mcp")
    assert code == 0
    assert report["dcr"] == "unknown"
    assert requests == []


def test_connect_address_tries_next_address_if_socket_family_is_unsupported(monkeypatch):
    calls = []

    class IPv4Socket:
        def settimeout(self, timeout):
            assert timeout == 1

        def connect(self, address):
            calls.append(address)

    ipv4_socket = IPv4Socket()

    def open_socket(family, socktype, protocol):
        calls.append(family)
        if family == socket.AF_INET6:
            raise OSError(errno.EAFNOSUPPORT, "Address family not supported")
        return ipv4_socket

    monkeypatch.setattr("devin_mcp_doctor.oauth.socket.socket", open_socket)
    ipv4 = ("8.8.8.8", 443)
    addresses = [
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001:4860:4860::8888", 443, 0, 0)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ipv4),
    ]
    assert connect_address(addresses, 1) is ipv4_socket
    assert calls == [socket.AF_INET6, socket.AF_INET, ipv4]


@pytest.mark.parametrize("address", ["10.2.3.4", "169.254.169.254", "::ffff:127.0.0.1"])
def test_private_issuer_dns_result_blocks_connection(monkeypatch, address):
    resource = "https://example.invalid/mcp"
    issuer = "https://issuer.invalid"
    calls = []

    class Response:
        status = 200
        length = 0

        def read(self, limit):
            return json.dumps({"resource": resource, "authorization_servers": [issuer]}).encode()

    class Connection:
        def __init__(self, host, port, timeout):
            calls.append(host)

        def request(self, *args, **kwargs):
            pass

        def getresponse(self):
            return Response()

        def close(self):
            pass

    def resolve(host, port, **kwargs):
        ip = "8.8.8.8" if host == "example.invalid" else address
        return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]

    monkeypatch.setattr("devin_mcp_doctor.oauth.socket.getaddrinfo", resolve)
    monkeypatch.setattr("devin_mcp_doctor.oauth.http.client.HTTPSConnection", Connection)
    assert probe_metadata(resource, 1, allow_private=False) == "unknown"
    assert calls == ["example.invalid"]


def test_truncated_chunk_leaves_a_report(tmp_path, capsys, metadata_server):
    origin, routes, requests = metadata_server
    routes["/.well-known/oauth-protected-resource/mcp"] = "truncated-chunk"
    code, report = run_check(tmp_path, capsys, origin + "/mcp", "--allow-private-probes")
    assert code == 0
    assert report["dcr"] == "unknown"
    assert requests[0][0] == "/.well-known/oauth-protected-resource/mcp"
