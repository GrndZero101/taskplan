# Cancelled dependencies — replaced or dropped: Design

Nov 30, 2026 · @owner · next release · piece 2 of 4 · from api T-0053

## Why

A cancelled dependency counts as unfinished (`transitions.open_dependencies`), so its dependents
can never start without `--force`, and nothing says so until someone tries. It has happened twice:
api T-0016 → T-0017, and devbox T-0002 → T-0011, both fixed by hand
with `tp edit --rm-dep/--add-dep`. "Cancelled" covers two cases tp cannot tell apart: **replaced**
(the work moved; blocking is noise) and **dropped** (the work will never happen; blocking is
useful, since the dependent may no longer make sense). Treating cancelled as done would hide the
second, so tp must ask at cancel time and say clearly afterwards.

**Non-goals:** treating cancelled as satisfied; rewriting `waits_on` entries in other projects;
milestone children (a milestone already accepts cancelled children).

## Approaches

1. **`--replaced-by` on cancel, a check warning, better hints** — chosen (T-0053's suggestions).
2. Treat cancelled as satisfied. Rejected: hides the dropped case.
3. A separate `tp replace` command. Rejected: replacing is a reason to cancel, so it belongs on
   `tp cancel`, and one command keeps the event log readable.

## Design

**`replaced_by` (task field):** `list[str]`, sparse (absent when empty), set only by
`tp cancel --replaced-by` (a cancelled task is final, so it never changes after). Informational, so
no store feature; older `tp` keeps it as an unknown field. `tp show` and task export list it.
`tp check` reports an id in it that does not exist as `dangling-replacement`.

**`tp cancel ID --reason R --replaced-by T-X [--replaced-by T-Y]`**, in one transaction:

1. Each replacement must exist, must not be `ID`, and must not be cancelled: `E_USAGE` naming it.
2. Cancel `ID` as today, recording `replaced_by`.
3. For every open task whose `depends_on` holds `ID`: replace `ID` with the replacements, in place,
   skipping any already there and the dependent itself; add the note
   `dependency T-0016 was cancelled; moved to T-0051, T-0052`. Each is an `edit` event.
4. The whole graph must stay acyclic (`graph.ensure_acyclic`, `E_VALIDATION`), else nothing is
   written.
5. JSON: the cancelled task plus `moved_dependents: [ids]`. Text: one line per moved dependent.

Moving a dependent off an open checkpoint is not a case: only the cancelled `ID` is removed.
Cancelling a checkpoint still needs a person at a terminal, as today.

**`tp cancel` without `--replaced-by`:** unchanged, except that it lists the open dependents in
`dependents: [ids]` and reports a `cancelled-dependency` warning for each, so the person decides
then, not later at `tp start`.

**`tp check` warning `cancelled-dependency`:** an open task depending on a cancelled one. A
warning (exit 0, `data.warnings`), since the dropped case may be deliberate while a decision is
pending. The message names the fix: `tp edit T-0017 --rm-dep T-0016 --add-dep T-0051 ...` when
`replaced_by` is known, else `tp edit T-0017 --rm-dep T-0016`, or cancel T-0017 too.

**Refusal hints:** when `tp start`, `tp done` or `tp approve` refuses with `E_DEPS_NOT_DONE` and a
pending dependency is cancelled, the hint gives that same fix before mentioning `--force`, and
`details.cancelled` lists the cancelled ones.

## Left to the builder

Module layout (one module for replacement and the cancelled-dependency messages); exact wording;
tests following the existing suites.
