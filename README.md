# Devin MCP Doctor

Preflight local Devin CLI and Desktop MCP configs before starting a session or trying OAuth login. The doctor reports whether referenced variables resolve and whether remote OAuth metadata advertises dynamic client registration (DCR). It is a standalone, read-only CLI: no Devin install is required to run the checks.

## Install

Requires Python 3.9 or newer, Git, and [pipx](https://pipx.pypa.io/stable/installation/). Install pipx with the commands below if it isn't already available. After `ensurepath`, open a new shell if needed.

**Windows PowerShell**

```powershell
py -m pip install --user pipx
py -m pipx ensurepath
py -m pipx install git+https://github.com/sumoward/devin-mcp-doctor
devin-mcp-doctor --help
devin-mcp-doctor --path .\.mcp.json --offline
```

**WSL, Linux, or macOS (Bash)**

```bash
pipx ensurepath
pipx install git+https://github.com/sumoward/devin-mcp-doctor
devin-mcp-doctor --help
devin-mcp-doctor --path ./.mcp.json --offline
```

On Ubuntu/WSL, install pipx with `sudo apt install pipx` where available; on macOS with Homebrew, use `brew install pipx`. Install and run the doctor **in the same OS and shell environment as the local agent**: WSL and Windows have separate process environments and home directories. If the repo is still under review, install from a checkout with `pipx install .` or append `@devin/mcp-doctor-initial` to the Git URL.

## Run

```text
devin-mcp-doctor
devin-mcp-doctor --path path/to/plugin --path path/to/other/.mcp.json --json --offline
devin-mcp-doctor --path path/to/trusted/plugin --probe --timeout 3
```

- By default, the doctor checks `.mcp.json` and the plugin manifest in the working directory, documented `.devin` configs in the working directory and its parents, and user configs under `%APPDATA%\devin` (Windows) or `~/.config/devin` (macOS/Linux/WSL). On non-Windows platforms it also honors `XDG_CONFIG_HOME` when set.
- It looks in conventional `plugins/` and `.devin/plugins/` under the working directory, and `plugins/` under the user config directory. These are **doctor discovery conventions**, not verified Devin plugin cache locations. For an installed or uploaded plugin, point `--path` at its local source/checkout, manifest, or MCP file instead. The standard Desktop plugin cache and account secret store are not assumed or read. `--path` replaces default discovery and can be repeated; a directory is searched recursively.
- For plugin discovery, it supports Devin, Claude, and Agent Plugins layouts, inline servers, declared MCP files, and conventional root MCP files. It audits discovered definitions, not Devin's effective settings across project/user scopes. If a server occurs in multiple scopes, compare the source paths with `devin mcp list`.
- Secret checks read **only the doctor's process environment** and report `resolves`, `empty`, or `missing` for references in `env`, `headers`, `args`, `url`, and OAuth fields. `${VAR}` is the documented plugin syntax; `${env:VAR}` is supported in Devin CLI config. The doctor also understands Bash-style `${VAR:-default}` as a local preflight convention, not a guarantee that Devin interpolates it. It does not read `${file:...}`, the Desktop agent's environment, or a Cloud secret store. Report output never includes the values of variables, defaults, credentials, or HTTP responses. It includes source paths, server names, and variable names; review these identifiers before sharing.
- HTTP probes are on by default. They make unauthenticated GET requests for well-known metadata only; there is no login, token read, DCR POST, server execution, or configuration write. The probe never substitutes environment variables in URLs, sends configured headers, uses embedded URL credentials, forwards query strings, or follows redirects. It may contact authorization servers on a different origin as advertised by the resource metadata. Literal URL path segments are used for path-specific discovery; use `--offline` for untrusted config or URLs with secrets embedded in paths. `--timeout` sets the per-request socket timeout in seconds (default 3).
- Probes connect directly over HTTPS to public addresses by default (no proxy). For a trusted private server, `--allow-private-probes` permits non-public HTTPS and loopback HTTP. A public HTTPS resource cannot redirect discovery to HTTP.
- A supported registration endpoint is **advertised**, not validated. Missing or unusable metadata is `unknown`, not proof that a server lacks DCR. Known Slack and Google Productivity hosts are flagged even offline, based on the linked reports.

Exit codes: **0** no confirmed problem (may include `unknown` or `skipped`); **1** missing/empty reference, no servers, config error, a plugin declaring a forbidden OAuth client secret, or DCR not advertised with no configured client ID; **2** invalid command-line arguments. `--json` writes a report with `servers` and `errors` arrays.

### Fix what the doctor reports

For a missing variable, use the emitted masked prompt in the shell that launches Devin (Bash or PowerShell 5.1+). A Desktop agent launched from another process or already running may not inherit that variable. A successful local shell check does not verify Desktop or Cloud secret injection.

For non-DCR servers, the doctor prints `devin mcp login <name> --oauth-client-id ...` templates for Bash and PowerShell. Set `DEVIN_MCP_OAUTH_CLIENT_ID` to a client ID approved for the provider and Devin's callback; the doctor does not ship an ID or promise that a provider lets you register one. For Google Productivity the local Gmail read example includes the provider's scope and resource overrides. The Cloud fallback is `devin --cloud` after connecting the integration in the web app. It starts a **Cloud session**, not a local login, and does not activate a local-only MCP config.

## Verify or contribute

```bash
python -m pip install ".[test]"
python -m pytest -q
devin-mcp-doctor --path examples/.mcp.json --offline
```

The sample is intentionally unhealthy without `EXAMPLE_MCP_TOKEN` and includes Slack's no-DCR guidance. See [wiki/Home.md](wiki/Home.md) for the source guide pages.

Sources: [Devin MCP config](https://docs.devin.ai/cli/extensibility/mcp/configuration), [CLI config locations](https://docs.devin.ai/cli/reference/configuration/config-file), [Devin plugin layouts](https://docs.devin.ai/cli/extensibility/plugins/overview), [Devin Cloud CLI](https://docs.devin.ai/cli/cloud), [Slack DCR report](https://github.com/CognitionAI/devin-cli/issues/96), [local plugin secrets report](https://github.com/CognitionAI/devin-cli/issues/94), and [Google Productivity DCR report](https://github.com/CognitionAI/devin-marketplace/issues/217). The doctor follows well-known discovery from [RFC 9728](https://www.rfc-editor.org/rfc/rfc9728) and [RFC 8414](https://www.rfc-editor.org/rfc/rfc8414), with OIDC discovery fallback.

This repo is not a Devin Marketplace submission. A submission would need a Devin plugin manifest, a skill explaining the install and safe invocation, verification in Devin CLI/Desktop, and review under the Marketplace contribution guidelines.
