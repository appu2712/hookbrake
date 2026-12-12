"""Keep the fixture projects out of the repository's own pytest run.

Each fixture under benchmarks/tasks/ is a self-contained project with its own tests package. Two of
them are also called `tests`, which collides with the repository's own tests package: from a clean
checkout, `python -m pytest` failed to collect tests/test_linear_rules_equivalence.py because
`tests` had already been imported as a fixture's package. The fixtures are run by
benchmarks/agent_bench.py, each inside its own temporary directory, and are never part of the
repository suite.
"""

collect_ignore_glob = ["*"]
