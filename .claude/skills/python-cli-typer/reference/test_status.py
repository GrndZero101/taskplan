"""The `status` command, piece by piece and end to end through `main`.

The pieces take a client, so they get one backed by `httpx.MockTransport`. Through `main` the
command builds its own client, so the test replaces the factory it calls — `status.build_client` —
with one that returns a mock-backed client.
"""

import functools
import json
import re

import httpx
import pytest
import typer

from taskplan import status
from taskplan.cli import main
from taskplan.errors import FAILURE, PARTIAL
from taskplan.http_client import build_client
from taskplan.status import (
    Probe,
    http_url,
    positive_seconds,
    probe,
    probe_all,
)

ROUTES = {
    "https://up.example.test/": 200,
    "https://missing.example.test/": 404,
}


def _route(request: httpx.Request) -> httpx.Response:
    """MockTransport handler: answer from ROUTES, and refuse to connect to anything else."""
    code = ROUTES.get(str(request.url))
    if code is None:
        msg = "connection refused"
        raise httpx.ConnectError(msg, request=request)
    return httpx.Response(code)


def _no_wait(_seconds: float) -> None:
    """Stand in for time.sleep, so retries cost nothing."""


def _mock_client() -> httpx.Client:
    return build_client(transport=httpx.MockTransport(_route), sleep=_no_wait)


# --- the pieces ---------------------------------------------------------------------------


def test_an_http_or_https_url_is_accepted() -> None:
    assert http_url("https://up.example.test/") == "https://up.example.test/"
    assert http_url("http://up.example.test/") == "http://up.example.test/"


@pytest.mark.parametrize("raw", ["up.example.test", "ftp://up.example.test/", ""])
def test_anything_else_is_a_bad_parameter_naming_it(raw: str) -> None:
    with pytest.raises(typer.BadParameter, match=re.escape(repr(raw))):
        http_url(raw)


def test_a_timeout_in_seconds_is_accepted() -> None:
    assert positive_seconds("2.5") == 2.5


def test_the_default_timeout_passes_through_unchanged() -> None:
    """typer calls the parser with an omitted option's default, a float, not a str."""
    assert positive_seconds(10.0) == 10.0


@pytest.mark.parametrize("raw", ["soon", "0", "-1", "nan", "inf", ""])
def test_a_timeout_that_is_not_positive_seconds_is_a_bad_parameter(raw: str) -> None:
    with pytest.raises(typer.BadParameter, match=re.escape(repr(raw))):
        positive_seconds(raw)


def test_a_url_that_answers_is_ok() -> None:
    with _mock_client() as client:
        assert probe(client, "https://up.example.test/") == Probe(
            url="https://up.example.test/", status=200, ok=True
        )


def test_an_error_status_is_not_ok() -> None:
    with _mock_client() as client:
        result = probe(client, "https://missing.example.test/")
    assert (result.status, result.ok) == (404, False)


def test_an_unreachable_url_is_reported_not_raised() -> None:
    with _mock_client() as client:
        result = probe(client, "https://down.example.test/")
    assert result.status is None
    assert result.error is not None
    assert "ConnectError" in result.error


def test_every_url_is_probed_in_order() -> None:
    urls = ["https://missing.example.test/", "https://up.example.test/"]
    with _mock_client() as client:
        assert [result.url for result in probe_all(client, urls)] == urls


# --- through main -------------------------------------------------------------------------


@pytest.fixture
def mocked_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the command's own client one backed by the routes above."""
    factory = functools.partial(build_client, transport=httpx.MockTransport(_route), sleep=_no_wait)
    monkeypatch.setattr(status, "build_client", factory)


@pytest.mark.usefixtures("mocked_network")
def test_json_is_one_array_with_one_object_per_url(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["status", "https://up.example.test/", "-o", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == [
        {"url": "https://up.example.test/", "status": 200, "ok": True, "error": None}
    ]


@pytest.mark.usefixtures("mocked_network")
def test_some_failed_exits_3_and_still_reports_every_url(
    capsys: pytest.CaptureFixture[str],
) -> None:
    urls = ["https://up.example.test/", "https://missing.example.test/"]
    assert main(["status", *urls, "-o", "json"]) == PARTIAL
    captured = capsys.readouterr()
    statuses = [result["status"] for result in json.loads(captured.out)]
    assert statuses == [200, 404]
    assert captured.err == "Error: 1 of 2 URLs failed: https://missing.example.test/ (404)\n"


@pytest.mark.usefixtures("mocked_network")
def test_all_failed_exits_1_with_stdout_empty(capsys: pytest.CaptureFixture[str]) -> None:
    urls = ["https://missing.example.test/", "https://down.example.test/"]
    assert main(["status", *urls, "-o", "json"]) == FAILURE
    captured = capsys.readouterr()
    assert not captured.out
    assert captured.err.startswith("Error: no URL answered: https://missing.example.test/ (404); ")
    assert "https://down.example.test/ (ConnectError: connection refused)" in captured.err
    assert "Hint: check the URLs and the network" in captured.err


@pytest.mark.usefixtures("mocked_network")
def test_the_default_is_a_table(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["status", "https://up.example.test/"]) == 0
    assert "Status" in capsys.readouterr().out


@pytest.mark.usefixtures("mocked_network")
def test_the_timeout_may_be_omitted_or_given(capsys: pytest.CaptureFixture[str]) -> None:
    """Omitted, typer runs the default through `positive_seconds`; a str-only parser crashes."""
    assert main(["status", "https://up.example.test/", "-o", "json"]) == 0
    assert main(["status", "https://up.example.test/", "--timeout", "2.5", "-o", "json"]) == 0
    assert "Traceback" not in capsys.readouterr().err


def test_a_bad_timeout_is_a_usage_error_naming_it(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["status", "https://up.example.test/", "--timeout", "0"]) == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert "'0'" in captured.err


def test_no_url_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["status"]) == 2
    assert not capsys.readouterr().out


def test_a_bad_url_is_a_usage_error_naming_it(capsys: pytest.CaptureFixture[str]) -> None:
    """Rejected while parsing, so no client is built and nothing is probed."""
    assert main(["status", "https://up.example.test/", "up.example.test"]) == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert "'up.example.test'" in captured.err
