# AI Lessons Learned

1. **The plugin schema and CLI config are not the same.** Devin's docs distinguish `.mcp.json`, inline plugin declarations, and scoped `mcp_config.json` files. Research all the formats before deciding what to discover.
2. **A variable's presence is not proof that Desktop can see it.** Windows, WSL, and the already-running Desktop agent can have different environments. Check the process you can inspect and document where that evidence stops.
3. **Missing metadata is not proof of missing DCR.** Model unknown results separately. Only recommend a non-DCR workaround when metadata omits a registration endpoint or when a provider-specific report supports it.
4. **A login template needs provider context.** A Slack client must permit the callback. Google Productivity also needs real Google scope URIs and an empty resource override. A Cloud session uses a Cloud connection; it doesn't repair the local token store.
5. **Redaction is simpler when values never enter reports.** Keep only labels and status in the output model, including in JSON, and test that fake credential values stay out of both outputs and probe headers.
