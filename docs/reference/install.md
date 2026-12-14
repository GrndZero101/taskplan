# Installing it

Putting `tp` on your PATH, upgrading and uninstalling it.

## Installing it

`uv run tp` works inside this project. To put `tp` on your PATH
everywhere, in an isolated environment of its own:

```bash
uv tool install .                         # a snapshot of this checkout
uv tool install --editable .              # while developing: source edits apply at once
uv tool install git+https://github.com/<owner>/<repo>           # for anyone, from git
uv tool install git+https://github.com/<owner>/<repo>@v0.3.1    # a tagged release
uv tool update-shell                      # once, if uv warns its bin directory is not on PATH
```

The command lands in `uv tool dir --bin`. uv manages the tool by its package name,
`taskplan`:

```bash
uv tool upgrade taskplan
uv tool uninstall taskplan
```

An upgrade rebuilds from where the tool was installed — this checkout or the git URL — so after
pulling or editing, it picks up both the new code and the new version.
