"""Guard against running this suite against a different checkout's package.

The venv used for testing (`~/venv-arm`) has an editable install that resolves `hookbrake` to another tree
(`~/work/hb-arm`). A bare `pytest` in this repo therefore imports that package while running these tests, and the run
passes or fails for reasons that have nothing to do with the code under review. It happened once tonight: four chunks
reported green against the wrong tree before a collection error gave it away.

Set HB_ALLOW_FOREIGN_PACKAGE=1 only when a test genuinely needs a package outside this checkout.
"""
import os
from pathlib import Path

import hookbrake

REPO_ROOT = Path(__file__).resolve().parents[1]
_PKG = Path(hookbrake.__file__).resolve()
if os.environ.get("HB_ALLOW_FOREIGN_PACKAGE") != "1" and REPO_ROOT not in _PKG.parents:
    raise RuntimeError(
        f"tests are running against {_PKG}, which is outside this checkout ({REPO_ROOT}). "
        f"Run with PYTHONPATH=src, or set HB_ALLOW_FOREIGN_PACKAGE=1 if that is deliberate."
    )
