"""The content class must mean what it says: CJK script, not "any non-ASCII character".

Found while measuring the tokenizer error: every emoji-heavy payload was labelled `cjk`, so it was priced with the
CJK factor (1.20 tokens per character) when emoji tokenise nothing like CJK. The label was wrong, and because the
label chooses the factor, the estimate was wrong with it.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake.tokens import content_class, estimate  # noqa: E402


def test_cjk_script_is_cjk():
    assert content_class("日本語のテキストです。中文测试文本。한국어 텍스트입니다.\n" * 4) == "cjk"


def test_emoji_are_not_cjk():
    assert content_class("deploy 🚀🔥✅👩‍💻🧪 failed ❌\n" * 6) == "mixed"


def test_accented_latin_is_mixed_not_cjk():
    assert content_class("Größe café naïve résumé Ærøskøbing\n" * 4) == "mixed"


def test_plain_ascii_is_ascii_text():
    assert content_class("def f(x):\n    return x + 1\n" * 10) == "ascii-text"


def test_the_class_drives_the_estimate():
    """The label is not cosmetic: it selects the factor, so a wrong label was a wrong estimate."""
    emoji = "deploy 🚀🔥✅👩‍💻 failed ❌\n" * 6
    assert estimate(emoji).content_class == "mixed"
    assert estimate(emoji).expected < int(len(emoji) * 1.20), "the mixed factor must not be the CJK one"


def test_a_negligible_cjk_minority_does_not_relabel_an_ascii_document():
    """Three CJK characters in a 6,400-character log must not switch the whole document to the densest factor."""
    text = ("the build passed on every platform\n" * 200) + "日本語\n"
    assert content_class(text) == "ascii-text"
