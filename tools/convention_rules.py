"""The rules behind `check_conventions.py`: CLAUDE.md conventions that no Astral linter checks.

Each rule is a function from a parsed module to `Hit`s, and each hit's message names the fix, not
just the violation. What is particular to one hit — the names involved — goes in its `detail`, so
the advice itself is identical across hits and the report can print it once. A line opts out of one rule with `# noqa: <rule-id>` — several ids may be
listed, separated by commas — and the comment beside it should say why.

| Rule id | Flags |
|---|---|
| `nested-def` | a `def` inside a function, unless that function returns it |
| `nested-class` | a `class` inside a function |
| `complex-comprehension` | a comprehension with more than one `for`, or one inside another |
| `raise-from-none` | `raise ... from None` |
| `dynamic-attribute` | `getattr`, `setattr` or `delattr` with a computed attribute name |
| `missing-main-guard` | a module that defines `main` with no `if __name__ == "__main__":` |
| `raw-httpx-client` | an httpx client, or an `httpx.get`-style call, built outside `build_client` |
| `patched-httpx` | `patch`, `patch.object` or `setattr` aimed at httpx itself |
| `silent-exit` | an exit raised from an `except` that never reports the exception it caught |
| `typer-default` | `typer.Option(...)` or `typer.Argument(...)` as a parameter's default |
| `imported-all` | an `__all__` outside `__init__.py` that names only imported names |
| `missing-args-section` | a public function with parameters whose docstring has no `Args:` |
| `missing-returns-section` | a public function that returns a value, with no `Returns:` |
| `missing-yields-section` | a public generator that yields values, with no `Yields:` |

The three section rules come from `docstring_sections.py`, which says what counts as public, as
returning a value and as a typer command. They skip test modules, as ruff's `D` rules do.
"""

import ast
import dataclasses
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TypeGuard

from docstring_sections import missing_sections

FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
DYNAMIC_ATTRIBUTE_CALLS = frozenset({"getattr", "setattr", "delattr"})
ATTRIBUTE_NAME_ARG = 1  # getattr(obj, name, ...): the name is the second positional argument
NOQA_MARK = "# noqa:"
NOQA_SEPARATORS = re.compile(r"[,\s]+")
HTTPX_CLIENTS = frozenset({"Client", "AsyncClient"})
# httpx's module-level shortcuts, each of which builds a throwaway client with the defaults.
HTTPX_SHORTCUTS = frozenset({
    "get",
    "post",
    "put",
    "patch",
    "delete",
    "head",
    "options",
    "request",
    "stream",
})
CLIENT_FACTORY = "build_client"
PATCHERS = frozenset({"patch", "object", "setattr"})
EXIT_EXCEPTIONS = frozenset({"Exit", "Abort", "SystemExit"})
TYPER_PARAMETERS = frozenset({"Option", "Argument"})
# A package's `__init__.py` re-exports what it imports; that is what its `__all__` is for.
PACKAGE_INIT = "__init__.py"
TESTS_DIRECTORY = "tests"
TEST_PREFIX = "test_"
CONFTEST = "conftest.py"
# The section rules' advice, by section. Each says what to write, and the case it exempts.
SECTION_RULES = {
    "Args": (
        "missing-args-section",
        "A public function documents its parameters in an `Args:` section (Google style, D23): "
        "a line `Args:`, then one indented `name: What it is.` per parameter, `self` and `cls` "
        "excepted; ruff's D417 then keeps the list complete. A typer command is exempt, since "
        "its docstring is its `--help`: one that returns `None` and takes `ctx: typer.Context` "
        "first or declares a `typer.Option` or `typer.Argument`.",
    ),
    "Returns": (
        "missing-returns-section",
        "A public function that returns a value documents it in a `Returns:` section, even when "
        'the summary already starts with "Return" (D23): a line `Returns:`, then one indented '
        "line saying what comes back. It returns a value when its return annotation is anything "
        "but `None`, `NoReturn` or `Never`. A property is exempt.",
    ),
    "Yields": (
        "missing-yields-section",
        "A public generator documents what it yields in a `Yields:` section, even when the "
        'summary already starts with "Yield" (D23): a line `Yields:`, then one indented line '
        "saying what each item is. A generator that yields only `None`, as a context manager "
        "does, is exempt.",
    ),
}


@dataclasses.dataclass(frozen=True)
class Hit:
    """One rule violation in a module, before it is tied to a file."""

    line: int
    rule: str
    message: str
    detail: str = ""


@dataclasses.dataclass(frozen=True)
class Finding:
    """One rule violation in a file."""

    path: Path
    line: int
    rule: str
    message: str
    detail: str = ""


def _returned_names(func: FunctionNode) -> set[str]:
    """Names the function returns directly, e.g. `return wrapper`.

    These are the decorator and factory patterns, where a nested def is the point.

    Args:
        func: The function whose `return` statements to read.

    Returns:
        The returned bare names; empty when it returns none.
    """
    returned: set[str] = set()
    for node in ast.walk(func):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Name):
            returned.add(node.value.id)
    return returned


def _nested_def_hit(child: FunctionNode, enclosing: FunctionNode) -> Hit | None:
    """Return a hit for `child` unless `enclosing` returns it."""
    if child.name in _returned_names(enclosing):
        return None
    message = (
        "Move it to module level and pass what it needs as arguments; where it is handed over as "
        "a callback, bind those arguments with `functools.partial(helper, value)`. A nested def "
        "cannot be breakpointed by name or called from pdb, and its closure is invisible in the "
        "debugger. Return a nested def only from a decorator or factory whose whole job is the "
        "closure; a test handler is neither."
    )
    detail = f"`{child.name}` is defined inside `{enclosing.name}`."
    return Hit(child.lineno, "nested-def", message, detail)


def _nested_class_hit(child: ast.ClassDef, enclosing: FunctionNode) -> Hit:
    """Return the hit for a class defined inside a function."""
    message = (
        "Move it to module level: a class built per call is a new type each time, which breaks "
        "`isinstance` and pickling."
    )
    detail = f"class `{child.name}` is defined inside `{enclosing.name}`."
    return Hit(child.lineno, "nested-class", message, detail)


class _ScopeScanner:
    """Walks a module tracking the nearest enclosing function, for the two scope rules.

    Deliberately not `ast.walk`: that would report a triply-nested def once per ancestor instead
    of once against its immediate parent.
    """

    def __init__(self) -> None:
        self.hits: list[Hit] = []

    def walk(self, node: ast.AST, enclosing: FunctionNode | None) -> None:
        """Recurse into `node`, recording definitions nested inside `enclosing`.

        Args:
            node: The node whose children to visit.
            enclosing: The nearest function around `node`, or None at module level.
        """
        for child in ast.iter_child_nodes(node):
            if isinstance(child, FunctionNode):
                self._record_def(child, enclosing)
                self.walk(child, child)
            elif isinstance(child, ast.ClassDef):
                if enclosing is not None:
                    self.hits.append(_nested_class_hit(child, enclosing))
                # A method is not a nested function: reset the enclosing scope.
                self.walk(child, None)
            else:
                self.walk(child, enclosing)

    def _record_def(self, child: FunctionNode, enclosing: FunctionNode | None) -> None:
        """Record `child` if it is a nested def that is not returned."""
        if enclosing is None:
            return
        hit = _nested_def_hit(child, enclosing)
        if hit is not None:
            self.hits.append(hit)


def scope_hits(tree: ast.Module) -> list[Hit]:
    """Return `nested-def` and `nested-class` hits.

    Args:
        tree: The parsed module.

    Returns:
        The hits, in the order the scan found them.
    """
    scanner = _ScopeScanner()
    scanner.walk(tree, None)
    return scanner.hits


def _comprehension_problem(node: ast.AST) -> str | None:
    """Describe what makes `node` too complex to inspect, or None if it is fine.

    Args:
        node: Any node; only a comprehension can be too complex.

    Returns:
        The description, or None.
    """
    if not isinstance(node, COMPREHENSIONS):
        return None
    if len(node.generators) > 1:
        return f"comprehension with {len(node.generators)} `for` clauses"
    for inner in ast.walk(node):
        if inner is not node and isinstance(inner, COMPREHENSIONS):
            return "comprehension containing another comprehension"
    return None


def comprehension_hits(tree: ast.Module) -> list[Hit]:
    """Return `complex-comprehension` hits, reporting only the outermost of a nested set.

    Args:
        tree: The parsed module.

    Returns:
        The hits; empty when no comprehension is too complex.
    """
    hits: list[Hit] = []
    pending: list[ast.AST] = [tree]
    while pending:
        node = pending.pop()
        problem = _comprehension_problem(node)
        if problem is None:
            pending.extend(ast.iter_child_nodes(node))
            continue
        message = (
            "Write an explicit loop with named intermediates, so a breakpoint inside it has "
            "values to inspect."
        )
        line = getattr(node, "lineno", 0)
        hits.append(Hit(line, "complex-comprehension", message, f"{problem}."))
    return hits


def raise_hits(tree: ast.Module) -> list[Hit]:
    """Return `raise-from-none` hits.

    Args:
        tree: The parsed module.

    Returns:
        The hits; empty when no raise discards its cause.
    """
    message = (
        "`raise ... from None` discards the exception that caused this one. Bind it with "
        "`except SomeError as exc` and `raise ... from exc`: its traceback says where it started."
    )
    hits: list[Hit] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Raise):
            continue
        if isinstance(node.cause, ast.Constant) and node.cause.value is None:
            hits.append(Hit(node.lineno, "raise-from-none", message))
    return hits


def _dynamic_attribute_call(node: ast.AST) -> str | None:
    """Return the builtin's name if `node` calls it with a computed attribute name."""
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
        return None
    if node.func.id not in DYNAMIC_ATTRIBUTE_CALLS or len(node.args) <= ATTRIBUTE_NAME_ARG:
        return None
    name = node.args[ATTRIBUTE_NAME_ARG]
    if isinstance(name, ast.Constant) and isinstance(name.value, str):
        return None
    return node.func.id


def attribute_hits(tree: ast.Module) -> list[Hit]:
    """Return `dynamic-attribute` hits.

    Args:
        tree: The parsed module.

    Returns:
        The hits; empty when every attribute name is a literal.
    """
    hits: list[Hit] = []
    for node in ast.walk(tree):
        builtin = _dynamic_attribute_call(node)
        if builtin is None:
            continue
        message = (
            "Name the attribute in the code, or dispatch through an explicit dict of functions: "
            "grep and breakpoints cannot follow a name built at runtime."
        )
        detail = f"`{builtin}` with a computed attribute name."
        hits.append(Hit(getattr(node, "lineno", 0), "dynamic-attribute", message, detail))
    return hits


def _is_main_guard(node: ast.stmt) -> bool:
    """Return whether `node` is `if __name__ == "__main__":`, written either way round."""
    if not isinstance(node, ast.If) or not isinstance(node.test, ast.Compare):
        return False
    operands = [node.test.left, *node.test.comparators]
    names = {operand.id for operand in operands if isinstance(operand, ast.Name)}
    values = {operand.value for operand in operands if isinstance(operand, ast.Constant)}
    return names == {"__name__"} and values == {"__main__"}


def main_guard_hits(tree: ast.Module) -> list[Hit]:
    """Return a `missing-main-guard` hit if the module defines `main` but cannot run it.

    Args:
        tree: The parsed module.

    Returns:
        At most one hit; empty when there is no `main` or it has a guard.
    """
    main_def = None
    for node in tree.body:
        if isinstance(node, FunctionNode) and node.name == "main":
            main_def = node
    if main_def is None or any(_is_main_guard(node) for node in tree.body):
        return []
    message = (
        'this module defines `main` but has no `if __name__ == "__main__":` block. Add one at '
        "the bottom calling `sys.exit(main())`, so the module runs standalone and under a debugger."
    )
    return [Hit(main_def.lineno, "missing-main-guard", message)]


@dataclasses.dataclass(frozen=True)
class ImportedNames:
    """How a module refers to another: the names bound to that module, and to its members."""

    modules: frozenset[str]
    members: dict[str, str]  # local name -> the attribute it was imported as


def imported_names(tree: ast.Module, module: str) -> ImportedNames:
    """Collect `import httpx [as h]` and `from httpx import Client [as C]` bindings of `module`.

    Args:
        tree: The parsed module.
        module: The module whose bindings to collect.

    Returns:
        The names bound to the module and to its members; both empty if it is not imported.
    """
    modules: set[str] = set()
    members: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            aliases = [alias for alias in node.names if alias.name == module]
            modules.update(alias.asname or module for alias in aliases)
        elif isinstance(node, ast.ImportFrom) and node.module == module:
            members.update({alias.asname or alias.name: alias.name for alias in node.names})
    return ImportedNames(frozenset(modules), members)


def _module_attribute(node: ast.expr, names: ImportedNames) -> str | None:
    """Return the attribute `node` names, as `httpx.Client` or an imported `Client`."""
    if isinstance(node, ast.Name):
        return names.members.get(node.id)
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return node.attr if node.value.id in names.modules else None
    return None


def _rooted_in_httpx(node: ast.expr, names: ImportedNames) -> bool:
    """Return whether `node` is httpx or something reached from it, e.g. `httpx.Client.get`."""
    root = node
    while isinstance(root, ast.Attribute):
        root = root.value
    if not isinstance(root, ast.Name):
        return False
    return root.id in names.modules or root.id in names.members


def _calls_outside(tree: ast.Module, factory: str) -> Iterator[ast.Call]:
    """Yield every call in `tree` that is not inside a function named `factory`."""
    pending: list[ast.AST] = [tree]
    while pending:
        node = pending.pop()
        if isinstance(node, FunctionNode) and node.name == factory:
            continue
        if isinstance(node, ast.Call):
            yield node
        pending.extend(ast.iter_child_nodes(node))


def _real_client(call: ast.Call, names: ImportedNames) -> str | None:
    """Return what `call` builds if it is an httpx client that would reach the network.

    A client given `transport=` is a test double — `MockTransport`, `ASGITransport` — so it
    passes, as does one given `**kwargs`, where the transport cannot be seen.
    """
    attribute = _module_attribute(call.func, names)
    if attribute in HTTPX_SHORTCUTS:
        return f"httpx.{attribute}()"
    if attribute not in HTTPX_CLIENTS:
        return None
    keywords = {keyword.arg for keyword in call.keywords}
    if "transport" in keywords or None in keywords:
        return None
    return f"httpx.{attribute}()"


def client_hits(tree: ast.Module) -> list[Hit]:
    """Return `raw-httpx-client` hits: clients built anywhere but `build_client`.

    Args:
        tree: The parsed module.

    Returns:
        The hits; empty when httpx is not imported or clients are built only in the factory.
    """
    names = imported_names(tree, "httpx")
    if not names.modules and not names.members:
        return []
    hits: list[Hit] = []
    for call in _calls_outside(tree, CLIENT_FACTORY):
        built = _real_client(call, names)
        if built is None:
            continue
        message = (
            f"`{built}` builds a client with no retries, no User-Agent and default timeouts. "
            f"Call `{CLIENT_FACTORY}()` and pass the client down. No `{CLIENT_FACTORY}` yet? "
            "Copy `http_client.py` and its test from a CLI skill's `.claude/skills/*/reference/`, "
            '"Recipe: call an HTTP API". A uv script, or a project with no such reference, '
            f"defines its own `{CLIENT_FACTORY}` in the module instead: per-phase "
            "`httpx.Timeout`, a User-Agent header, and `transport=` for tests."
        )
        hits.append(Hit(call.lineno, "raw-httpx-client", message))
    return hits


def _called_name(func: ast.expr) -> str | None:
    """Return the last name in `func`: `patch`, `object` in `mock.patch.object`, `Exit`."""
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return None


def _patches_httpx(call: ast.Call, names: ImportedNames) -> bool:
    """Return whether `call` patches httpx itself, by object or by dotted string."""
    if _called_name(call.func) not in PATCHERS or not call.args:
        return False
    target = call.args[0]
    if isinstance(target, ast.Constant) and isinstance(target.value, str):
        return target.value.split(".")[0] == "httpx"
    return _rooted_in_httpx(target, names)


def patch_hits(tree: ast.Module) -> list[Hit]:
    """Return `patched-httpx` hits.

    Args:
        tree: The parsed module.

    Returns:
        The hits; empty when httpx is not imported or nothing patches it.
    """
    names = imported_names(tree, "httpx")
    message = (
        "this patches httpx itself, for every caller at once, and hides what the code under test "
        "sends. Give it a client built with `transport=httpx.MockTransport(handler)` instead: "
        "pass one to the function, or replace the command module's `build_client` for a test "
        "through `main`. `.claude/skills/*/reference/test_status.py` shows both."
    )
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    patches = [call for call in calls if _patches_httpx(call, names)]
    return [Hit(call.lineno, "patched-httpx", message) for call in patches]


def _raises_exit(node: ast.AST) -> TypeGuard[ast.Raise]:
    """Return whether `node` raises `typer.Exit`, `typer.Abort` or `SystemExit`."""
    if not isinstance(node, ast.Raise) or node.exc is None:
        return False
    raised = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
    return _called_name(raised) in EXIT_EXCEPTIONS


def _reports(handler: ast.ExceptHandler) -> bool:
    """Return whether the handler passes on the exception it caught, whole.

    `f"{exc}"`, `str(exc)` and `logger.opt(exception=exc)` count; `from exc` does not, since
    nothing prints an exit's cause, and nor does `exc.request`, which reports a part and drops
    the reason.
    """
    if handler.name is None:
        return False
    hidden: set[int] = set()  # ids of uses that do not carry the exception anywhere visible
    for node in ast.walk(handler):
        if isinstance(node, ast.Raise) and node.cause is not None:
            hidden.add(id(node.cause))
        elif isinstance(node, ast.Attribute):
            hidden.add(id(node.value))
    for node in ast.walk(handler):
        if isinstance(node, ast.Name) and node.id == handler.name and id(node) not in hidden:
            return True
    return False


def _is_interrupt(handler: ast.ExceptHandler) -> bool:
    """Return whether the handler catches only Ctrl-C, whose cause the user already knows."""
    return isinstance(handler.type, ast.Name) and handler.type.id == "KeyboardInterrupt"


def exit_hits(tree: ast.Module) -> list[Hit]:
    """Return `silent-exit` hits: an exit from an `except` that drops what it caught.

    Args:
        tree: The parsed module.

    Returns:
        The hits, one per exit, reported once when handlers nest.
    """
    hits: list[Hit] = []
    reported: set[int] = set()  # a raise inside nested handlers is reported once, by the outer
    for handler in ast.walk(tree):
        if not isinstance(handler, ast.ExceptHandler) or _is_interrupt(handler):
            continue
        if _reports(handler):
            continue
        message = (
            "This exit drops the exception it caught: nothing prints an exit's cause, so the "
            "user sees no reason and `-v` shows nothing. Bind it (`except ... as exc`), put the "
            "whole of it in the stderr message (`{exc}`) and log it with the exception attached "
            '(`logger.opt(exception=exc).debug("...")` under loguru, '
            '`logger.debug("...", exc_info=exc)` under stdlib logging) before exiting.'
        )
        exits = [node for node in ast.walk(handler) if _raises_exit(node)]
        for exit_raise in exits:
            if id(exit_raise) not in reported:
                reported.add(id(exit_raise))
                hits.append(Hit(exit_raise.lineno, "silent-exit", message))
    return hits


def _defaulted_parameters(func: FunctionNode) -> Iterator[tuple[ast.arg, ast.expr]]:
    """Yield each parameter of `func` that has a default, with that default."""
    positional = [*func.args.posonlyargs, *func.args.args]
    with_defaults = positional[len(positional) - len(func.args.defaults) :]
    yield from zip(with_defaults, func.args.defaults, strict=True)
    for parameter, default in zip(func.args.kwonlyargs, func.args.kw_defaults, strict=True):
        if default is not None:
            yield parameter, default


def typer_default_hits(tree: ast.Module) -> list[Hit]:
    """Return `typer-default` hits: `typer.Option` or `typer.Argument` as a parameter's default.

    Args:
        tree: The parsed module.

    Returns:
        The hits; empty when typer is not imported or defaults are plain.
    """
    names = imported_names(tree, "typer")
    if not names.modules and not names.members:
        return []
    message = (
        "Put the typer call in the annotation, and only the real default after `=`: "
        "`count: Annotated[int, typer.Option(help=...)] = 3`, and for a required argument "
        "`urls: Annotated[list[str], typer.Argument(help=...)]` with no default at all. "
        "`.claude/skills/*/reference/status.py` in the project's CLI skill shows an argument in "
        "this form."
    )
    hits: list[Hit] = []
    for node in ast.walk(tree):
        if not isinstance(node, FunctionNode):
            continue
        for parameter, default in _defaulted_parameters(node):
            if not isinstance(default, ast.Call):
                continue
            called = _module_attribute(default.func, names)
            if called in TYPER_PARAMETERS:
                detail = f"`{parameter.arg}` defaults to `typer.{called}(...)`."
                hits.append(Hit(default.lineno, "typer-default", message, detail))
    return hits


def _module_imports(tree: ast.Module) -> set[str]:
    """Return the names the module's top-level imports bind."""
    bound: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            bound.update((alias.asname or alias.name).split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            bound.update(alias.asname or alias.name for alias in node.names)
    return bound


def _all_assignment(tree: ast.Module) -> tuple[int, list[str]] | None:
    """Return the line of a top-level `__all__ = [...]` and the names it lists, if there is one."""
    for node in tree.body:
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.List | ast.Tuple):
            continue
        targets = [target.id for target in node.targets if isinstance(target, ast.Name)]
        if "__all__" not in targets:
            continue
        names = [elt.value for elt in node.value.elts if isinstance(elt, ast.Constant)]
        return node.lineno, [name for name in names if isinstance(name, str)]
    return None


def imported_all_hits(tree: ast.Module) -> list[Hit]:
    """Return an `imported-all` hit for an `__all__` that lists only what the module imports.

    Args:
        tree: The parsed module.

    Returns:
        At most one hit; empty when there is no such `__all__`.
    """
    assignment = _all_assignment(tree)
    if assignment is None:
        return []
    line, names = assignment
    if not names or not set(names) <= _module_imports(tree):
        return []
    message = (
        "`__all__` here lists only imported names, which keeps an unused import alive without "
        "using it. Delete an import nothing uses; re-export from the package's `__init__.py`."
    )
    detail = f"`__all__` names {', '.join(f'`{name}`' for name in names)}."
    return [Hit(line, "imported-all", message, detail)]


def section_hits(tree: ast.Module) -> list[Hit]:
    """Return a `missing-*-section` hit for each Google section a public docstring lacks.

    Args:
        tree: The parsed module.

    Returns:
        One hit per missing section, at the function's `def` line.
    """
    hits: list[Hit] = []
    for missing in missing_sections(tree):
        rule, message = SECTION_RULES[missing.section]
        hits.append(Hit(missing.line, rule, message, missing.detail))
    return hits


RULES: tuple[Callable[[ast.Module], list[Hit]], ...] = (
    scope_hits,
    comprehension_hits,
    raise_hits,
    attribute_hits,
    main_guard_hits,
    client_hits,
    patch_hits,
    exit_hits,
    typer_default_hits,
    imported_all_hits,
    section_hits,
)


def _is_test(path: Path) -> bool:
    """Return whether `path` is a test module or a conftest, which documents nothing for a reader.

    Args:
        path: The file being checked.

    Returns:
        True under a `tests` directory, or for a `test_*.py` or `conftest.py` anywhere.
    """
    if path.name.startswith(TEST_PREFIX) or path.name == CONFTEST:
        return True
    return TESTS_DIRECTORY in path.parts


def _rules_for(path: Path) -> tuple[Callable[[ast.Module], list[Hit]], ...]:
    """Return the rules that apply to `path`.

    Args:
        path: The file being checked.

    Returns:
        Every rule, less `imported-all` in a package's `__init__.py` and the section rules in
        a test module.
    """
    skipped: set[Callable[[ast.Module], list[Hit]]] = set()
    if path.name == PACKAGE_INIT:
        skipped.add(imported_all_hits)
    if _is_test(path):
        skipped.add(section_hits)
    return tuple(rule for rule in RULES if rule not in skipped)


def suppressed(line: str, rule: str) -> bool:
    """Return whether `line` carries `# noqa:` naming `rule`.

    Args:
        line: The source line to read.
        rule: The rule id to look for.

    Returns:
        True when the rule is among those the `# noqa:` comment names.
    """
    start = line.find(NOQA_MARK)
    if start == -1:
        return False
    named = NOQA_SEPARATORS.split(line[start + len(NOQA_MARK) :])
    return rule in named


def check_source(path: Path, source: str) -> list[Finding]:
    """Return every unsuppressed finding in `source`, in line order.

    Args:
        path: The file the source came from, which decides the rules that apply.
        source: The module text.

    Returns:
        The findings; empty when the source is clean or does not parse.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []  # ruff already reports syntax errors; don't double-report
    lines = source.splitlines()
    findings: list[Finding] = []
    for rule in _rules_for(path):
        for hit in rule(tree):
            text = lines[hit.line - 1] if 0 < hit.line <= len(lines) else ""
            if not suppressed(text, hit.rule):
                findings.append(Finding(path, hit.line, hit.rule, hit.message, hit.detail))
    return sorted(findings, key=_line_order)


def _line_order(finding: Finding) -> tuple[int, str]:
    """Sort key: by line, then by rule id.

    Args:
        finding: The finding to order.

    Returns:
        The line and the rule id.
    """
    return (finding.line, finding.rule)
