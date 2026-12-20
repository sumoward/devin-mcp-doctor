import json

import pytest

from devin_mcp_doctor.cli import main
from devin_mcp_doctor.config import ConfigScan, jsonc_loads


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.mark.parametrize("as_json", [False, True])
def test_secret_status_without_values(tmp_path, monkeypatch, capsys, as_json):
    monkeypatch.setenv("DOCTOR_PRESENT", "sensitive-env-value")
    monkeypatch.setenv("DOCTOR_EMPTY", "")
    monkeypatch.delenv("DOCTOR_MISSING", raising=False)
    file = write_json(tmp_path / ".mcp.json", {
        "mcpServers": {"example": {
            "url": "https://example.invalid/${DOCTOR_MISSING:-sensitive-url-default}",
            "headers": {
                "Authorization": "Bearer ${DOCTOR_PRESENT}",
                "Other": "${DOCTOR_MISSING}",
                "Literal": "sensitive-literal-header",
            },
            "env": {"KEY": "${env:DOCTOR_EMPTY}"},
            "args": ["${DOCTOR_EMPTY:-sensitive-arg-default}", "${DOCTOR_MISSING:-}"],
            "oauthClientSecret": "sensitive-oauth-secret",
        }},
    })
    args = ["--path", str(file), "--offline"]
    assert main(args + (["--json"] if as_json else [])) == 1
    out, err = capsys.readouterr()
    assert not err
    for secret in ("sensitive-env-value", "sensitive-url-default", "sensitive-literal-header",
                   "sensitive-arg-default", "sensitive-oauth-secret"):
        assert secret not in out + err
    if as_json:
        data = json.loads(out)["servers"][0]
        assert data["oauth"]["dcr"] == "skipped"
        assert [(item["field"], item["variable"], item["status"], item["via"]) for item in data["secrets"]] == [
            ("env", "DOCTOR_EMPTY", "empty", "environment"),
            ("headers", "DOCTOR_PRESENT", "resolves", "environment"),
            ("headers", "DOCTOR_MISSING", "missing", "environment"),
            ("args", "DOCTOR_EMPTY", "resolves", "default"),
            ("args", "DOCTOR_MISSING", "empty", "default"),
            ("url", "DOCTOR_MISSING", "resolves", "default"),
        ]
    else:
        assert "headers: DOCTOR_MISSING missing" in out
        assert "env: DOCTOR_EMPTY empty" in out
        assert "url: DOCTOR_MISSING resolves (default)" in out
        assert "$env:DOCTOR_MISSING = ([pscredential]::new" in out
        assert "Read-Host -AsSecureString 'DOCTOR_MISSING'" in out
        assert "export DOCTOR_MISSING" in out


def test_known_provider_guidance_offline(tmp_path, capsys):
    file = write_json(tmp_path / ".mcp.json", {"mcpServers": {
        "my-slack": {"url": "https://mcp.slack.com/mcp"},
        "my-google": {"url": "https://google-mcp.devin.ai/mcp"},
        "configured": {"url": "https://mcp.slack.com/mcp", "oauthClientId": "do-not-print-this-id"},
        "coincidental": {"url": "https://example.invalid/mcp"},
    }})
    assert main(["--path", str(file), "--offline", "--json"]) == 1
    out = capsys.readouterr().out
    assert "do-not-print-this-id" not in out
    slack, google, configured, other = [entry["oauth"] for entry in json.loads(out)["servers"]]
    assert slack["dcr"] == "not_advertised"
    assert slack["basis"] == "known provider"
    assert slack["commands"]["bash"] == 'devin mcp login \'my-slack\' --oauth-client-id "$DEVIN_MCP_OAUTH_CLIENT_ID"'
    assert slack["commands"]["cloud"] == "devin --cloud"
    assert "--oauth-resource '' --scopes" in google["commands"]["bash"]
    assert "'--oauth-resource=' --scopes" in google["commands"]["powershell"]
    assert configured["client_id_configured"] is True
    assert "commands" not in configured
    assert other["dcr"] == "skipped"


def test_default_discovery(tmp_path):
    cwd, user = tmp_path / "project", tmp_path / "user"
    source = write_json(cwd.parent / ".devin" / "mcp_config.json", {"mcpServers": {"parent": {}}})
    dotmcp = write_json(cwd / ".mcp.json", {"mcpServers": {"cwd": {}}})
    legacy = write_json(user / "config.json", {"mcpServers": {"legacy": {}}})
    plugin = write_json(user / "plugins" / "org" / "plugin" / ".devin-plugin" / "plugin.json", {
        "name": "doc-plugin", "mcpServers": {"plugin": {}},
    })
    scan = ConfigScan()
    scan.defaults(cwd, user)
    assert not scan.errors
    assert [(file, name) for file, name, _, _ in scan.servers] == [
        (dotmcp, "cwd"), (source, "parent"), (legacy, "legacy"), (plugin, "plugin"),
    ]


@pytest.mark.parametrize("declaration", [
    "cfg/mcp.json",
    ["cfg/mcp.json"],
    {"paths": ["cfg/mcp.json"], "exclusive": True},
    {"inline": {}},
])
def test_manifest_sources_and_precedence(tmp_path, declaration):
    root = tmp_path / "plugin"
    manifest = write_json(root / ".devin-plugin" / "plugin.json", {"mcpServers": declaration})
    write_json(root / ".claude-plugin" / "plugin.json", {"mcpServers": {"ignored-manifest": {}}})
    write_json(root / ".mcp.json", {"mcpServers": {"duplicate": {"command": "first"}}})
    write_json(root / "cfg/mcp.json", {"duplicate": {"command": "second"}, "other": {}})
    write_json(root / "mcp.json", {"ignored-root-file": {}})
    scan = ConfigScan()
    scan.path(manifest)
    assert not scan.errors
    servers = {name: server for _, name, server, _ in scan.servers}
    if isinstance(declaration, dict) and "inline" in declaration:
        assert servers == {"inline": {}}
    else:
        assert servers == {"duplicate": {
            "command": "second" if isinstance(declaration, dict) else "first",
        }, "other": {}}


def test_disallow_manifest_paths_outside_plugin(tmp_path, capsys):
    write_json(tmp_path / "untrusted.json", {"mcpServers": {"not-read": {}}})
    manifest = write_json(tmp_path / "plugin" / ".devin-plugin" / "plugin.json", {
        "mcpServers": ["../untrusted.json", "C:\\other\\untrusted.json"],
    })
    assert main(["--path", str(manifest), "--offline", "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert len(data["errors"]) == 2
    assert not data["servers"]


def test_agent_plugin_root_and_data_are_runtime_values(tmp_path, capsys):
    write_json(tmp_path / "plugin.json", {"name": "doc-plugin"})
    write_json(tmp_path / "mcp.json", {"mcpServers": {
        "local": {"command": "python", "args": ["${PLUGIN_ROOT}/script.py", "${PLUGIN_DATA}"]},
    }})
    assert main(["--path", str(tmp_path), "--offline", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [(item["variable"], item["via"]) for item in data["servers"][0]["secrets"]] == [
        ("PLUGIN_ROOT", "plugin runtime"), ("PLUGIN_DATA", "plugin runtime"),
    ]


def test_bad_and_empty_config_errors_are_sanitized(tmp_path, capsys):
    file = tmp_path / ".mcp.json"
    file.write_text('{"Authorization": "do-not-print-this" broken}', encoding="utf-8")
    assert main(["--path", str(file), "--json"]) == 1
    out = capsys.readouterr().out
    assert json.loads(out)["errors"][0]["message"] == "could not read a valid JSON object"
    assert "do-not-print-this" not in out
    write_json(file, {"mcpServers": {}})
    assert main(["--path", str(file), "--json"]) == 1
    assert "no MCP servers found" in capsys.readouterr().out


def test_jsonc_configs_preserve_strings(tmp_path):
    file = tmp_path / "mcp_config.json"
    file.write_text(r'''
    {
      // configuration
      "mcpServers": {
        /* keep the URL and comment-like text in the string */
        "example": {"url": "https://example.invalid/mcp", "args": ["say \"/*,]*/\"",],},
      },
    }
    ''', encoding="utf-8")
    scan = ConfigScan()
    scan.path(file)
    assert not scan.errors
    assert scan.servers == [(file, "example", {
        "url": "https://example.invalid/mcp", "args": ['say "/*,]*/"'],
    }, None)]


@pytest.mark.parametrize("source", [
    '{"args": [,]}',
    '{"headers": {/* comment */ ,}}',
    '{"args": [, "value"]}',
    '{"args": ["value",,]}',
])
def test_jsonc_rejects_commas_without_a_preceding_value(source):
    with pytest.raises(json.JSONDecodeError):
        jsonc_loads(source)


def test_plugin_oauth_secret_is_a_failure_even_if_resolved(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PLUGIN_SECRET", "do-not-print-plugin-secret")
    server = {"oauthClientSecret": "${PLUGIN_SECRET}", "url": "https://example.invalid"}
    manifest = write_json(tmp_path / ".devin-plugin" / "plugin.json", {"mcpServers": {"plugin": server}})
    assert main(["--path", str(manifest), "--offline", "--json"]) == 1
    out = capsys.readouterr().out
    entry = json.loads(out)["servers"][0]
    assert entry["secrets"][0]["status"] == "resolves"
    assert "Devin rejects oauthClientSecret" in entry["issues"][0]
    assert "do-not-print-plugin-secret" not in out

    config = write_json(tmp_path / "standalone" / "mcp_config.json", {"mcpServers": {"standalone": server}})
    assert main(["--path", str(config), "--offline"]) == 0


@pytest.mark.parametrize("wrapped", [False, True])
def test_direct_scan_of_declared_nested_plugin_config(tmp_path, capsys, wrapped):
    write_json(tmp_path / "plugin.json", {"mcpServers": {"paths": ["cfg/nested.json"], "exclusive": True}})
    write_json(tmp_path / ".mcp.json", {"ignore-me": {}})
    entries = {"nested": {"command": "test", "args": ["${PLUGIN_ROOT}"]}}
    target = write_json(tmp_path / "cfg" / "nested.json", {"mcpServers": entries} if wrapped else entries)
    assert main(["--path", str(target), "--offline", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert [entry["server"] for entry in report["servers"]] == ["nested"]
    assert report["servers"][0]["secrets"][0]["via"] == "plugin runtime"
