# Checks

| Check | Results |
| --- | --- |
| Secret reference | `resolves`, `missing`, or `empty`, with the source of resolution. No value is printed. |
| OAuth DCR | `supported` means metadata advertises an endpoint; `not_advertised` means it is absent or the provider is on the known no-DCR list; `unknown` means evidence is insufficient; `skipped` means offline or disabled. |

The tool checks the current shell environment, not Desktop or Cloud account secrets. A nonempty fallback counts as resolved under the doctor's Bash-style default convention; it does not verify Devin's interpolation.

Exit status is 0 unless the tool finds a failed reference, absent config/servers, an unreadable config, or an OAuth provider with no DCR and no configured client ID. Those findings exit 1. CLI argument errors exit 2. Inspect OAuth `unknown` or `skipped` separately if your workflow requires verification.
