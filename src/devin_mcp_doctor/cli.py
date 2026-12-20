import argparse
import json
import math
import os
import re
from pathlib import Path

from .config import ConfigScan, user_config_dir
from .oauth import inspect_oauth


REFERENCE = re.compile(r"\$\{(?:(env):)?([A-Za-z_][A-Za-z0-9_]*)(?::-([^{}]*))?\}")
FIELDS = ("env", "headers", "args", "url", "oauthClientId", "oauthClientSecret", "oauthResource", "oauthScopes")
SERVER_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:/-]*")


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for child in value.values() if isinstance(value, dict) else value:
            yield from strings(child)


def reference_status(match, field, layout):
    native, name, default = match.groups()
    if not native and (
        (layout == "agent" and (name == "PLUGIN_ROOT" or
                                (name == "PLUGIN_DATA" and field in {"env", "args"})))
        or (layout == "claude" and name == "CLAUDE_PLUGIN_ROOT")
    ):
        return "resolves", "plugin runtime"
    value = os.environ.get(name)
    if value:
        return "resolves", "environment"
    if default is not None:
        return ("resolves" if default else "empty"), "default"
    return ("empty" if value == "" else "missing"), "environment"


def env_help(name):
    return {
        "bash": f"read -rsp '{name}: ' {name}; export {name}; printf '\\n'",
        "powershell": (
            f"$env:{name} = ([pscredential]::new('mcp', "
            f"(Read-Host -AsSecureString '{name}'))).GetNetworkCredential().Password"
        ),
    }


def references(server, layout):
    for field in FIELDS:
        found = set()
        for value in strings(server.get(field)):
            for match in REFERENCE.finditer(value):
                name = match[2]
                status, via = reference_status(match, field, layout)
                key = (name, status, via)
                if key in found:
                    continue
                found.add(key)
                item = {"field": field, "variable": name, "status": status, "via": via}
                if status != "resolves":
                    item["commands"] = env_help(name)
                yield item


def client_configured(server, layout):
    value = server.get("oauthClientId")
    if not isinstance(value, str) or not value.strip():
        return False
    matches = list(REFERENCE.finditer(value))
    return ("$" not in REFERENCE.sub("", value)
            and all(reference_status(match, "oauthClientId", layout)[0] == "resolves"
                    for match in matches))


def login_help(name, provider):
    if not SERVER_NAME.fullmatch(name):
        return {}
    prefix = f"devin mcp login '{name}' --oauth-client-id"
    bash = f'{prefix} "$DEVIN_MCP_OAUTH_CLIENT_ID"'
    powershell = f"{prefix} $env:DEVIN_MCP_OAUTH_CLIENT_ID"
    if provider == "google-productivity":
        google = "--scopes 'openid,https://www.googleapis.com/auth/userinfo.email,https://www.googleapis.com/auth/gmail.readonly'"
        bash += f" --oauth-resource '' {google}"
        # Pass the empty value as one argument even under Windows PowerShell 5.1.
        powershell += f" '--oauth-resource=' {google}"
    return {"bash": bash, "powershell": powershell}


def check_server(source, name, server, layout, probe, timeout, allow_private):
    report = {"source": str(source), "server": name, "secrets": list(references(server, layout))}
    failed = any(item["status"] != "resolves" for item in report["secrets"])
    if layout is not None and "oauthClientSecret" in server:
        report["issues"] = ["Devin rejects oauthClientSecret in plugin MCP configs; remove that field."]
        return report, True
    url = server.get("url")
    transport = server.get("transport", server.get("type"))
    if not isinstance(url, str) or transport not in (None, "http", "streamable-http", "sse"):
        return report, failed
    if server.get("disabled") is True:
        report["oauth"] = {"dcr": "skipped", "basis": "disabled server"}
        return report, failed
    status, basis, provider = inspect_oauth(url, probe, timeout, allow_private)
    configured = client_configured(server, layout)
    oauth = report["oauth"] = {"dcr": status, "basis": basis, "client_id_configured": configured}
    if status == "not_advertised" and not configured:
        failed = True
        oauth["commands"] = {
            **login_help(name, provider),
            "cloud": "devin --cloud",
        }
        oauth["note"] = (
            "Set DEVIN_MCP_OAUTH_CLIENT_ID to a provider-registered client ID that permits Devin's "
            "callback, or use a Cloud session if the integration is already connected there."
        )
        if provider == "google-productivity":
            oauth["note"] += (
                " The example requests Gmail read access only. PowerShell needs a Devin version "
                "that accepts --oauth-resource=, or set oauthResource to an empty string in config."
            )
    return report, failed


def terminal(value):
    return json.dumps(value, ensure_ascii=True)


def print_report(report):
    for error in report["errors"]:
        print(f"{terminal(error['source'])}: {error['message']}")
    for entry in report["servers"]:
        print(f"{terminal(entry['server'])} ({terminal(entry['source'])})")
        for issue in entry.get("issues", []):
            print(f"  {issue}")
        if not entry["secrets"]:
            print("  No environment references found in checked fields.")
        for item in entry["secrets"]:
            print(f"  {item['field']}: {item['variable']} {item['status']} ({item['via']})")
            for shell, command in item.get("commands", {}).items():
                print(f"    {shell}: {command}")
        if "oauth" in entry:
            oauth = entry["oauth"]
            print(f"  OAuth DCR: {oauth['dcr']} ({oauth['basis']})")
            if oauth.get("client_id_configured"):
                print("    A pre-registered client ID is configured (not validated).")
            if "note" in oauth:
                print(f"    {oauth['note']}")
            for shell, command in oauth.get("commands", {}).items():
                print(f"    {shell}: {command}")


def positive_timeout(text):
    try:
        result = float(text)
        if math.isfinite(result) and 0 < result <= 60:
            return result
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("timeout must be a number greater than 0 and at most 60")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Preflight local Devin MCP secrets and OAuth.")
    parser.add_argument("--path", action="append", type=Path, help="scan only the given file or tree (repeatable)")
    parser.add_argument("--json", action="store_true", help="emit a JSON report")
    network = parser.add_mutually_exclusive_group()
    network.add_argument("--probe", dest="probe", action="store_true", default=True,
                         help="probe public OAuth metadata without credentials (default)")
    network.add_argument("--offline", dest="probe", action="store_false", help="do not make HTTP requests")
    parser.add_argument("--allow-private-probes", action="store_true",
                        help="allow private HTTPS and loopback HTTP metadata (trusted configs only)")
    parser.add_argument("--timeout", type=positive_timeout, default=3.0, help="per-request socket timeout in seconds")
    args = parser.parse_args(argv)
    scan = ConfigScan()
    if args.path:
        for path in args.path:
            scan.path(path.expanduser().absolute())
    else:
        scan.defaults(Path.cwd(), user_config_dir())
    if not scan.servers and not scan.errors:
        scan.error(".", "no MCP servers found; pass --path to a config file or plugin directory")
    report = {"servers": [], "errors": scan.errors}
    failed = bool(scan.errors)
    for source, name, server, layout in scan.servers:
        entry, problem = check_server(
            source, name, server, layout, args.probe, args.timeout, args.allow_private_probes,
        )
        report["servers"].append(entry)
        failed |= problem
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_report(report)
    return int(failed)
