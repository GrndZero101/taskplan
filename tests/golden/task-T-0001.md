# T-0001 Session model

| Field | Value |
| --- | --- |
| Kind | task |
| Status | done |
| Priority | 1 |
| Parent | M-0001 Auth |
| Docs | D-0001 Auth spec |
| Created | 2026-11-20 09:03 UTC |
| Started | 2026-11-20 09:14 UTC |
| Done | 2026-11-20 09:16 UTC |
| Commit | a1b2c3d4e5f6a7b8 |

## Acceptance criteria

- [x] sessions expire after 24h
- [x] a session id is opaque

## Verify

```bash
uv run pytest tests/test_session.py -q
```

## Last verify

**passed** · exit 0 · 1.5s · 2026-11-20 10:00 UTC

```text
3 passed
```

## Linked docs

- D-0001 Auth spec
