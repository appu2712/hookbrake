
# --- v3c-nof2 ablation arm (PREDICTION-DEP7-ABLATION) -------------------------
# F2a (command-too-long block) and F2b (edit-guard notice) are disabled in this
# build; these two assertions encode v3c-full F2 behavior (maintained on review/v3c-r).
_NOF2_SKIP = {
    "tests/test_editguard.py::test_full_mode_rewrites_bash_and_guards_patch",
    "tests/test_firewall_performance.py::TestFirewallPerformance::test_long_input_is_bounded_and_explicit",
}


def pytest_collection_modifyitems(items):
    import pytest as _pt
    for _it in items:
        if _it.nodeid in _NOF2_SKIP:
            _it.add_marker(_pt.mark.skip(reason="F2a/F2b disabled in v3c-nof2 ablation arm; assertion maintained on review/v3c-r"))
