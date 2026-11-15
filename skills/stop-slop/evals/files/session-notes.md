# Session notes (fictional `sync-worker` service)

- symptom: `sync-worker` p95 lag 40s -> 9min after deploy 412; queue depth flat
- root cause: batch-ack path the 412 refactor introduced acks pre-commit; on commit failure the redelivery the broker schedules hits the dedupe cache (TTL 10min) -> message dropped until TTL expiry
- fix: ack post-commit in `BatchConsumer.flush()`; dedupe key now includes attempt id
- rejected: shrinking dedupe TTL to 30s (reopens duplicate-charge window the cache exists to close)
- verified: `test_flush_ack_after_commit` + `test_redelivery_not_deduped` green; replayed 2k-msg capture from 11-03 incident locally, 0 drops
- not verified: prod-shaped load; broker failover path untouched by tests
- follow-up: alert on redelivery-then-dedupe-hit counter (does not exist yet)
