# Runbook notes (fictional "Ledgerly" service): rotate `LEDGERLY_EXPORT_KEY` after a leak

- key lives in Vault at `secret/ledgerly/export`; nightly export job reads it at start (no hot reload)
- generate: `ledgerctl keys create --scope export --ttl 90d` -> prints key id + secret once
- write to Vault: `vault kv put secret/ledgerly/export key=<secret>`
- restart: `kubectl rollout restart deploy/export-worker -n ledgerly`; wait on `kubectl rollout status deploy/export-worker -n ledgerly`
- verify: `ledgerctl export --dry-run` exits 0
- revoke old: `ledgerctl keys revoke <old-key-id>`, only after verify, else export breaks before the 06:00 run
- danger: revoking first = export down; secret shown once, losing it means redo create
- record: old id, new id, time in incident channel
