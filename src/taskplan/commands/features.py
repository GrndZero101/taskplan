"""`tp store features`: every feature this `tp` knows, and whether this store uses it.

A feature switched on by a setting is in use when the project sets that setting to anything but
its default. A feature switched on by data is in use when a task uses it (`data_features_used`).
Outside a store nothing is in use. The store's own `features` line, its `min_tp_version` and the
installed version are reported beside the list.
"""

import dataclasses
from typing import Any

import typer
from rich.table import Table

from ..compat import installed_version
from ..config import Settings
from ..errors import ErrorCode, TpError
from ..features import KNOWN, Feature, data_features_used
from ..options import Runtime, runtime


@dataclasses.dataclass(frozen=True)
class FeatureRow:
    """One feature as `tp store features` reports it."""

    name: str
    introduced: str
    switch: str
    settings: list[str]
    registered: bool
    used: bool
    summary: str


def _setting_is_set(settings: Settings, name: str) -> bool:
    """Return True when the setting `name` holds something other than its default."""
    values: dict[str, Any] = settings.model_dump()
    default = Settings.model_fields[name].get_default(call_default_factory=True)
    return values[name] != default


def _data_used(rt: Runtime) -> list[str]:
    """Return the registered features the store's data uses; none outside a store.

    Raises:
        TpError: Any store error other than `E_NO_STORE`.
    """
    try:
        store = rt.store()
    except TpError as exc:
        if exc.code is ErrorCode.E_NO_STORE:
            return []
        raise
    return data_features_used(store.load_tasks())


def _row(feature: Feature, settings: Settings, data_used: list[str]) -> FeatureRow:
    """Return the report for one feature."""
    if feature.switch == "data":
        used = feature.name in data_used
    else:
        used = any(_setting_is_set(settings, name) for name in feature.settings)
    return FeatureRow(
        name=feature.name,
        introduced=feature.introduced,
        switch=feature.switch,
        settings=list(feature.settings),
        registered=feature.registered,
        used=used,
        summary=feature.summary,
    )


def _table(rows: list[FeatureRow]) -> Table:
    """Return the features as a table for a person."""
    table = Table(show_edge=False, pad_edge=False)
    for column in ("Feature", "Since", "Switched on by", "Used", "What"):
        table.add_column(column, overflow="fold")
    for row in rows:
        switch = ", ".join(row.settings) if row.switch == "setting" else "data"
        table.add_row(row.name, row.introduced, switch, "yes" if row.used else "", row.summary)
    return table


def features_command(ctx: typer.Context) -> None:
    """List every feature this tp knows, when it came, what switches it on, and if it is used."""
    rt = runtime(ctx)
    data_used = _data_used(rt)
    rows = [_row(feature, rt.settings, data_used) for feature in KNOWN]
    data = {
        "features": rows,
        "store": {
            "features": list(rt.settings.features),
            "min_tp_version": rt.settings.min_tp_version or None,
        },
        "tp_version": installed_version(),
    }
    rt.emitter.ok(data, _table(rows), brief="\n".join(row.name for row in rows if row.used))
