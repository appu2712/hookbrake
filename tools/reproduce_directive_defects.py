import io, os, sys, json, contextlib
from unittest import mock
root = sys.argv[1]
sys.path.insert(0, os.path.join(root, "src"))
import hookbrake
print("tree:", root, "hookbrake from", os.path.dirname(hookbrake.__file__))

# --- defect 1: number lexemes
from hookbrake.shapes import compact_json
ROW = ('{"price": 1.5000, "m": 0.12345678901234567890123456789, "e": 1e-7, "nz": -0, "name": "\\u0041"}')
src = "[\n" + ",\n".join([ROW] * 8) + "\n]"
out = compact_json(src)
print("1. lexemes preserved:", None if out is None else all(k in out for k in ("1.5000","1e-7","\\u0041","0.12345678901234567890123456789")))
print("   sample:", (out or "")[:90])

# --- defect 2: NaN through the controller
from hookbrake.netbenefit import Recovery, decide, UNKNOWN
b = Recovery(0.1, float("nan"), 0.0, 0).bound()
print("2a. Recovery(nan).bound() ->", b[0], "|", b[1])
kw = dict(recovery=Recovery(0.0, 0, 0.0, 0), exposures=1, estimation_uncertainty=0.5, information_loss=False,
          extra_model_calls=0, extra_tool_calls=0, polling=0, fresh_cached_split="known",
          host_capability=0, calibration="heuristic-wide")
d = decide(original_tokens=40_000, optimized_tokens=8_000, safety_margin_tokens=float("nan"), **kw)
print("2b. safety_margin=nan -> admitted:", d.admitted, "|", d.reason[:80])

# --- defect 3: artificial trailing newline
from hookbrake.wrapper import run_wrapped_command
from hookbrake.config import HookBrakeConfig
import tempfile
from pathlib import Path
tmp = Path(tempfile.mkdtemp())
cfg = HookBrakeConfig(home_dir=tmp / "hb"); cfg.compact_threshold_chars = 2000
cfg.digest_min_chars = 0; cfg.prefetch_definitions = False
buf = io.StringIO()
with mock.patch.dict(os.environ, {"HOOKBRAKE_WRAP_MODE": "hold"}):
    with mock.patch.object(sys, "stdout", buf), mock.patch.object(sys, "stderr", io.StringIO()):
        run_wrapped_command([sys.executable, "-c", "print('abc', end='')"], session_id="s", cwd=str(tmp), config=cfg)
print("3. wrapped stdout for a command printing 'abc' with no newline:", repr(buf.getvalue()))
