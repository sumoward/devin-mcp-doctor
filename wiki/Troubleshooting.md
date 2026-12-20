# Troubleshooting

## A variable is missing or empty

Set it in the shell that launches the agent. Avoid typing a secret into the command line where it can enter shell history. The output suggests masked prompts. For example, in PowerShell 5.1 or newer:

```powershell
$env:MY_MCP_TOKEN = ([pscredential]::new('mcp', (Read-Host -AsSecureString 'MY_MCP_TOKEN'))).GetNetworkCredential().Password
```

Restart the local agent from that environment. Desktop may start the agent with a different environment. A secret set in the Cloud plugin UI is not proof that a local process can access it. PowerShell and WSL are separate environments.

## A server does not advertise dynamic client registration

Register an OAuth client with the provider, including the callback and scope settings Devin requires, then set `DEVIN_MCP_OAUTH_CLIENT_ID` to that ID and use the printed login command. Slack's reported loopback callback was `http://localhost:8765/callback`; check the actual callback for your version and client. Google Productivity needs provider scopes (not the proxy scope aliases) and an empty OAuth resource override. The doctor does not provide a usable OAuth client ID.

If an integration is already connected in Devin Cloud, `devin --cloud` starts a Cloud session where that connection can be used. This does not change local credentials or forward local-only MCP configs.

## OAuth is unknown

Metadata may be unavailable, advertised only in an MCP challenge, malformed, or unrelated to the resource URL. The doctor only uses well-known discovery and does not call the actual MCP endpoint. Check the provider's OAuth docs or run `devin mcp login --help` for your installed CLI's options.
