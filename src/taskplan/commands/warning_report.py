"""Warnings a write command reports beside its result: logged to stderr, listed in `warnings`."""

from typing import Any

from loguru import logger

from ..graph import Problem


def report_warnings(data: dict[str, Any], warnings: list[Problem]) -> dict[str, Any]:
    """Log each warning and return `data` with them under `warnings`, the key absent when none.

    Args:
        data: The command's result data.
        warnings: The warnings to report.

    Returns:
        `data`, or a copy with the warnings listed under `warnings`.
    """
    if not warnings:
        return data
    for warning in warnings:
        logger.warning("{}: {}", warning.code, warning.message)
    return {**data, "warnings": [vars(warning) for warning in warnings]}
