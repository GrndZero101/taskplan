# T-0002 OAuth callback

| Field | Value |
| --- | --- |
| Kind | task |
| Status | doing |
| Priority | 2 |
| Parent | M-0001 Auth |
| Depends on | T-0001 (done) |
| Created | 2026-11-20 09:03 UTC |
| Started | 2026-11-20 09:18 UTC |

## Verify

```bash
uv run pytest tests/test_oauth.py
```

## Notes

- 2026-11-20 09:22 UTC — callback route added
- 2026-11-20 09:24 UTC — state param validated
- 2026-11-20 09:26 UTC — tests written
