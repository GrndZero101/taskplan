"""Find public functions whose docstring lacks the Google sections D23 demands.

ruff checks a section once it exists — `D417` completes `Args:`, `DOC201` and `DOC402` look for
`Returns:` and `Yields:` — but no ruff rule demands `Args:`, and `DOC201` and `DOC402` let a
summary starting "Return" or "Yield" stand in for the section. This module fills both gaps;
`convention_rules.py` turns what it finds into findings with rule ids and messages.

The flow: `missing_sections` walks the public API with `_public_functions` — module-level
functions and the methods of public classes — and skips any without a docstring (ruff's `D103`
reports those) or that is a typer command (`_is_typer_command`). For the rest,
`_needed_sections` decides which sections a function of its shape needs, from `_parameters`,
`_is_value_generator` and `_returns_value`, and `_present_sections` reads which ones its
docstring has.
"""

import ast
import dataclasses
import re
from collections.abc import Iterator

FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)
# Each section D23 demands, and the headers Google style accepts for it.
SECTION_HEADERS = {
    "Args": frozenset({
        "Args",
        "Arguments",
        "Keyword Args",
        "Keyword Arguments",
        "Other Args",
        "Other Arguments",
    }),
    "Returns": frozenset({"Returns", "Return"}),
    "Yields": frozenset({"Yields", "Yield"}),
}
SECTION_HEADER = re.compile(r"^\s*([A-Z][A-Za-z ]*):\s*$")
# A function annotated as returning one of these hands nothing back.
NO_VALUE = frozenset({"None", "NoReturn", "Never"})
PROPERTIES = frozenset({"property", "cached_property"})
TYPER_PARAMETERS = frozenset({"Option", "Argument"})
UNBOUND = frozenset({"staticmethod"})


@dataclasses.dataclass(frozen=True)
class MissingSection:
    """One section a public function's docstring needs and does not have."""

    line: int
    section: str  # "Args", "Returns" or "Yields"
    detail: str


def _decorator_names(func: FunctionNode) -> set[str]:
    """Return the last name of each decorator: `property`, `cached_property`, `command`.

    Args:
        func: The function whose decorators to read.

    Returns:
        The names, without any module prefix or call arguments.

    """
    names: set[str] = set()
    for decorator in func.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if isinstance(target, ast.Attribute):
            names.add(target.attr)
        elif isinstance(target, ast.Name):
            names.add(target.id)
    return names


def _public_functions(
    body: list[ast.stmt], *, in_class: bool
) -> Iterator[tuple[FunctionNode, bool]]:
    """Yield each public function in `body`, and whether it is a method, descending public classes.

    Args:
        body: The statements of a module or a class.
        in_class: Whether `body` is a class's, which makes each function in it a method.

    Yields:
        Each public function, paired with whether it is a method.

    """
    for node in body:
        if isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            yield from _public_functions(node.body, in_class=True)
        elif isinstance(node, FunctionNode) and not node.name.startswith("_"):
            yield node, in_class


def _parameters(func: FunctionNode, *, is_method: bool) -> list[str]:
    """Return the names of the parameters a docstring documents: all but a method's `self`.

    Args:
        func: The function whose signature to read.
        is_method: Whether it is defined in a class, where its first parameter is bound.

    Returns:
        The names, with `*args` and `**kwargs` among them, starred.

    """
    arguments = func.args
    names = [argument.arg for argument in [*arguments.posonlyargs, *arguments.args]]
    if is_method and names and not _decorator_names(func) & UNBOUND:
        names = names[1:]
    names.extend(argument.arg for argument in arguments.kwonlyargs)
    if arguments.vararg is not None:
        names.append(f"*{arguments.vararg.arg}")
    if arguments.kwarg is not None:
        names.append(f"**{arguments.kwarg.arg}")
    return names


def _last_name(node: ast.expr | None) -> str | None:
    """Return the name an annotation ends in: `Context` for `typer.Context`, `None` for `None`.

    Args:
        node: The annotation, or None where there is none.

    Returns:
        The name, or None for an annotation that is not a plain or dotted name.

    """
    if isinstance(node, ast.Constant) and (node.value is None or isinstance(node.value, str)):
        return "None" if node.value is None else node.value.rsplit(".", 1)[-1]
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return None


def _declares_typer_parameter(func: FunctionNode) -> bool:
    """Return whether a parameter's annotation calls `typer.Option` or `typer.Argument`.

    Args:
        func: The function whose annotations to read.

    Returns:
        True when some annotation holds such a call, as `Annotated[str, typer.Option()]` does.

    """
    arguments = func.args
    for argument in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]:
        if argument.annotation is None:
            continue
        for node in ast.walk(argument.annotation):
            if isinstance(node, ast.Call) and _last_name(node.func) in TYPER_PARAMETERS:
                return True
    return False


def _is_typer_command(func: FunctionNode) -> bool:
    """Return whether `func` is shaped like a typer command, whose docstring is its `--help`.

    A command returns `None`, and either takes `ctx: typer.Context` first or declares a parameter
    through `typer.Option` or `typer.Argument`. The helpers that also take a `Context` first all
    return a value, and no helper declares typer parameters.

    Args:
        func: The function to classify.

    Returns:
        True for a command, False for anything else.

    """
    if _last_name(func.returns) != "None":
        return False
    positional = [*func.args.posonlyargs, *func.args.args]
    if positional and _last_name(positional[0].annotation) == "Context":
        return True
    return _declares_typer_parameter(func)


def _own_nodes(func: FunctionNode) -> Iterator[ast.AST]:
    """Yield every node in `func`'s body, but not inside a function, lambda or class within it.

    Args:
        func: The function to walk.

    Yields:
        Each node that belongs to `func` itself.

    """
    pending: list[ast.AST] = list(func.body)
    while pending:
        node = pending.pop()
        yield node
        if not isinstance(node, SCOPES):
            pending.extend(ast.iter_child_nodes(node))


def _yields_value(node: ast.AST) -> bool:
    """Return whether `node` is a `yield from`, or a `yield` of something other than `None`.

    Args:
        node: Any node of a function's body.

    Returns:
        True when it hands its caller a value.

    """
    if isinstance(node, ast.YieldFrom):
        return True
    if not isinstance(node, ast.Yield) or node.value is None:
        return False
    return not (isinstance(node.value, ast.Constant) and node.value.value is None)


def _is_generator(func: FunctionNode) -> bool:
    """Return whether `func` contains a `yield` of its own, and so is a generator.

    Args:
        func: The function to inspect.

    Returns:
        True for a generator, whatever it yields.

    """
    return any(isinstance(node, ast.Yield | ast.YieldFrom) for node in _own_nodes(func))


def _is_value_generator(func: FunctionNode) -> bool:
    """Return whether `func` is a generator that yields a value, not only `None`.

    A context manager's bare `yield` hands back nothing, as ruff's `DOC402` also reads it.

    Args:
        func: The function to inspect.

    Returns:
        True when some `yield` in it produces a value.

    """
    return any(_yields_value(node) for node in _own_nodes(func))


def _returns_value(func: FunctionNode) -> bool:
    """Return whether `func` returns a value, which is what D23's `Returns:` rule turns on.

    Its return annotation decides: anything but `None`, `NoReturn` or `Never` is a value. With no
    annotation, a `return` with something other than `None` after it is.

    Args:
        func: The function to inspect, not a generator.

    Returns:
        True when a caller gets a value back.

    """
    if func.returns is not None:
        return _last_name(func.returns) not in NO_VALUE
    for node in _own_nodes(func):
        if not isinstance(node, ast.Return) or node.value is None:
            continue
        if not (isinstance(node.value, ast.Constant) and node.value.value is None):
            return True
    return False


def _present_sections(docstring: str) -> set[str]:
    """Return which of `Args`, `Returns` and `Yields` the docstring has, under any accepted header.

    Args:
        docstring: The function's docstring, as `ast.get_docstring` returns it.

    Returns:
        The canonical names of the sections found.

    """
    headers: set[str] = set()
    for line in docstring.splitlines():
        match = SECTION_HEADER.match(line)
        if match is not None:
            headers.add(match.group(1))
    return {section for section, accepted in SECTION_HEADERS.items() if headers & accepted}


def _needed_sections(func: FunctionNode, *, is_method: bool) -> dict[str, str]:
    """Return each section `func` needs, with the detail a finding about it reports.

    Args:
        func: A public function with a docstring.
        is_method: Whether it is defined in a class.

    Returns:
        Section name to detail, e.g. `{"Args": "`load` takes `path`."}`.

    """
    needed: dict[str, str] = {}
    parameters = _parameters(func, is_method=is_method)
    if parameters:
        listed = ", ".join(f"`{name}`" for name in parameters)
        needed["Args"] = f"`{func.name}` takes {listed}."
    if _is_generator(func):
        if _is_value_generator(func):
            needed["Yields"] = f"`{func.name}` is a generator that yields values."
    elif _returns_value(func) and not _decorator_names(func) & PROPERTIES:
        returned = ast.unparse(func.returns) if func.returns is not None else "a value"
        needed["Returns"] = f"`{func.name}` returns {returned}."
    return needed


def missing_sections(tree: ast.Module) -> list[MissingSection]:
    """Return every section a public function's docstring needs and lacks, at its `def` line.

    Args:
        tree: The parsed module.

    Returns:
        One entry per missing section, in the order the functions appear.

    """
    missing: list[MissingSection] = []
    for func, is_method in _public_functions(tree.body, in_class=False):
        docstring = ast.get_docstring(func)
        if docstring is None or _is_typer_command(func):
            continue
        present = _present_sections(docstring)
        for section, detail in _needed_sections(func, is_method=is_method).items():
            if section not in present:
                missing.append(MissingSection(func.lineno, section, detail))
    return missing
