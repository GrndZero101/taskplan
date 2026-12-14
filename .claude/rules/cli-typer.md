# typer CLI rules

What this project's stack adds to the Python rules in `CLAUDE.md`. They are loaded with it, at the
same priority, and the same gate enforces them. How to do each thing is in the **python-cli-typer**
skill; this file is only what must hold.

## Patches

The sanctioned patches. A command's end-to-end test through `main` replaces `<module>.build_client`,
or a TUI command's `<module>.run_screen`, with `monkeypatch.setattr` — the one thing each command
builds rather than takes as a parameter. Patch nothing else. The one exception is template
machinery: the wiring test in `tests/test_config.py` replaces `config.Settings` to see what
`load_settings` passes it. It feeds every field a placeholder string, which the real model would
reject. Do not copy it into a project's own tests.

## Docstrings

A command's docstring is its `--help`: a summary line, perhaps a paragraph, and no `Args:`,
`Returns:` or `Raises:` section, all of which typer would print. Its parameters are documented by
`help=` in their annotations. `tools/check_conventions.py` knows a command by its shape — it
returns `None`, and takes `ctx: typer.Context` first or declares a `typer.Option` or
`typer.Argument` — and asks it for no sections; a helper that takes a `Context` and returns a value
is not a command and documents itself in full. ruff's
`DOC501` cannot tell a command apart, so a command that raises carries
`# noqa: DOC501 - a command's docstring is its --help` after its docstring's closing quotes.

## What is mechanically enforced

| Rule | Enforced by |
|---|---|
| An HTTP client comes from `build_client`, never a bare `httpx.Client()` | `tools/check_conventions.py` `raw-httpx-client` |
| Tests replace the network with `httpx.MockTransport`, never by patching httpx | `tools/check_conventions.py` `patched-httpx` |
| typer parameters use `Annotated`, never `= typer.Option(...)` | `tools/check_conventions.py` `typer-default` |
| A command's docstring carries no sections | `tools/check_conventions.py` exempts it from `missing-*-section`; `# noqa: DOC501` by hand |
