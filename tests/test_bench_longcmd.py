"""The long-command family seeds a break, and its reference solution restores it - without running the slow suite."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import bench_longcmd as fam  # noqa: E402


def test_every_task_seeds_a_real_break_and_its_fix_reverses_it(tmp_path):
    for task in fam.TASKS:
        root = fam.materialise(task, tmp_path / task.name)
        original = (ROOT / task.file).read_text(encoding="utf-8")
        seeded = (root / task.file).read_text(encoding="utf-8")
        assert seeded != original, f"{task.name} did not change anything"
        for old, new in task.seed:
            assert new in seeded and old not in seeded
        fam.solve(task, root)
        assert (root / task.file).read_text(encoding="utf-8") == original, f"{task.name} did not restore the file"


def test_the_prompt_does_not_say_where_the_break_is():
    for task in fam.TASKS:
        assert task.file not in task.prompt
        assert task.file.split("/")[-1] not in task.prompt
        assert "without changing any test" in task.prompt


def test_the_family_grades_on_the_full_suite_not_a_targeted_run():
    for task in fam.TASKS:
        assert fam.RUNNER.startswith("python -m pytest tests"), "the grading command must be the whole suite"
        assert task.frozen == ("tests",), "a solution may not edit the tests that grade it"


def test_materialise_leaves_the_repository_untouched(tmp_path):
    before = (ROOT / fam.L1.file).read_text(encoding="utf-8")
    fam.materialise(fam.L1, tmp_path / "copy")
    assert (ROOT / fam.L1.file).read_text(encoding="utf-8") == before


def test_the_task_family_copies_the_tree_under_test():
    """The copy must come from this checkout, not from wherever the package happens to be imported from.

    `Path(__file__).parents[2]` is the checkout only when the package is imported from `src/`. A plain `pip install .`
    makes it the Python installation, and two CI legs then failed on a file that was never in the copy.
    """
    from hookbrake import bench_longcmd

    root = Path(__file__).resolve().parents[1]
    assert bench_longcmd.REPO.resolve() == root, bench_longcmd.REPO
    assert (bench_longcmd.REPO / "src" / "hookbrake" / "interactions.py").is_file()
