import json
import os
import re
from pathlib import Path, PureWindowsPath


MANIFESTS = (".devin-plugin/plugin.json", ".claude-plugin/plugin.json", "plugin.json")
MCP_FILES = {".mcp.json", "mcp.json", "mcp_config.json", "mcp_config.local.json"}
SETTINGS_FILES = {"config.json", "config.local.json"}
JSON_STRING = r'"(?:[^"\\]|\\.)*"'
JSONC_TOKEN = re.compile(JSON_STRING + r'|//[^\r\n]*|/\*[\s\S]*?\*/')
TRAILING_COMMA_TOKEN = re.compile(JSON_STRING + r'|,(?=[ \t\r\n]*[}\]])')


def jsonc_loads(text):
    without_comments = JSONC_TOKEN.sub(
        lambda match: " " if match[0].startswith("/") else match[0], text,
    )
    def remove_trailing_comma(match):
        if match[0] == ",":
            previous = match.start() - 1
            while previous >= 0 and without_comments[previous] in " \t\r\n":
                previous -= 1
            if previous >= 0 and without_comments[previous] not in "[{,:":
                return ""
        return match[0]

    without_trailing_commas = TRAILING_COMMA_TOKEN.sub(remove_trailing_comma, without_comments)
    return json.loads(without_trailing_commas)


def user_config_dir():
    if os.name == "nt":
        roaming = os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming"
        return Path(roaming) / "devin"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "devin"


def manifest_candidates(root):
    return (root / name for name in MANIFESTS)


def plugin_layout(manifest):
    if manifest.parent.name == ".devin-plugin":
        return "devin"
    if manifest.parent.name == ".claude-plugin":
        return "claude"
    return "agent"


def declaration_paths(declarations):
    if isinstance(declarations, str):
        return [declarations]
    if isinstance(declarations, list):
        return declarations
    if isinstance(declarations, dict) and isinstance(declarations.get("paths"), list):
        return declarations["paths"]
    return []


def plugin_mcp_path(root, value):
    windows_path = PureWindowsPath(value)
    if Path(value).is_absolute() or windows_path.anchor or ".." in windows_path.parts or value.startswith("~"):
        return None
    try:
        file = (root / value).resolve()
        if file.is_relative_to(root.resolve()):
            return file
    except (ValueError, OSError, RuntimeError):
        pass
    return None


class ConfigScan:
    def __init__(self):
        self.servers = []
        self.errors = []
        self.files = set()
        self.roots = set()

    def error(self, path, message):
        self.errors.append({"source": str(path), "message": message})

    def read(self, path):
        self.files.add(path)
        try:
            data = jsonc_loads(path.read_text(encoding="utf-8-sig"))
        except (ValueError, OSError, RecursionError):
            self.error(path, "could not read a valid JSON object")
            return {}
        if not isinstance(data, dict):
            self.error(path, "expected a JSON object")
            return {}
        return data

    def add_servers(self, path, entries, layout=None, seen=None):
        if not isinstance(entries, dict):
            self.error(path, "expected an MCP server map")
            return
        for name, server in entries.items():
            if seen is not None and name in seen:
                continue
            if not isinstance(server, dict):
                self.error(path, "expected an MCP server object")
                continue
            self.servers.append((path, name, server, layout))
            if seen is not None:
                seen.add(name)

    def config_file(self, path, layout=None, seen=None, allow_bare=False):
        if path in self.files:
            return
        data = self.read(path)
        if "mcpServers" in data:
            self.add_servers(path, data["mcpServers"], layout, seen)
        elif allow_bare or path.name in {".mcp.json", "mcp.json"}:
            self.add_servers(path, data, layout, seen)
        elif path.name not in SETTINGS_FILES and data:
            self.error(path, "expected an mcpServers key")

    def plugin(self, root, manifest=None):
        if root in self.roots:
            return
        self.roots.add(root)
        if manifest is None:
            manifest = next((file for file in manifest_candidates(root) if file.is_file()), None)
        layout = plugin_layout(manifest) if manifest else None
        declarations = self.read(manifest).get("mcpServers", {}) if manifest else {}
        seen = set()
        exclusive = False
        paths = declaration_paths(declarations)
        if isinstance(declarations, dict) and isinstance(declarations.get("paths"), list):
            exclusive = declarations.get("exclusive") is True
        elif isinstance(declarations, dict):
            self.add_servers(manifest, declarations, layout, seen)
            exclusive = bool(declarations)
        elif not isinstance(declarations, (str, list)):
            self.error(manifest, "invalid plugin mcpServers declaration")

        if not exclusive:
            conventional = [root / ".mcp.json"]
            if layout == "agent":
                conventional.append(root / "mcp.json")
            for file in conventional:
                if file.is_file():
                    self.config_file(file, layout, seen)

        for value in paths:
            if not isinstance(value, str) or not value:
                self.error(manifest, "invalid plugin MCP declaration path")
                continue
            file = plugin_mcp_path(root, value)
            if file is None:
                self.error(manifest, "plugin MCP declaration has an invalid or out-of-plugin path")
                continue
            self.config_file(file, layout, seen, allow_bare=True)

    def direct_plugin_context(self, path):
        target = path.resolve()
        for root in path.parents:
            manifest = next((file for file in manifest_candidates(root) if file.is_file()), None)
            if not manifest:
                continue
            layout = plugin_layout(manifest)
            if root == path.parent and (
                path.name == ".mcp.json" or (layout == "agent" and path.name == "mcp.json")
            ):
                return layout, False
            try:
                data = jsonc_loads(manifest.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError, RecursionError):
                continue
            if isinstance(data, dict) and any(
                plugin_mcp_path(root, value) == target
                for value in declaration_paths(data.get("mcpServers")) if isinstance(value, str) and value
            ):
                return layout, True
        return None, False

    def path(self, path):
        if path.is_dir():
            self.tree(path)
        elif path.is_file():
            if path.name == "plugin.json":
                root = path.parent.parent if plugin_layout(path) != "agent" else path.parent
                self.plugin(root, path)
            else:
                layout, declared = self.direct_plugin_context(path)
                self.config_file(path, layout, allow_bare=declared)
        else:
            self.error(path, "path is not a readable file or directory")

    def tree(self, root):
        def walk_error(error):
            self.error(root, "could not scan the directory")

        for directory, subdirs, files in os.walk(root, onerror=walk_error):
            subdirs[:] = sorted(set(subdirs) - {
                ".git", ".claude-plugin", ".devin-plugin", ".venv", "node_modules", "__pycache__",
            })
            path = Path(directory)
            self.plugin(path)
            for file in sorted(set(files) & ((MCP_FILES - {".mcp.json", "mcp.json"}) | SETTINGS_FILES)):
                self.config_file(path / file)

    def defaults(self, cwd, user):
        self.plugin(cwd)
        for parent in (cwd, *cwd.parents):
            folder = parent / ".devin"
            for name in ("mcp_config.local.json", "mcp_config.json", "config.local.json", "config.json"):
                if (folder / name).is_file():
                    self.config_file(folder / name)
        self.plugin(user)
        for name in ("mcp_config.json", "config.json"):
            if (user / name).is_file():
                self.config_file(user / name)
        for folder in (cwd / "plugins", cwd / ".devin" / "plugins", user / "plugins"):
            if folder.is_dir():
                self.tree(folder)
