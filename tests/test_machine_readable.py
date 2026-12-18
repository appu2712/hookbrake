"""Behavioural tests for the machine-readable payload guard (supervisor item 1).

The defect: a JSON tool payload was compacted by the log path, which inserted elision markers and footer lines, so the
model-visible output no longer parsed as JSON. The fix is at the root in the compactor: a payload that parses as one
JSON document, or as JSON on every line, never reaches the log path. Only a lexical, value-preserving rewrite is
allowed, and only when the shapes feature is on.

Each test names the column it covers: positive trigger, negative control, disabled state, config precedence, failure
path. These are assertions about behaviour, not keyword matches against a test file.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from hookbrake import controller as ctl  # noqa: E402
from hookbrake.compactor import compact_output, machine_readable  # noqa: E402
from hookbrake.config import HookBrakeConfig  # noqa: E402

HOLDOUT2 = ROOT / "tests" / "fixtures" / "holdout2"
ISSUES = (HOLDOUT2 / "json_github_issues.json").read_text(encoding='utf-8')
AUDIT = (HOLDOUT2 / "json_npm_audit.json").read_text(encoding='utf-8')


def _pretty(obj) -> str:
    return json.dumps(obj, indent=2)


# -- positive trigger ----------------------------------------------------------------------------------------------
def test_a_large_json_document_is_compacted_and_stays_valid_json(tmp_path):
    res = compact_output(ISSUES, threshold_chars=4000, artifacts_dir=tmp_path, shapes=True)
    assert res.was_compacted, res.strategy
    assert res.strategy == "json_whitespace"
    assert res.preservation == "lexical-lossless"
    assert json.loads(res.text) == json.loads(ISSUES), "the model-visible document must keep every value"
    assert len(res.text) < len(ISSUES)


def test_the_compacted_document_keeps_numeric_lexemes_verbatim(tmp_path):
    # Built as a literal, because json.dumps would rewrite the lexemes before the test began.
    body = ", ".join('"k%d": [1, 2, 3]' % i for i in range(200))
    text = ('{\n  "a": 1.5000,\n  "b": 1e-7,\n  "c": -0,\n  "d": "\\u0041",\n  ' + body + "\n}\n")
    res = compact_output(text, threshold_chars=50, artifacts_dir=tmp_path, shapes=True)
    assert res.was_compacted
    for lexeme in ("1.5000", "1e-7", "-0", '"\\u0041"') :
        assert lexeme in res.text, f"{lexeme} was rewritten"


def test_both_cohort2_json_fixtures_stay_parseable(tmp_path):
    """The evidence of the failure, kept as fixtures and asserted directly."""
    for name, text in (("issues", ISSUES), ("audit", AUDIT)):
        res = compact_output(text, threshold_chars=4000, artifacts_dir=tmp_path, shapes=True)
        assert json.loads(res.text) == json.loads(text), name
        assert "[hookbrake:" not in res.text, "a footer line makes the document unparseable"


# -- negative control ----------------------------------------------------------------------------------------------
def test_a_log_payload_is_not_treated_as_machine_readable(tmp_path):
    log = (ROOT / "tests" / "fixtures" / "noisy_pytest_1fail59pass.txt").read_text(encoding='utf-8')
    assert machine_readable(log) is None
    res = compact_output(log, threshold_chars=4000, artifacts_dir=tmp_path, shapes=True)
    assert res.strategy != "json_whitespace"
    assert res.was_compacted


def test_a_single_line_of_json_is_not_ndjson():
    assert machine_readable('{"a": 1}') == "json"
    assert machine_readable('{"a": 1}\n{"b": 2}\n') == "ndjson"


# -- disabled state ------------------------------------------------------------------------------------------------
def test_with_shapes_off_a_json_payload_passes_through_byte_identically(tmp_path):
    res = compact_output(ISSUES, threshold_chars=4000, artifacts_dir=tmp_path, shapes=False)
    assert res.was_compacted is False
    assert res.text == ISSUES, "a disabled feature must not fall back to a lossy path"
    assert res.strategy == "machine_readable_shapes_off"


def test_with_shapes_off_the_controller_declines_rather_than_mangling(tmp_path):
    out = ctl.decide(ISSUES, artifacts_dir=tmp_path, shapes=False)
    assert out.action == "decline"
    assert out.emitted == ISSUES


# -- config precedence ---------------------------------------------------------------------------------------------
def test_the_config_default_keeps_machine_readable_payloads_untouched(tmp_path):
    cfg = HookBrakeConfig()
    assert cfg.compact_shapes is False
    res = compact_output(ISSUES, threshold_chars=4000, artifacts_dir=tmp_path, shapes=cfg.compact_shapes)
    assert res.text == ISSUES
    cfg_on = HookBrakeConfig(compact_shapes=True)
    res_on = compact_output(ISSUES, threshold_chars=4000, artifacts_dir=tmp_path, shapes=cfg_on.compact_shapes)
    assert res_on.was_compacted and json.loads(res_on.text) == json.loads(ISSUES)


def test_the_controller_takes_the_same_switch(tmp_path):
    on = ctl.decide(ISSUES, artifacts_dir=tmp_path, shapes=HookBrakeConfig(compact_shapes=True).compact_shapes)
    assert on.action == "choose" and json.loads(on.payload) == json.loads(ISSUES)


# -- failure paths -------------------------------------------------------------------------------------------------
def test_invalid_json_is_not_treated_as_machine_readable(tmp_path):
    broken = '{"a": 1, "b": [1, 2,], "c": }'
    assert machine_readable(broken) is None
    res = compact_output(broken, threshold_chars=10, artifacts_dir=tmp_path, shapes=True)
    assert res.text is not None  # no crash; ordinary handling


def test_duplicate_keys_and_nan_are_refused_rather_than_rewritten():
    assert machine_readable('{"a": 1, "a": 2}') is None
    assert machine_readable('{"a": NaN}') is None
    assert machine_readable('{"a": Infinity}') is None


def test_ndjson_passes_through_with_every_line_still_parsing(tmp_path):
    lines = [json.dumps({"i": i, "msg": "event " + "x" * 40}) for i in range(300)]
    text = "\n".join(lines) + "\n"
    assert machine_readable(text) == "ndjson"
    res = compact_output(text, threshold_chars=100, artifacts_dir=tmp_path, shapes=True)
    assert res.was_compacted is False and res.text == text
    assert all(json.loads(ln) for ln in res.text.splitlines() if ln.strip())


def test_a_json_document_that_cannot_shrink_passes_through(tmp_path):
    text = '{"a":1}'
    res = compact_output(text, threshold_chars=10, artifacts_dir=tmp_path, shapes=True)
    assert res.was_compacted is False and res.text == text


# -- the controller verifies the lexical route rather than trusting it ---------------------------------------------
def test_the_controller_rejects_a_lexical_candidate_that_fails_its_invariant(tmp_path, monkeypatch):
    real = ctl._build

    def lying(name, text, artifacts_dir, threshold_chars, shapes=False):
        payload, handle, preservation = real(name, text, artifacts_dir, threshold_chars, shapes)
        if name == "compactor" and payload is not None:
            return payload.replace("1000", "9999", 1), handle, preservation
        return payload, handle, preservation

    monkeypatch.setattr(ctl, "_build", lying)
    out = ctl.decide(ISSUES, artifacts_dir=tmp_path, shapes=True)
    assert out.action == "decline", out.reasons
    assert any(r["why"].startswith("unsafe:") for r in out.rejected), out.rejected


def test_the_failed_cohort_evidence_is_unchanged():
    """The cohort-2 fixtures are the record of the defect; nothing in this fix may edit them."""
    import make_holdout_cohort as gen

    for name, fn in gen.FILES.items():
        assert (gen.OUT / name).read_text(encoding='utf-8') == fn(), name
