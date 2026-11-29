import json
from pathlib import Path

from hookbrake.audit import audit_sessions

def _claude(path, outcomes, edit_after=None):
    recs = []
    for i, err in enumerate(outcomes):
        recs.append({"message": {"role": "assistant", "content": [{"type": "tool_use", "id": f"t{i}", "name": "Bash", "input": {"command": "pytest"}}]}})
        block = {"type": "tool_result", "tool_use_id": f"t{i}", "content": "out"}
        if err is not None:
            block["is_error"] = err
        recs.append({"message": {"role": "user", "content": [block]}})
        if edit_after == i:
            recs.append({"message": {"role": "assistant", "content": [{"type": "tool_use", "id": "e", "name": "Edit", "input": {"file_path": "a"}}]}})
    path.write_text("\n".join(json.dumps(r) for r in recs) + "\n")

def _codex(path, outputs):
    recs = []
    for i, out in enumerate(outputs):
        recs.append({"type": "response_item", "payload": {"type": "function_call", "name": "shell", "arguments": "{\"command\": [\"pytest\"]}", "call_id": str(i)}})
        recs.append({"type": "response_item", "payload": {"type": "function_call_output", "call_id": str(i), "output": out}})
    path.write_text("\n".join(json.dumps(r) for r in recs) + "\n")

def _loops(path):
    return audit_sessions(agent="all", target_path=path).stalled_loops

def test_repeated_claude_failures_counted(tmp_path):
    f = tmp_path / "a.jsonl"; _claude(f, [True] * 4)
    (l,) = _loops(f)
    assert (l.kind, l.repeats, l.failed, l.unknown) == ("confirmed_failure", 4, 4, 0)

def test_repeated_claude_successes_not_failure(tmp_path):
    f = tmp_path / "a.jsonl"; _claude(f, [False] * 5)
    assert _loops(f) == []

def test_missing_is_error_is_unknown_not_stall(tmp_path):
    f = tmp_path / "a.jsonl"; _claude(f, [None] * 4)
    (l,) = _loops(f)
    assert (l.kind, l.failed, l.unknown) == ("unknown_result", 0, 4)

def test_success_ends_failure_streak(tmp_path):
    f = tmp_path / "a.jsonl"; _claude(f, [True, True, False, True])
    assert _loops(f) == []

def test_failures_after_success_still_detected(tmp_path):
    for name, seq, expect in [
        ("a", [False, True, True, True, True], [4]),
        ("b", [True, True, False, True, True, True, True], [4]),
        ("c", [True, True, True, True, False], [4]),
        ("d", [True, True, False, True, True], []),
        ("e", [True, True, True, False, True, True, True], [3, 3]),
    ]:
        f = tmp_path / (name + ".jsonl"); _claude(f, seq)
        assert [l.repeats for l in _loops(f)] == expect, name

def test_edit_resets(tmp_path):
    f = tmp_path / "a.jsonl"; _claude(f, [True, True], edit_after=1)
    assert _loops(f) == []

def test_codex_exit_code_and_unknown(tmp_path):
    f = tmp_path / "a.jsonl"
    _codex(f, [json.dumps({"output": "x", "metadata": {"exit_code": 1}})] * 3)
    assert (_loops(f)[0].failed, _loops(f)[0].unknown) == (3, 0)
    g = tmp_path / "b.jsonl"; _codex(g, ["plain text"] * 3)
    assert (_loops(g)[0].kind, _loops(g)[0].unknown) == ("unknown_result", 3)

def test_codex_success_not_flagged(tmp_path):
    f = tmp_path / "a.jsonl"
    _codex(f, [json.dumps({"output": "x", "metadata": {"exit_code": 0}})] * 4)
    assert _loops(f) == []

def test_many_successes_reported_as_successful(tmp_path):
    f = tmp_path / "a.jsonl"; _claude(f, [False] * 25)
    (l,) = _loops(f)
    assert (l.kind, l.repeats, l.failed, l.unknown) == ("successful_repeat", 25, 0, 0)


def _claude_parallel(path, ids, order, errs):
    recs = [{"message": {"role": "assistant", "content": [{"type": "tool_use", "id": i, "name": "Bash", "input": {"command": "pytest"}}]}} for i in ids]
    for i in order:
        recs.append({"message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": i, "content": "x", "is_error": errs[i]}]}})
    path.write_text("\n".join(json.dumps(r) for r in recs) + "\n")

def test_out_of_order_results_link_by_id(tmp_path):
    f = tmp_path / "a.jsonl"
    ids = ["p1", "p2", "p3", "p4"]
    _claude_parallel(f, ids, ["p4", "p1", "p2", "p3"], {"p1": True, "p2": True, "p3": True, "p4": False})
    # call order p1..p4 = error, error, error, ok: one run of 3
    assert [l.repeats for l in _loops(f)] == [3]

def test_success_label_counts_only_successes(tmp_path):
    f = tmp_path / "a.jsonl"; _claude(f, [False] * 30 + [True] * 3)
    kinds = sorted((l.kind, l.repeats) for l in _loops(f))
    assert kinds == [("confirmed_failure", 3), ("successful_repeat", 30)]
    g = tmp_path / "b.jsonl"; _claude(g, [False] * 10 + [True] * 3 + [False] * 10)
    assert sorted((l.kind, l.repeats) for l in _loops(g)) == [("confirmed_failure", 3), ("successful_repeat", 20)]

def test_unknown_segments_split_at_success(tmp_path):
    f = tmp_path / "a.jsonl"; _claude(f, [None, None, False, None, None, None])
    assert [(l.kind, l.repeats) for l in _loops(f)] == [("unknown_result", 3)]


def test_unanswered_id_call_does_not_take_idless_result(tmp_path):
    def call(i):
        c = {"type": "tool_use", "name": "Bash", "input": {"command": "pytest"}}
        if i is not None:
            c["id"] = i
        return {"message": {"role": "assistant", "content": [c]}}
    def res(err):
        return {"message": {"role": "user", "content": [{"type": "tool_result", "content": "x", "is_error": err}]}}
    # call with id and NO result first, then three id-less failing calls with id-less results
    recs = [call("lost")] + [x for _ in range(3) for x in (call(None), res(True))]
    f = tmp_path / "a.jsonl"
    f.write_text("\n".join(json.dumps(r) for r in recs) + "\n")
    (l,) = _loops(f)
    assert (l.kind, l.repeats, l.failed, l.unknown) == ("confirmed_failure", 4, 3, 1)

# unittest discovery collects only TestCase classes; expose the module-level
# pytest-style functions above to `python -m unittest discover` via the
# load_tests protocol so CI (unittest) and local pytest run the same tests.
def load_tests(loader, tests, pattern):
    import tempfile
    import unittest as _ut

    suite = _ut.TestSuite()
    for _name, _fn in sorted(globals().items()):
        if not (_name.startswith("test_") and callable(_fn)):
            continue

        def _make(f, name):
            def _run():
                if "tmp_path" in f.__code__.co_varnames[: f.__code__.co_argcount]:
                    from pathlib import Path
                    with tempfile.TemporaryDirectory() as _td:
                        f(Path(_td))
                else:
                    f()
            _run.__name__ = name
            _run.__qualname__ = name
            return _run

        suite.addTest(_ut.FunctionTestCase(_make(_fn, _name)))
    return suite
