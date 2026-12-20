# Usage

With Python 3.9+, Git, and pipx installed, run in PowerShell or WSL:

```text
pipx install git+https://github.com/sumoward/devin-mcp-doctor
devin-mcp-doctor --help
```

Run `devin-mcp-doctor --offline` from the project. It looks for cwd plugin files, project `.devin` settings, and user configs in `%APPDATA%\devin` on Windows or `~/.config/devin` on Linux and macOS (`XDG_CONFIG_HOME` can override the latter). Choose a plugin checkout or config file with `--path`; repeat it for multiple inputs. Installed Desktop plugin cache locations are not assumed.

Use `--json` for scripts. Probes are on by default (`--probe`); use `--offline` for an entirely local check, especially on untrusted configs. `--timeout 3` sets a three-second socket timeout per request.
