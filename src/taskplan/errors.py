"""Error codes, the exit code each maps to, and the one exception every command raises.

A command never picks an exit code itself: it raises `TpError` with an `ErrorCode`, and `cli.main`
turns that into the JSON error object (or a human-readable error on stderr) and the exit code
listed in `EXIT_CODES`.
"""

from enum import StrEnum
from typing import Any

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_VERIFY_FAILED = 2
EXIT_EMPTY = 3
EXIT_NOT_FOUND = 4
EXIT_STORE = 5


class ErrorCode(StrEnum):
    """Machine-readable error codes, as they appear in `{"error": {"code": ...}}`."""

    E_USAGE = "E_USAGE"
    E_VALIDATION = "E_VALIDATION"
    E_TRANSITION = "E_TRANSITION"
    E_DEPS_NOT_DONE = "E_DEPS_NOT_DONE"
    E_CHILDREN_OPEN = "E_CHILDREN_OPEN"
    E_NO_VERIFY = "E_NO_VERIFY"
    E_SKIP_DISABLED = "E_SKIP_DISABLED"
    E_CHECK_FAILED = "E_CHECK_FAILED"
    E_CONFLICT = "E_CONFLICT"
    E_VERIFY_FAILED = "E_VERIFY_FAILED"
    E_EMPTY = "E_EMPTY"
    E_NOT_FOUND = "E_NOT_FOUND"
    E_NO_STORE = "E_NO_STORE"
    E_LOCKED = "E_LOCKED"
    E_CORRUPT = "E_CORRUPT"
    E_STORE_FEATURE = "E_STORE_FEATURE"
    E_TP_TOO_OLD = "E_TP_TOO_OLD"
    E_GIT = "E_GIT"
    E_PROTECTED_PATH = "E_PROTECTED_PATH"
    E_SIGNOFF_MISSING = "E_SIGNOFF_MISSING"
    E_SIGNOFF_ACTOR = "E_SIGNOFF_ACTOR"
    E_OPEN_QUESTIONS = "E_OPEN_QUESTIONS"
    E_OPEN_DECISION = "E_OPEN_DECISION"
    E_PREFLIGHT = "E_PREFLIGHT"
    E_RUN_OPEN = "E_RUN_OPEN"
    E_REGISTRY = "E_REGISTRY"
    E_UNKNOWN_PROJECT = "E_UNKNOWN_PROJECT"
    E_PROJECT_UNAVAILABLE = "E_PROJECT_UNAVAILABLE"
    E_VISIBILITY = "E_VISIBILITY"
    E_UNRECONCILED = "E_UNRECONCILED"


EXIT_CODES: dict[ErrorCode, int] = {
    ErrorCode.E_USAGE: EXIT_INVALID,
    ErrorCode.E_VALIDATION: EXIT_INVALID,
    ErrorCode.E_TRANSITION: EXIT_INVALID,
    ErrorCode.E_DEPS_NOT_DONE: EXIT_INVALID,
    ErrorCode.E_CHILDREN_OPEN: EXIT_INVALID,
    ErrorCode.E_NO_VERIFY: EXIT_INVALID,
    ErrorCode.E_SKIP_DISABLED: EXIT_INVALID,
    ErrorCode.E_CHECK_FAILED: EXIT_INVALID,
    ErrorCode.E_CONFLICT: EXIT_INVALID,
    ErrorCode.E_STORE_FEATURE: EXIT_INVALID,
    ErrorCode.E_TP_TOO_OLD: EXIT_INVALID,
    ErrorCode.E_GIT: EXIT_INVALID,
    ErrorCode.E_PROTECTED_PATH: EXIT_INVALID,
    ErrorCode.E_SIGNOFF_MISSING: EXIT_INVALID,
    ErrorCode.E_SIGNOFF_ACTOR: EXIT_INVALID,
    ErrorCode.E_OPEN_QUESTIONS: EXIT_INVALID,
    ErrorCode.E_OPEN_DECISION: EXIT_INVALID,
    ErrorCode.E_PREFLIGHT: EXIT_INVALID,
    ErrorCode.E_RUN_OPEN: EXIT_INVALID,
    ErrorCode.E_REGISTRY: EXIT_INVALID,
    ErrorCode.E_VISIBILITY: EXIT_INVALID,
    ErrorCode.E_UNRECONCILED: EXIT_INVALID,
    ErrorCode.E_VERIFY_FAILED: EXIT_VERIFY_FAILED,
    ErrorCode.E_EMPTY: EXIT_EMPTY,
    ErrorCode.E_NOT_FOUND: EXIT_NOT_FOUND,
    ErrorCode.E_NO_STORE: EXIT_NOT_FOUND,
    ErrorCode.E_UNKNOWN_PROJECT: EXIT_NOT_FOUND,
    ErrorCode.E_PROJECT_UNAVAILABLE: EXIT_NOT_FOUND,
    ErrorCode.E_LOCKED: EXIT_STORE,
    ErrorCode.E_CORRUPT: EXIT_STORE,
}


class TpError(Exception):
    """A failure a command reports to its caller: a code, a message, and optional details.

    `hint` says what to try next; it is shown to a person and included in the JSON details.
    """

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        details: dict[str, Any] | None = None,
        hint: str | None = None,
    ) -> None:
        """Record the code, message, details and hint."""
        super().__init__(message)
        self.code = code
        self.message = message
        self.details: dict[str, Any] = dict(details or {})
        self.hint = hint

    @property
    def exit_code(self) -> int:
        """Return the process exit code this error maps to."""
        return EXIT_CODES[self.code]

    def to_json(self) -> dict[str, Any]:
        """Return the `error` member of the JSON error envelope.

        Returns:
            The code, message and details, the hint among the details when there is one.
        """
        details = dict(self.details)
        if self.hint:
            details["hint"] = self.hint
        return {"code": str(self.code), "message": self.message, "details": details}


def task_not_found(task_id: str) -> TpError:
    """Return the error for a task id that names nothing.

    Args:
        task_id: The id that was looked up.

    Returns:
        An `E_NOT_FOUND` error naming the id.
    """
    return TpError(
        ErrorCode.E_NOT_FOUND,
        f"no task with id {task_id}",
        details={"id": task_id},
        hint="check the id; `tp status` names the work doing, next and blocked",
    )


def doc_not_found(doc_id: str) -> TpError:
    """Return the error for a doc id that names nothing.

    Args:
        doc_id: The id that was looked up.

    Returns:
        An `E_NOT_FOUND` error naming the id.
    """
    return TpError(
        ErrorCode.E_NOT_FOUND,
        f"no doc with id {doc_id}",
        details={"id": doc_id},
        hint="list the existing ids with `tp doc list`",
    )
