"""Regression tests for the _clip_line no-growth guard.

Defect: for lines just over the 400-char trigger, the clipped form (windows plus
two notes, one reading "clipped 0 chars") was LONGER than the line itself, for
both the no-marker and the single-marker-at-start paths. The guard returns the
line unchanged whenever the clipped form would not shorten it.

Invariants pinned here:
- sweep: _clip_line never returns more characters than it received, for any
  line length 400..900, with and without markers;
- differential: every case where the pre-guard code DID shorten is byte-identical
  to the pre-guard output (golden sha256 recorded from base f324b92 + dfd129f);
- retention: marker windows and start/mid/end windows still carry their content;
- artifact: compact_output still saves the full original byte-identically when a
  would-grow line rides inside a larger compacted output.
"""
import hashlib
from pathlib import Path

from hookbrake.compactor import _clip_line, compact_output


def _long_json():
    return ("{" + ",".join(f'"k{i}": "v{i}"' for i in range(1500))
            + ',"needle_flag": "ROLLBACK_REQUIRED",'
            + ",".join(f'"z{i}": {i}' for i in range(1500)) + "}")


# Golden outputs of the pre-guard code, recorded on the base commit. Every case
# here SHORTENED under the old code, so the guard must not change them at all.
GOLDENS = {
    "long_json_42k": (_long_json(), 444, "87b74bc78625a66b80b900c83dedb88d6c19dda2f3144cd47ce54de86d2a7a76"),
    "marker_90pct": ("a" * 18000 + " error: BOOM " + "b" * 2000, 291,
                     "a99b5ffc95777f740b486f6c5a44e988d0ac9bf1919e8ed075a04dee327c129e"),
    "marker_5pct": ("a" * 1000 + " error: BOOM " + "b" * 19000, 289,
                    "1e10e571519cc413926ba09a9e2584465859387179f7657116ad2b5539afe8fa"),
    "three_markers": ("a" * 3000 + " error: E1 " + "b" * 6000 + " fatal: E2 " + "c" * 6000
                      + " panic: E3 " + "d" * 3000, 652,
                      "32a6494a1e0fcdf4b157b655aac93e808f0dc7ddbcae179167d3f1e052806df8"),
    "five_markers": ("a" * 1000 + " error: E1 " + "b" * 2000 + " error: E2 " + "c" * 1000
                     + "NEEDLE_MID" + "d" * 1000 + " error: E3 " + "e" * 2000 + " error: E4 "
                     + "f" * 1000 + " error: E5 " + "g" * 1000, 648,
                     "3bd788d66585c7b7437fe8a3b2449d7034bc08070f43743c58d9d62d8bb75a24"),
    "marker_at_0_20k": ("error: FIRSTTHINGS " + "a" * 20000, 150,
                        "33e25bc81d08388e9e365f3014b35bc0150ee9044623651653f9740081d8ef06"),
    "marker_at_end": ("a" * 20000 + " error: LASTRESORT", 159,
                      "891bbe3a0a21031deb06a9741022910ffa132fa0394a45737696ec22d5fed6f7"),
    "marker_401_at_350": ("a" * 350 + " error: Z " + "b" * 41, 189,
                          "ca93caa4a88fd1b105dfaa1e4bd059cdded77672900ba94df3afa149e72663e7"),
    "nomarker_437": ("a" * 437, 436, "286c8aff9b12db331bdf2222d0b605fdeac401fa5e6bb59e2f063c3f1d7788d9"),
    "nomarker_500": ("b" * 500, 436, "6d885a21f63d2c7bd1b9543072f5d41796f67e5a2af85e0c850ce9a4cf11785c"),
    "nomarker_900": ("c" * 900, 438, "b6539ba7d1a9240647610ce7c20e2c9924a189a7f37dbcf075b27d4e1fe03eee"),
}


def test_differential_goldens_byte_identical():
    for name, (line, out_len, sha) in GOLDENS.items():
        clipped = _clip_line(line)
        assert len(clipped) == out_len, name
        assert hashlib.sha256(clipped.encode()).hexdigest() == sha, name


def test_sweep_never_grows_no_marker():
    for n in range(400, 901):
        line = "x" * n
        assert len(_clip_line(line)) <= n, n


def test_sweep_never_grows_marker_at_start():
    for n in range(400, 901):
        line = "error: BOOM " + "x" * (n - 12)
        assert len(_clip_line(line)) <= n, n


def test_sweep_never_grows_marker_positions():
    # marker at one-third and two-thirds positions across the band
    for n in range(400, 901):
        line = "x" * (n // 3) + " error: E1 " + "y" * (n - n // 3 - 11)
        assert len(_clip_line(line)) <= n, n


def test_growth_band_returns_input_unchanged():
    # pre-guard code grew every no-marker line of length 401..436
    for n in range(401, 437):
        line = "x" * n
        assert _clip_line(line) == line, n


def test_no_bogus_zero_clip_note():
    line = "x" * 410
    assert "clipped 0 chars" not in _clip_line(line)


def test_marker_windows_retained():
    line = ("a" * 3000 + " error: E1_CRITICAL " + "b" * 6000 + " fatal: E2_CRITICAL "
            + "c" * 6000 + " panic: E3_CRITICAL " + "d" * 3000)
    clipped = _clip_line(line)
    for needle in ("E1_CRITICAL", "E2_CRITICAL", "E3_CRITICAL"):
        assert needle in clipped


def test_no_marker_windows_retained():
    line = "STARTMARKER_" + "a" * 9000 + "MIDMARKER_" + "b" * 9000 + "ENDMARKER_"
    clipped = _clip_line(line)
    assert "STARTMARKER_" in clipped
    assert "ENDMARKER_" in clipped


def test_compact_output_with_would_grow_line(tmp_path: Path):
    # A 410-char no-marker line (would grow under old code) inside a larger
    # output that does compact: the line survives verbatim, the output shrinks,
    # and the raw-log artifact holds the full original byte-identically.
    padding = "\n".join(f"[{i:04d}] compiling unit_{i}.c" for i in range(400))
    # the would-grow line sits in the kept tail, after a failure line forces compaction
    text = padding + "\nmake: *** [app] Failed with status 1\n" + "x" * 410
    r = compact_output(text, threshold_chars=4000, artifacts_dir=tmp_path)
    assert r.was_compacted
    assert r.final_chars < r.original_chars
    assert "x" * 410 in r.text
    assert r.artifact_path is not None
    assert Path(r.artifact_path).read_text(encoding="utf-8") == text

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
