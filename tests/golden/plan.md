# Plan — taskplan

> Exported 2026-11-21 05:00 UTC · 8 tasks · 1 done · 1 doing · 1 blocked

## Documents

### D-0001 Auth spec

> spec · approved · updated 2026-11-20

Users sign in with OAuth.

#### Scope

- Sessions
- Token refresh

```text
# not a heading
```

## Board

### M-0001 Auth (1/3)

- [x] T-0001 Session model — done 2026-11-20, a1b2c3d
- [ ] T-0002 OAuth callback — **doing** · verify: `uv run pytest tests/test_oauth.py`
  - 2026-11-20 09:22 UTC — callback route added
  - 2026-11-20 09:24 UTC — state param validated
  - 2026-11-20 09:26 UTC — tests written
- [ ] T-0003 Token refresh — blocked: waiting on T-0002
  - 2026-11-20 09:28 UTC — blocked: waiting on T-0002

### M-0002 Billing (0/1)

- [ ] T-0006 Invoices — waiting on T-0002

### Other tasks

- [ ] T-0004 Write README
- [x] ~~T-0005 Old idea~~ — cancelled
  - 2026-11-20 09:30 UTC — cancelled: superseded by T-0002

## Open blockers

- T-0003: waiting on T-0002
