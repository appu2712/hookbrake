
# --- v3c-nodigest ablation arm (PREDICTION-DEP7-ABLATION) ---------------------
# F1 (digest path: mask-at-birth + F3 redirect digest + test-log digestion) is
# disabled in this build. The F1-surface assertions below encode v3c-full
# behavior and are maintained on review/v3c-r; here they are skipped so the
# rest of the suite still gates regressions.
_NODIGEST_F1_SKIP = {
    "tests/test_artifact_retrieval.py::TestArtifactRetrieval::test_artifact_written_0600",
    "tests/test_artifact_retrieval.py::TestArtifactRetrieval::test_bounded_default_with_omission_notice",
    "tests/test_artifact_retrieval.py::TestArtifactRetrieval::test_cross_home_miss",
    "tests/test_artifact_retrieval.py::TestArtifactRetrieval::test_full_roundtrip_byte_exact",
    "tests/test_artifact_retrieval.py::TestArtifactRetrieval::test_lines_middle_range",
    "tests/test_artifact_retrieval.py::TestArtifactRetrieval::test_symlink_target_refused",
    "tests/test_compaction_min_input.py::TestWiring::test_off_by_default_compacts",
    "tests/test_marker_goldens.py::TestRealWrapStdoutGoldens::test_wrap_stdout_handle_mode_golden",
    "tests/test_marker_goldens.py::TestRealWrapStdoutGoldens::test_wrap_stdout_path_mode_golden",
    "tests/test_redaction_across_thresholds.py::TestRealOutputInterleavedSecret::test_redact_compact_through_real_cli",
    "tests/test_redactor_passthrough.py::TestPassthroughBoundary::test_default_threshold_edge_through_wrap",
    "tests/test_redirect_birth_digest.py::TestRedirectBirthDigest::test_absolute_and_quoted_paths",
    "tests/test_redirect_birth_digest.py::TestRedirectBirthDigest::test_large_redirected_log_is_digested",
    "tests/test_redirect_birth_digest.py::TestRedirectBirthDigest::test_small_redirected_log_is_digested_v3c",
    "tests/test_rerun_delta.py::WrapRerun::test_same_then_delta",
    "tests/test_wrap_cmd_file.py::TestWrapCmdFileEndToEnd::test_pipes_redirects_quotes_dollar_newline_match_direct_shell",
    "tests/test_wrap_recovery.py::TestWrapRecovery::test_byte_exact_recovery_except_redacted",
}


def pytest_collection_modifyitems(items):
    import pytest as _pt
    for _it in items:
        if _it.nodeid in _NODIGEST_F1_SKIP:
            _it.add_marker(_pt.mark.skip(reason="F1 disabled in v3c-nodigest ablation arm; assertion maintained on review/v3c-r"))
