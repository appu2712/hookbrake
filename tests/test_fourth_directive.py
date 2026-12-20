"""Fourth directive, sections 1 and 2: generation, verification and admission as separate stages.

Section 1 asks for tests that distinguish three different claims about a rewrite:

* character reduction: the candidate is a shorter string;
* heuristic token reduction: the local estimate says it is smaller;
* exact token reduction: a tokenizer says it is smaller.

They are not the same claim, and the JSON rewrite is exactly the case where the first two disagree. Section 2 asks
for the recovery pointer to be inside the candidate before profitability is evaluated, for a pointer to be emitted
only behind a valid artifact, and for the mandatory security notice to stay independent of profitability while its
model-visible cost is counted.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import candidate as cand  # noqa: E402
from hookbrake.shapes import compact_json  # noqa: E402
from hookbrake.tokens import _TOKENISH, estimate  # noqa: E402


def _doc(rows: int = 40) -> str:
    body = ",\n".join('  {"id": %d, "price": 1.5000, "name": "row %d"}' % (i, i) for i in range(rows))
    return '{\n  "rows": [\n' + body + '\n  ],\n  "total": 0.5000\n}'


# ------------------------------------------------------------------ section 1: three different claims

def test_character_reduction_without_heuristic_or_exact_token_reduction():
    """The JSON rewrite: fewer characters, the same heuristic estimate, and therefore no heuristic evidence.

    This is the case the old 32-character rule decided inside the shape. The claim that survives is only the
    character one, so the record has to say that is the basis it used.
    """
    doc = _doc()
    out = compact_json(doc)
    assert out is not None
    assert len(out) < len(doc)                              # character reduction: true
    assert estimate(out).expected == estimate(doc).expected       # heuristic token reduction: not established
    assert _TOKENISH.findall(out) == _TOKENISH.findall(doc)  # and provably so: identical runs
    # Default policy: the character comparison is not evidence about tokens, so the candidate is declined.
    strict = cand.select(doc, [cand.Candidate("json", out, len(out), cand.LEXICAL, body=out)])
    assert strict.name == "baseline"
    assert strict.rejected[0]["admission_basis"] == "character-floor-not-admitted"
    # Experimental policy: admitted, and the record says the admission is experimental.
    sel = cand.select(doc, [cand.Candidate("json", out, len(out), cand.LEXICAL, body=out)],
                      allow_character_floor=True)
    assert sel.name == "json"
    assert sel.record["admission_basis"] == "character-floor-lossless"
    assert sel.record["experimental"] is True
    assert sel.record["net_chars"] == len(doc) - len(out)


def test_heuristic_token_reduction_is_established_for_a_log_digest():
    """The digest case: the estimate itself falls, so the decision rests on tokens rather than characters."""
    log = "".join("tests/test_mod.py::%d FAILED\nE   assert %d == %d\n" % (i, i, i + 1) for i in range(200))
    digest = "".join("tests/test_mod.py::%d FAILED\n" % i for i in range(200))
    assert estimate(digest).expected < estimate(log).expected
    sel = cand.select(log, [cand.Candidate("digest", digest, len(digest))], same_class_ok=True)
    assert sel.name == "digest"
    assert sel.record["admission_basis"] == "token-point-estimate"


def test_exact_token_reduction_is_a_third_claim_the_pipeline_does_not_yet_make():
    """No tokenizer is loaded, so nothing in the pipeline may claim exact tokenisation.

    The record carries the heuristic estimate and says which basis admitted the candidate; it never reports an
    exact provider count. Section 3 adds the tokenizer provider that will be allowed to make the third claim.
    """
    from hookbrake import tokens

    assert not hasattr(tokens, "exact_tokens"), "an exact tokenizer exists but the pipeline does not use it yet"
    doc = _doc()
    out = compact_json(doc)
    sel = cand.select(doc, [cand.Candidate("json", out, len(out), cand.LEXICAL, body=out)],
                      allow_character_floor=True)
    assert sel.record["est_tokens"] == tokens.savings_lower(doc, out)


def test_a_candidate_that_is_not_smaller_is_never_admitted():
    doc = _doc()
    sel = cand.select(doc, [cand.Candidate("same", doc, len(doc))])
    assert sel.name == "baseline" and sel.payload == doc
    assert sel.rejected[0]["admission_basis"] == "no-character-reduction"


# ------------------------------------------------------------------ section 2: verification before emission

def test_a_pointer_without_a_valid_artifact_is_rejected(tmp_path):
    """The recovery artifact must be valid before a candidate carrying its pointer is emitted."""
    doc = _doc(200)
    kept = "\n".join(doc.splitlines()[:20])
    # An absolute path that cannot exist. A relative one resolved against the process's working directory, so on a
    # runner where an earlier test had left a .hookbrake/artifacts/abc.log in the repository root the "missing artifact"
    # case was not missing, and the candidate was accepted.
    absent = tmp_path / "absent" / "abc.log"
    payload = kept + f"\n[hookbrake: raw log: {absent}]"
    assert len(payload) < len(doc)
    missing = cand.select(doc, [cand.Candidate("digest", payload, len(doc) - 10, cand.ARTIFACT, None)],
                          same_class_ok=True)
    assert missing.name == "baseline", (
        # The selection record and the rejection list are the only way to see WHY a candidate was admitted, and this
        # assertion failed on Windows with the digest candidate admitted. Printing them makes the next run diagnosable
        # rather than a second guess.
        f"expected the baseline, got {missing.name!r}; rejected={missing.rejected!r}; "
        f"record={missing.record!r}")
    assert missing.rejected[0]["admission_basis"] == "verification-failed"
    assert "pointer without an artifact" in missing.rejected[0]["verification"]

    artifact = tmp_path / "abc.log"
    artifact.write_bytes(doc.encode("utf-8"))  # binary: write_text would make it CRLF on Windows, and the
    # verifier compares the original bytes, so the artifact would be refused for a reason the test did not mean
    ok = cand.select(doc, [cand.Candidate("digest", payload, len(doc) - 10, cand.ARTIFACT, str(artifact))],
                     same_class_ok=True)
    assert ok.name == "digest"


def test_an_empty_artifact_is_rejected(tmp_path):
    doc = _doc()
    empty = tmp_path / "empty.log"
    empty.write_text("")
    payload = "[hookbrake: raw log: .hookbrake/artifacts/empty.log]"
    sel = cand.select(doc, [cand.Candidate("digest", payload, 10, cand.ARTIFACT, str(empty))],
                      same_class_ok=True)
    assert sel.name == "baseline"
    assert "artifact empty" in sel.rejected[0]["verification"]


def test_a_lexical_candidate_is_verified_by_rederiving_it_from_the_original():
    """Verification is a check on the candidate, not a restatement of the strategy name."""
    doc = _doc()
    out = compact_json(doc)
    assert cand.verify(cand.Candidate("json", out, len(out), cand.LEXICAL, body=out), doc).ok
    tampered = out.replace("1.5000", "1.5")
    bad = cand.verify(cand.Candidate("json", tampered, len(tampered), cand.LEXICAL, body=tampered), doc)
    assert not bad.ok


def test_the_security_notice_is_charged_to_both_sides_and_cancels():
    doc = _doc()
    out = compact_json(doc)
    with_notice = cand.select(doc, [cand.Candidate("json", out, len(out), cand.LEXICAL, body=out)],
                              security_chars=120, allow_character_floor=True)
    without = cand.select(doc, [cand.Candidate("json", out, len(out), cand.LEXICAL, body=out)],
                          allow_character_floor=True)
    assert with_notice.record["security_chars"] == 120
    assert with_notice.record["net_chars"] == without.record["net_chars"]
    assert with_notice.name == "json", "a mandatory notice may not suppress an otherwise profitable candidate"


# ------------------------------------------------------------------ section 2: the stage sequence

def test_the_pipeline_runs_the_documented_stage_order(tmp_path):
    doc = _doc()
    out = compact_json(doc)
    pipe = cand.Pipeline()
    pipe.capture(doc).security(doc, notice="[hookbrake] Redacted 1 secret(s)").baseline()
    pipe.add("json", out, len(out), cand.LEXICAL, body=out)
    with pytest.raises(RuntimeError):
        pipe.emission()
    sel = pipe.decide(allow_character_floor=True)
    assert sel.name == "json"
    assert pipe.emission() == sel.payload, "emission must be the selected payload, byte for byte"
    assert pipe.record()["candidate"] == "json"


def test_an_addition_inside_the_candidate_is_charged_against_the_saving():
    """A pointer or an addition that makes the payload unprofitable turns the decision back to the baseline."""
    doc = _doc()
    out = compact_json(doc)
    payload = out + "\n" + ("x" * (len(doc) - len(out) + 50))
    sel = cand.select(doc, [cand.Candidate("json+addition", payload, len(out), cand.LEXICAL, body=out)])
    assert sel.name == "baseline"
    assert sel.rejected[0]["net_chars"] < 0
