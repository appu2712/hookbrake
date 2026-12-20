"""Model-specific tokenizer calibration: a reproducible corpus and the error measures the admission decision needs.

The earlier experiment used sixteen hand-picked samples across five classes. It showed the heuristic is biased; it
could not bound the bias, and it said nothing about the quantity the optimiser actually depends on, which is the
*difference* between two token counts. This module fixes both: a deterministic corpus that covers the content the
product sees, a calibration/held-out split that keeps near-duplicate families on one side, and error measures
reported per class, including candidate-comparison error.

Everything here is standard library and deterministic. The exact counter is passed in, so this module never imports an
optional tokenizer package and never reaches the network: with no counter available it reports that the error is
unmeasured rather than reporting zero.
"""

from __future__ import annotations

import hashlib
import json
import statistics
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

Counter = Callable[[str], int]

# The corpus classes the fifth directive names. Each sample carries one, so a class that stops being generated is
# visible in the report rather than silently missing.
REQUIRED_CLASSES: Tuple[str, ...] = (
    "python", "c", "cpp", "rust", "go", "java", "javascript", "typescript",
    "shell", "terminal_output", "compiler_diagnostics", "test_output",
    "json", "yaml", "xml", "csv", "toml", "sql", "database_response",
    "markdown", "prose_en", "prose_multilingual", "cjk", "indic", "emoji_unicode",
    "minified_source", "punctuation_heavy", "stack_trace", "repeated_template", "mixed_tool_response",
)


@dataclass(frozen=True)
class Sample:
    """One corpus entry. `family` groups near-duplicates, and the split is decided per family."""

    family: str
    cls: str
    text: str
    # A realistic optimised form of the same content, used to measure candidate-comparison error. None when the
    # sample has no natural optimised form (prose, for instance).
    candidate: Optional[str] = None

    @property
    def side(self) -> str:
        """'calibration' or 'heldout', fixed per family so near-duplicates never straddle the split."""
        digest = hashlib.sha256(self.family.encode("utf-8")).digest()
        return "calibration" if digest[0] % 10 < 7 else "heldout"


def _py(n: int) -> str:
    body = "\n".join(f"def handler_{i}(payload: dict) -> Optional[str]:\n"
                     f"    if not payload.get('id'):\n        return None\n"
                     f"    return str(payload['id']).strip()" for i in range(n))
    return body + "\n"


def _c(n: int) -> str:
    body = "\n".join(f"static int add_{i}(int a, int b) {{ return a + b; }}" for i in range(n))
    return "#include <stdio.h>\n\n" + body + "\n\nint main(void) { return 0; }\n"


def _cpp(n: int) -> str:
    body = "\n".join(f"template <typename T> T twice_{i}(T v) {{ return v + v; }}" for i in range(n))
    return "#include <vector>\n#include <string>\n\n" + body + "\n"


def _rust(n: int) -> str:
    body = "\n".join(f"pub fn parse_{i}(raw: &str) -> Option<u64> {{ raw.trim().parse().ok() }}" for i in range(n))
    return "use std::collections::HashMap;\n\n" + body + "\n"


def _go(n: int) -> str:
    body = "\n".join(f"func Parse{i}(raw string) (int, error) {{ return strconv.Atoi(raw) }}" for i in range(n))
    return 'package main\n\nimport "strconv"\n\n' + body + "\n"


def _java(n: int) -> str:
    body = "\n".join(f"    public static int add{i}(int a, int b) {{ return a + b; }}" for i in range(n))
    return "public class Main {\n" + body + "\n    public static void main(String[] a) {}\n}\n"


def _js(n: int) -> str:
    body = "\n".join(f"export const pick{i} = (row) => (row && row.id ? row.id : null);" for i in range(n))
    return body + "\n"


def _ts(n: int) -> str:
    body = "\n".join(f"export function pick{i}(row: {{ id?: string }}): string | null {{ return row.id ?? null; }}"
                     for i in range(n))
    return body + "\n"


def _shell(n: int) -> str:
    return "\n".join(f"for f in src/*.py; do python3 -m compileall -q \"$f\" || exit 1; done" for _ in range(n)) + "\n"


def _terminal(n: int) -> str:
    rows = []
    for i in range(n):
        rows.append(f"\x1b[32mPASSED\x1b[0m tests/test_mod_{i}.py::test_case_{i}")
        rows.append(f"  downloading package {i}  [=====>     ] {i * 7 % 100}%")
    return "\n".join(rows) + "\n"


def _diagnostics(n: int) -> str:
    return "\n".join(
        f"src/mod_{i}.c:{i * 3 + 1}:{i % 9 + 1}: error: implicit declaration of function 'helper_{i}' "
        f"[-Werror=implicit-function-declaration]" for i in range(n)) + "\n"


def _test_output(n: int) -> str:
    rows = []
    for i in range(n):
        rows.append(f"tests/test_mod_{i}.py::test_case_{i} FAILED")
        rows.append(f"E   assert {i} == {i + 1}")
    rows.append(f"{n} failed, {n * 3} passed in 1.20s")
    return "\n".join(rows) + "\n"


def _json(n: int) -> str:
    rows = [{"id": i, "price": round(1.5 + i, 4), "name": f"item {i}", "tags": ["a", "b"]} for i in range(n)]
    return json.dumps({"rows": rows, "total": n}, indent=2) + "\n"


def _json_min(n: int) -> str:
    rows = [{"id": i, "price": round(1.5 + i, 4), "name": f"item {i}", "tags": ["a", "b"]} for i in range(n)]
    return json.dumps({"rows": rows, "total": n}, separators=(",", ":")) + "\n"


def _yaml(n: int) -> str:
    return "services:\n" + "".join(
        f"  worker_{i}:\n    image: repo/worker:{i}\n    replicas: {i % 5 + 1}\n    environment:\n"
        f"      - LOG_LEVEL=info\n" for i in range(n))


def _xml(n: int) -> str:
    return "<report>\n" + "".join(
        f'  <case id="{i}" status="failed"><message>expected {i}, got {i + 1}</message></case>\n'
        for i in range(n)) + "</report>\n"


def _csv(n: int) -> str:
    rows = ["id,name,price,qty"]
    rows += [f"{i},item {i},{1.5 + i:.4f},{i % 7 + 1}" for i in range(n)]
    return "\n".join(rows) + "\n"


def _toml(n: int) -> str:
    return "".join(f"[package.dep_{i}]\nversion = \"{i}.0.{i}\"\nfeatures = [\"std\", \"serde\"]\n"
                   for i in range(n))


def _sql(n: int) -> str:
    return "\n".join(f"SELECT id, name, price FROM items WHERE price > {i} ORDER BY id DESC LIMIT {i + 1};"
                     for i in range(n)) + "\n"


def _db_response(n: int) -> str:
    rows = [" id | name        | price ", "----+-------------+-------"]
    rows += [f"{i:3d} | item {i:<6} | {1.5 + i:.4f}" for i in range(n)]
    rows.append(f"({n} rows)")
    return "\n".join(rows) + "\n"


def _markdown(n: int) -> str:
    return "".join(f"## Section {i}\n\n- point one about section {i}\n- point two about section {i}\n\n" for i in range(n))


def _prose_en(n: int) -> str:
    return ("The wrapper keeps the original output and shows the model a bounded view of it, which is only worth "
            "doing when the saved tokens exceed the cost of the pointer. ") * n


def _prose_multi(n: int) -> str:
    return ("Le réglage garde la sortie d'origine et n'affiche qu'une vue bornée ; Größe, naïve, coöperate. "
            "El ajuste conserva la salida original y muestra solo una vista acotada. ") * n


def _cjk(n: int) -> str:
    return ("日本語のテキストです。中文测试文本，包含标点符号。한국어 텍스트입니다. " * n) + "\n"


def _indic(n: int) -> str:
    return ("यह एक परीक्षण वाक्य है। यह दूसरा वाक्य है। "
            "এটি একটি পরীক্ষা বাক্য। இது ஒரு சோதனை வாக்கியம். " * n) + "\n"


def _emoji(n: int) -> str:
    return ("ship it 🚀🔥✅👩‍💻🧪🇮🇳👍🏽👨‍👩‍👧‍👦 " * n) + "\n"


def _minified(n: int) -> str:
    return ("!function(e){var t={};function r(n){if(t[n])return t[n].exports;var o=t[n]={i:n,l:!1,exports:{}};"
            "return e[n].call(o.exports,o,o.exports,r),o.l=!0,o.exports}" * n) + "\n"


def _punct(n: int) -> str:
    return ("(((((((((( %%%%%% ;;;;;;;;;; :::::::::: !!!!!!!!!! )))))))))) {{{{{{{{{{ " * n) + "\n"


def _trace(n: int) -> str:
    rows = ["Traceback (most recent call last):"]
    for i in range(n):
        rows.append(f'  File "/app/src/mod_{i}.py", line {i + 10}, in handler_{i}')
        rows.append(f"    return payload['key_{i}']['value']")
    rows.append("KeyError: 'value'")
    return "\n".join(rows) + "\n"


def _template(n: int) -> str:
    return "".join(f"[worker-{i}] connecting to queue\n[worker-{i}] ready, awaiting jobs\n" for i in range(n))


def _mixed(n: int) -> str:
    return (f"$ pytest -q\n{_test_output(n)}\n$ cat report.json\n{_json(n)}\n$ git status\n"
            "On branch main\nnothing to commit, working tree clean\n")


# (family, class, builder, repetitions) — repetitions vary within a family so the split is not the only thing
# keeping near-duplicates apart.
_BUILDERS = (
    ("python-core", "python", _py, (2, 4, 6, 9, 12)),
    ("python-handlers", "python", _py, (7, 10, 14, 18, 24)),
    ("c-core", "c", _c, (2, 4, 6, 9, 12)),
    ("cpp-core", "cpp", _cpp, (2, 4, 6, 9, 12)),
    ("rust-core", "rust", _rust, (2, 4, 6, 9, 12)),
    ("go-core", "go", _go, (2, 4, 6, 9, 12)),
    ("java-core", "java", _java, (2, 4, 6, 9, 12)),
    ("js-core", "javascript", _js, (2, 4, 6, 9, 12)),
    ("ts-core", "typescript", _ts, (2, 4, 6, 9, 12)),
    ("shell-loop", "shell", _shell, (1, 2, 3, 5, 8)),
    ("terminal-progress", "terminal_output", _terminal, (2, 4, 8, 12, 20)),
    ("compiler-diag", "compiler_diagnostics", _diagnostics, (2, 4, 7, 11, 16)),
    ("pytest-out", "test_output", _test_output, (2, 4, 7, 11, 16)),
    ("json-pretty", "json", _json, (2, 4, 6, 10, 16)),
    ("yaml-config", "yaml", _yaml, (2, 4, 6, 9, 12)),
    ("xml-report", "xml", _xml, (2, 4, 6, 9, 12)),
    ("csv-rows", "csv", _csv, (2, 5, 9, 14, 20)),
    ("toml-manifest", "toml", _toml, (2, 4, 6, 9, 12)),
    ("sql-queries", "sql", _sql, (2, 4, 7, 11, 16)),
    ("db-table", "database_response", _db_response, (2, 5, 9, 14, 20)),
    ("markdown-doc", "markdown", _markdown, (2, 4, 6, 9, 12)),
    ("prose-en", "prose_en", _prose_en, (1, 2, 3, 5, 8)),
    ("prose-multi", "prose_multilingual", _prose_multi, (1, 2, 3, 5, 8)),
    ("cjk-text", "cjk", _cjk, (1, 2, 3, 5, 8)),
    ("indic-text", "indic", _indic, (1, 2, 3, 5, 8)),
    ("emoji-seq", "emoji_unicode", _emoji, (1, 2, 3, 5, 8)),
    ("minified-js", "minified_source", _minified, (1, 2, 3, 5, 8)),
    ("punct-heavy", "punctuation_heavy", _punct, (1, 2, 3, 5, 8)),
    ("py-trace", "stack_trace", _trace, (2, 4, 7, 11, 16)),
    ("worker-template", "repeated_template", _template, (3, 6, 10, 15, 22)),
    ("mixed-response", "mixed_tool_response", _mixed, (2, 4, 6, 9, 12)),
)


def corpus() -> List[Sample]:
    """The whole corpus, deterministic: same bytes and same split on every machine and every run."""
    out: List[Sample] = []
    for family, cls, build, reps in _BUILDERS:
        for rep in reps:
            out.append(Sample(family=family, cls=cls, text=build(rep)))
    # Optimised forms for the samples that have a natural one, so candidate-comparison error is measured on the same
    # content the optimiser will actually transform.
    for rep in (2, 5, 9, 14, 20):
        out.append(Sample("json-minify", "json", _json(rep), _json_min(rep)))
        out.append(Sample("log-dedup", "repeated_template", _template(rep),
                          "".join("[worker-0] connecting to queue\n[worker-0] ready, awaiting jobs\n" for _ in range(rep))))
        out.append(Sample("ansi-strip", "terminal_output", _terminal(rep), _terminal(rep).replace("\x1b[32m", "")
                          .replace("\x1b[0m", "")))
    return out


def split(samples: Sequence[Sample]) -> Tuple[List[Sample], List[Sample]]:
    """(calibration, heldout), decided per family so no near-duplicate pair straddles the boundary."""
    cal = [s for s in samples if s.side == "calibration"]
    held = [s for s in samples if s.side == "heldout"]
    return cal, held


@dataclass
class ClassError:
    cls: str
    count: int
    signed_mean: float
    mean_abs: float
    median_abs: float
    p90_abs: float
    p99_abs: float
    worst_abs: float
    worst_sample: str
    relative_mean: float


@dataclass
class CandidateError:
    """Candidate-comparison error: the estimate of the *difference* against the exact difference."""

    count: int
    signed_mean: float
    mean_abs: float
    worst_abs: float
    worst_sample: str
    sign_flips: int
    # Decisions where the estimate said "this candidate saves tokens" and the exact count agreed.
    agreement: float


@dataclass
class Report:
    identity: Dict[str, str]
    calibration_count: int
    heldout_count: int
    classes: Dict[str, ClassError] = field(default_factory=dict)
    candidate: Optional[CandidateError] = None
    overall: Optional[ClassError] = None
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return {
            "identity": self.identity,
            "calibration_count": self.calibration_count,
            "heldout_count": self.heldout_count,
            "overall": None if self.overall is None else self.overall.__dict__,
            "candidate": None if self.candidate is None else self.candidate.__dict__,
            "classes": {k: v.__dict__ for k, v in self.classes.items()},
            "notes": self.notes,
        }


def _pct(values: Sequence[float], q: float) -> float:
    """Nearest-rank percentile: no interpolation, so a reported p99 is a value that actually occurred."""
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
    return ordered[idx]


def _class_error(cls: str, rows: Sequence[Tuple[str, float, float]]) -> ClassError:
    """rows: (label, signed_error, relative_error)."""
    signed = [r[1] for r in rows]
    abses = [abs(r[1]) for r in rows]
    worst = max(range(len(rows)), key=lambda i: abses[i]) if rows else 0
    return ClassError(
        cls=cls,
        count=len(rows),
        signed_mean=statistics.fmean(signed) if signed else 0.0,
        mean_abs=statistics.fmean(abses) if abses else 0.0,
        median_abs=statistics.median(abses) if abses else 0.0,
        p90_abs=_pct(abses, 0.90),
        p99_abs=_pct(abses, 0.99),
        worst_abs=abses[worst] if abses else 0.0,
        worst_sample=rows[worst][0] if rows else "",
        relative_mean=statistics.fmean([r[2] for r in rows]) if rows else 0.0,
    )


def measure(counter: Counter, samples: Sequence[Sample], identity: Optional[Dict[str, str]] = None) -> Report:
    """Measure the heuristic against `counter` on `samples`, per class and overall.

    Errors are token counts, not characters, and they are signed so an underestimate is distinguishable from an
    overestimate. Candidate-comparison error is measured only on samples that carry an optimised form.
    """
    from .tokens import estimate

    cal, held = split(samples)
    per_class: Dict[str, List[Tuple[str, float, float]]] = {}
    all_rows: List[Tuple[str, float, float]] = []
    cand_rows: List[Tuple[str, float, float]] = []
    for s in samples:
        exact = counter(s.text)
        if exact <= 0:
            continue
        guess = estimate(s.text).expected
        err = float(guess - exact)
        rel = err / exact
        per_class.setdefault(s.cls, []).append((s.family, err, rel))
        all_rows.append((s.family, err, rel))
        if s.candidate is not None:
            exact_c = counter(s.candidate)
            guess_c = estimate(s.candidate).expected
            cand_rows.append((s.family, float((guess_c - guess) - (exact_c - exact)),
                              abs(float(guess_c - guess)) / max(1.0, float(abs(exact_c - exact)))))
    report = Report(identity=identity or {}, calibration_count=len(cal), heldout_count=len(held))
    report.classes = {cls: _class_error(cls, rows) for cls, rows in sorted(per_class.items())}
    report.overall = _class_error("all", all_rows)
    if cand_rows:
        sign_flips = 0
        agree = 0
        for s in samples:
            if s.candidate is None:
                continue
            exact = counter(s.text)
            exact_c = counter(s.candidate)
            guess = estimate(s.text).expected
            guess_c = estimate(s.candidate).expected
            exact_delta = exact_c - exact
            guess_delta = guess_c - guess
            if exact_delta != 0 and (exact_delta > 0) != (guess_delta > 0):
                sign_flips += 1
            if (exact_delta < 0) == (guess_delta < 0):
                agree += 1
        report.candidate = CandidateError(
            count=len(cand_rows),
            signed_mean=statistics.fmean([r[1] for r in cand_rows]),
            mean_abs=statistics.fmean([abs(r[1]) for r in cand_rows]),
            worst_abs=max(abs(r[1]) for r in cand_rows),
            worst_sample=max(cand_rows, key=lambda r: abs(r[1]))[0],
            sign_flips=sign_flips,
            agreement=agree / len(cand_rows),
        )
    missing = [c for c in REQUIRED_CLASSES if c not in report.classes]
    if missing:
        report.notes.append("classes with no measured sample: " + ", ".join(missing))
    return report


def estimate_expected(text: str) -> int:
    """The heuristic's point estimate for a payload, which is what the calibration measures."""
    from .tokens import estimate

    return estimate(text).expected


def provider_identity(model: str) -> Dict[str, str]:
    """Exact tokenizer identity for the report: package, version, encoding and the model mapping that was used.

    A model with no local counter is reported as unmeasured. It is never filled in from another family's numbers,
    because a Claude or Gemini count taken from an OpenAI encoding is not a measurement of that provider.
    """
    from .tokenizers import provider_for

    p = provider_for(model)
    ident = {"model": model, "family": p.family, "available": str(p.available).lower(),
             "exact_for_payload": str(p.exact).lower(), "detail": p.reason}
    if p.family in ("o200k_base", "cl100k_base"):
        try:
            import importlib.metadata as md

            ident["package"] = "tiktoken"
            ident["package_version"] = md.version("tiktoken")
        except Exception:  # noqa: BLE001
            ident["package_version"] = "unknown"
        ident["encoding"] = p.family
    return ident


def format_report(report: Report, side: str = "all") -> str:
    """A compact text report. Signed error first, because direction is what tells an unsafe optimiser from a shy one."""
    lines = [f"tokenizer identity: {json.dumps(report.identity, sort_keys=True)}",
             f"samples: calibration {report.calibration_count}, heldout {report.heldout_count} (side reported: {side})"]
    if report.overall is None:
        lines.append("no exact counter was available: error is unmeasured, not zero")
        return "\n".join(lines)
    o = report.overall
    lines.append(f"overall: n={o.count} signed_mean={o.signed_mean:+.1f} mean_abs={o.mean_abs:.1f} "
                 f"median_abs={o.median_abs:.1f} p90={o.p90_abs:.1f} p99={o.p99_abs:.1f} worst={o.worst_abs:.1f} "
                 f"({o.worst_sample})")
    for cls, e in report.classes.items():
        lines.append(f"  {cls:<22} n={e.count:<3} signed={e.signed_mean:+7.1f} mean_abs={e.mean_abs:6.1f} "
                     f"p90={e.p90_abs:6.1f} worst={e.worst_abs:6.1f} rel={e.relative_mean:+.1%}")
    if report.candidate is not None:
        c = report.candidate
        lines.append(f"candidate comparison: n={c.count} signed_mean={c.signed_mean:+.1f} mean_abs={c.mean_abs:.1f} "
                     f"worst={c.worst_abs:.1f} ({c.worst_sample}) sign_flips={c.sign_flips} "
                     f"agreement={c.agreement:.0%}")
    for note in report.notes:
        lines.append(f"note: {note}")
    return "\n".join(lines)
