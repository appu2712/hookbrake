"""P10: a runner that cannot spend without a grant, and that keeps context and cache as separate facts."""
from __future__ import annotations

import pytest

from hookbrake.runner import Authorization, NotAuthorized, RequestRunner


def _grant(**kw):
    base = dict(granted_by="user", source="telegram message 150552094 'Yes fine'", tasks=("wide-dependency-map",),
                arms=("native", "A"), max_runs=4, max_tokens=260_000)
    base.update(kw)
    return Authorization(**base)


def _transport(**result):
    payload = {"provider": "codex", "model": "gpt-5.1-codex", "input_tokens": 40_000, "output_tokens": 300,
               "cached_input_tokens": 30_000, **result}

    def call(_request):
        return payload

    return call


def test_a_grant_without_a_source_is_refused():
    r = RequestRunner(_grant(source=""), transport=_transport())
    with pytest.raises(NotAuthorized) as exc:
        r.run(task="wide-dependency-map", arm="A", prompt="x")
    assert "no authorisation" in str(exc.value)


def test_a_task_outside_the_grant_is_refused():
    r = RequestRunner(_grant(), transport=_transport())
    with pytest.raises(NotAuthorized):
        r.run(task="multi-build-log", arm="A", prompt="x")


def test_the_run_cap_is_enforced_before_the_request():
    r = RequestRunner(_grant(max_runs=1), transport=_transport())
    r.run(task="wide-dependency-map", arm="native", prompt="x")
    with pytest.raises(NotAuthorized) as exc:
        r.run(task="wide-dependency-map", arm="A", prompt="x")
    assert "authorised runs" in str(exc.value)


def test_the_token_cap_is_enforced_before_the_request():
    r = RequestRunner(_grant(max_tokens=1_000), transport=_transport(input_tokens=900, output_tokens=200))
    r.run(task="wide-dependency-map", arm="native", prompt="x")
    with pytest.raises(NotAuthorized) as exc:
        r.run(task="wide-dependency-map", arm="A", prompt="x")
    assert "authorised tokens" in str(exc.value)


def test_a_runner_with_no_transport_refuses_rather_than_pretending():
    r = RequestRunner(_grant())
    with pytest.raises(NotAuthorized) as exc:
        r.run(task="wide-dependency-map", arm="A", prompt="x")
    assert "no transport" in str(exc.value)


def test_context_selection_and_cache_are_recorded_separately(tmp_path):
    r = RequestRunner(_grant(), transport=_transport(), ledger_path=tmp_path / "ledger.jsonl")
    rec = r.run(task="wide-dependency-map", arm="A", prompt="find it", context_files=["pkg/core.py", "pkg/api/__init__.py"])
    assert rec.context_files == ["pkg/core.py", "pkg/api/__init__.py"]
    assert rec.cached_input_tokens == 30_000
    assert rec.cache_share() == 0.75
    assert rec.provider_requests is None, "the provider did not report a request count, so it stays unknown"
    assert (tmp_path / "ledger.jsonl").exists()


def test_cache_share_is_unknown_when_the_provider_does_not_report_it():
    r = RequestRunner(_grant(), transport=_transport(cached_input_tokens=None))
    rec = r.run(task="wide-dependency-map", arm="native", prompt="x")
    assert rec.cache_share() is None
