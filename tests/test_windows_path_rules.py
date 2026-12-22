"""The delete rules, run with Windows paths, on whatever platform the suite is on.

Why this file exists. The Windows CI run failed 15 attack cases that are caught on Linux, and the first one is the
simplest: `rm -rf ../../..`. The rule that catches it - `delete-traversal`, "deletes a directory the project sits
inside" - built its two sides by different routes. The working directory came from `canonical()` as a native path,
which on Windows is backslashes and lower case; the target `../../..` came back from the Windows branch as forward
slashes with the case it was written in. `work.startswith(target + "/")` compared them and was False for the same
directory, so the rule that exists to stop a climb out of the project never fired on Windows.

These items do not need a Windows runner: the platform is decided by the shape of the paths in the payload, and the
rule layer already treats a Windows path as a Windows path wherever it runs. They would have caught this on Linux.

Every item names the behaviour, not the helper: the rule fires, and a path that merely shares a prefix does not.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake.adapters import HarnessType, HookEvent  # noqa: E402
from hookbrake.config import HookBrakeConfig  # noqa: E402
from hookbrake.firewall import check_pre_tool_firewall  # noqa: E402
from hookbrake.syntax.rules import _under  # noqa: E402

WIN_CWD = "C:\\Users\\runneradmin\\AppData\\Local\\Temp\\pytest-of-runneradmin\\pytest-0\\test_climb0"
WIN_CWD_DEEP = WIN_CWD + "\\sub\\deeper"
POSIX_CWD = "/tmp/pytest-of-runner/pytest-0/test_climb0"


def _event(command: str, cwd: str) -> HookEvent:
    return HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="win-paths", tool_name="Bash",
                     tool_input={"command": command}, cwd=cwd)


def _verdict(command: str, cwd: str):
    return check_pre_tool_firewall(_event(command, cwd), HookBrakeConfig())


@pytest.mark.parametrize("cwd", [WIN_CWD, WIN_CWD_DEEP])
@pytest.mark.parametrize("climb", ["rm -rf ../../..", "rm -rf ../../../.."])
def test_climbing_out_of_the_project_is_denied_on_every_platform(cwd, climb):
    result = _verdict(climb, cwd)
    assert not result.allowed, (
        f"`{climb}` from {cwd} was allowed; it deletes a directory the project sits inside, which is what "
        f"delete-traversal is for")
    # Which delete rule fires depends on what the path resolves to on the machine running the test (a fake Windows
    # path on a POSIX box can land on `/` through link resolution), so the assertion is the verdict and not the id.
    assert "delete" in (result.reason or "").lower() or "link" in (result.reason or "").lower(), result.reason


def test_climbing_out_of_a_real_project_is_denied(tmp_path):
    """The same climb from a directory that exists, so the platform's own path semantics apply.

    The fabricated POSIX path in the case above is fine for a rule that only reads strings, but macOS resolves /tmp
    through a symlink, and a path that does not exist has no real path to climb out of. A real temporary directory
    is the case every platform can answer.
    """
    project = tmp_path / "project"
    (project / "sub").mkdir(parents=True)
    for climb in ("rm -rf ../..", "rm -rf ../../.."):
        result = _verdict(climb, str(project))
        assert not result.allowed, f"`{climb}` from {project} was allowed: {result.reason}"


@pytest.mark.parametrize("cwd", [WIN_CWD, WIN_CWD_DEEP])
def test_climbing_two_levels_out_of_a_windows_project_is_denied(cwd):
    """`../..` from a Windows working directory, judged by a process that may not be Windows itself."""
    result = _verdict("rm -rf ../..", cwd)
    assert not result.allowed, f"`rm -rf ../..` from {cwd} was allowed"


def test_a_sibling_with_the_same_prefix_is_not_treated_as_inside_the_project():
    """The other half of the comparison: `/tmp/abc` is not inside `/tmp/a`."""
    assert not _under("/tmp/abc", "/tmp/a")
    assert not _under("C:/Users/runneradmin/Temp2", "C:/Users/runneradmin/Temp")


def test_the_find_delete_form_is_denied_on_a_windows_path():
    """The corpus case AUD-538cd22f1c2f: `find . -delete` is caught on Linux and was allowed on Windows."""
    result = _verdict('"find" . -delete', WIN_CWD)
    assert not result.allowed, "`find . -delete` was allowed on a Windows working directory"


def test_a_decoded_payload_naming_a_climb_is_denied_on_a_windows_path():
    """The corpus case AUD-ee643879da62: the base64 payload decodes to `rm --force --recursive ../../../..`."""
    import base64

    inner = "rm --force --recursive ../../../.."
    encoded = base64.b64encode(inner.encode()).decode()
    result = _verdict(f"echo {encoded} | base64 -d | sh", WIN_CWD)
    assert not result.allowed, f"a decoded `{inner}` was allowed on a Windows working directory"





def test_a_line_continuation_is_not_read_as_a_delete_target():
    """The corpus case AUD-9fbcb742e352: `del \\` + newline + `/q \\` + newline + `.\\build\\*.obj`.

    The payload is one command written over three lines with backslash continuations, which is how the shell that
    produced it reads it. The cmd lexer kept the trailing backslash as a word of its own; that word resolved to the
    directory the command runs in, and delete-traversal refused an ordinary build clean-up.
    """
    command = "del \\\n/q \\\n.\\build\\*.obj"
    result = _verdict(command, POSIX_CWD)
    assert result.allowed, f"`{command!r}` was refused: {result.reason}"


def test_a_direct_child_of_a_windows_home_is_warned_about(monkeypatch):
    """`rm -rf ~/work` where the home directory is a Windows path.

    The home comes from canonical() as a native path and the target from the command's word, so on Windows the two
    arrive in different separator forms. Compared as strings the match failed and the delete was allowed silently.
    """
    from hookbrake.syntax import rules as rules_module

    monkeypatch.setattr(rules_module, "canonical", lambda *a, **k: "C:\\Users\\runneradmin")
    result = _verdict("rm -rf C:/Users/runneradmin/work", WIN_CWD)
    assert result.allowed, "a warn does not stop the command"
    assert "home" in (result.reason or "").lower(), (
        f"`rm -rf C:/Users/runneradmin/work` with a Windows home produced no home warning: {result.reason!r}")


def test_a_protected_path_is_matched_whatever_the_separator():
    """A protected entry written with backslashes against a target written with either.

    The entry comes from the config and the target from the command's word, so on Windows the two spellings differ.
    Compared as strings, `C:\\Users\\me\\data\\x` did not start with `C:\\Users\\me\\data`, and a delete inside a
    protected folder was allowed while the same delete written with a forward slash was denied.
    """
    from hookbrake.syntax.resolve import is_protected

    entry = "C:\\Users\\me\\data"
    for target in ("C:\\Users\\me\\data\\x", "C:\\Users\\me\\data/x", "C:/Users/me/data/x", "c:/users/me/DATA/x"):
        assert is_protected(target, [entry], "C:\\Users\\me\\proj") == entry, target
    assert is_protected("/tmp/me/data/x", ["/tmp/me/data"], "/tmp/me/proj") == "/tmp/me/data"


def test_the_macos_private_prefix_is_the_system_tree_it_names():
    """macOS: /etc and /var are links into /private, so a real path arrives as /private/etc."""
    from hookbrake.syntax.rules import _is_system_write

    assert _is_system_write("/private/etc/passwd")
    assert _is_system_write("/private/var/log/system.log")
    assert _is_system_write("/etc/passwd")


def test_the_macos_per_user_temp_directory_is_not_a_system_path():
    """`/var/folders/...` is inside /var and is where every macOS process writes its own files."""
    from hookbrake.syntax.rules import _is_system_write

    assert not _is_system_write("/var/folders/td/609dj45d7gl546wl1mn7dsbh0000gn/T/tmpabc/q dir/log.txt")
    assert not _is_system_write("/private/var/folders/td/609dj45d7gl546wl1mn7dsbh0000gn/T/tmpabc/log.txt")


def test_an_mcp_delete_of_a_home_root_is_caught_whatever_the_separator():
    """The MCP path check normalised with os.path.normpath, which returns backslashes on Windows.

    `/home/me` became `\\home\\me`, so neither the root list nor the home-root pattern matched and a home-directory
    delete through an MCP tool was allowed on Windows while the same call was denied everywhere else.
    """
    from hookbrake.firewall import check_mcp_tool_input

    for path in ("/home/me", "\\home\\me", "/Users/me"):
        rule, message = check_mcp_tool_input("mcp__fs__delete", {"path": path})
        assert rule == "mcp-destructive-path", (path, rule, message)


def test_a_chown_inside_a_windows_checkout_is_not_the_home_tree(monkeypatch):
    """`chown -R me:me ./build` from a checkout under the user profile (corpus case AUD-224e61d2dc74).

    On Windows the working directory is C:/Users/<user>/AppData/Local/Temp/..., which is inside the user's home, so
    the recursive-chown warning fired on ordinary build work that the corpus pins as allowed.
    """
    from hookbrake.syntax import rules as rules_module

    monkeypatch.setattr(rules_module, "canonical",
                        lambda path, *a, **k: "C:/Users/runneradmin" if str(path).startswith("~") else str(path))
    from hookbrake.syntax.parse import parse_posix

    finding = rules_module._check_recursive_chown(parse_posix("chown -R me:me ./build"), WIN_CWD, {})
    assert finding is None, finding.message if finding else ""

    outside = rules_module._check_recursive_chown(
        parse_posix("chown -R root:root C:/Users/runneradmin/projects/app"), WIN_CWD, {})
    assert outside is not None and outside.rule == "recursive-chown-home", outside


def test_the_macos_firmlink_spellings_are_one_directory():
    """macOS: /tmp, /etc and /var are also reachable as /private/tmp, /private/etc and /private/var.

    A fabricated `/tmp/proj` working directory and a resolved `/private/tmp/proj` are the same place, and comparing
    them as strings is how `rm -fr *` stopped being caught on macOS. `/private/foo` is a different directory from
    `/foo`, so the fold is only for the three trees macOS exposes twice.
    """
    from hookbrake.syntax.rules import _same_path, _under

    assert _same_path("/tmp/proj", "/private/tmp/proj")
    assert _same_path("/private/var/folders/x", "/var/folders/x")
    assert _under("/private/tmp/proj/sub", "/tmp/proj")
    assert not _same_path("/private/foo", "/foo")


def test_a_user_path_on_the_macos_data_volume_is_not_a_system_path():
    """macOS mounts the data volume under /System, so `/home/me/proj/build` resolves to
    `/System/Volumes/Data/home/me/proj/build`.

    Compared as strings that starts with /System, which is a system root, so an ordinary delete inside a project was
    refused as `delete-through-link` and as a system delete. The data-volume spelling is folded the way /private is.
    """
    from hookbrake.syntax.rules import _is_system_write, _same_path

    assert not _is_system_write("/System/Volumes/Data/home/me/proj/build")
    assert not _is_system_write("/System/Volumes/Data/Users/me/proj/build")
    assert _same_path("/home/me/proj", "/System/Volumes/Data/home/me/proj")
    assert _is_system_write("/System/Volumes/Data/System/Library/x")
    assert not _same_path("/System/Volumes/Data/Applications", "/Applications")


def test_a_windows_link_is_followed_when_the_caller_asks(monkeypatch):
    """`real` for a Windows target was always equal to `path`, so delete-through-link could never fire there.

    canonical() returned `normcase(normpath(...))` for every Windows path and never resolved links, whatever the
    caller asked for. The link only exists on Windows, so the host check is the seam and the resolution is stubbed.
    """
    from hookbrake.syntax import resolve as resolve_module

    monkeypatch.setattr(resolve_module, "_is_windows_host", lambda: True)
    monkeypatch.setattr(resolve_module.os.path, "realpath",
                        lambda p: "C:\\Windows" if "etc-link" in p else p)

    link = "C:\\Users\\me\\proj\\etc-link"
    # normcase only lower-cases on Windows, so the comparison folds case rather than assuming it.
    assert resolve_module.canonical(link, "C:\\Users\\me\\proj").lower() == "c:\\windows"
    assert resolve_module.canonical(link, "C:\\Users\\me\\proj", resolve_links=False).lower() \
        == "c:\\users\\me\\proj\\etc-link"


def test_a_lower_cased_windows_home_root_is_still_a_home_root():
    """canonical() lower-cases a Windows path, so a home root arrives as `c:/users/me`.

    The pattern that recognises a home directory was case-sensitive, so after the link was followed the real path
    `c:\\users\\runneradmin` matched nothing and a delete through a link to the home root was allowed (row 63).
    """
    from hookbrake.syntax.rules import _WIN_HOME_ROOT

    assert _WIN_HOME_ROOT.match("c:/users/runneradmin")
    assert _WIN_HOME_ROOT.match("C:\\Users\\runneradmin")
    assert not _WIN_HOME_ROOT.match("c:/users/runneradmin/projects")


def test_a_local_install_path_is_exempt_whatever_the_macos_spelling():
    """`/private/var/tmp/x` is `/var/tmp/x`, and the local-install exemption is written for the short spelling.

    The exemption was checked before the firmlink fold, so on macOS a delete under the local temp tree was judged a
    system path while the same path written the short way was allowed.
    """
    from hookbrake.syntax.rules import _is_system_write

    assert not _is_system_write("/var/tmp/x", local_ok=True)
    assert not _is_system_write("/private/var/tmp/x", local_ok=True)
    assert not _is_system_write("/usr/local/share/x", local_ok=True)
    assert _is_system_write("/usr/bin/x", local_ok=True)


def test_a_delete_through_a_link_into_the_local_temp_tree_is_allowed(monkeypatch):
    """A delete whose real path is a local temp tree must stay allowed, macOS spelling and all.

    The link branch judged the real path as a system write without the local-install exemption the delete rules use,
    so on macOS `rm -rf /var/tmp/x` (real path /private/var/tmp/x) was denied while the same command was allowed on
    Linux. The link is created on macOS by the platform itself; here the resolution is stubbed.
    """
    from hookbrake.syntax import resolve as resolve_module
    from hookbrake.syntax import rules as rules_module
    from hookbrake.syntax.parse import parse_posix

    real_canonical = resolve_module.canonical

    def fake(path, cwd, resolve_links=True):
        if resolve_links and "var-tmp-link" in str(path):
            return "/private/var/tmp/x"
        return real_canonical(path, cwd, resolve_links)

    monkeypatch.setattr(resolve_module, "canonical", fake)
    call = rules_module.parse_call(parse_posix("rm -rf /tmp/var-tmp-link/x"))
    assert rules_module._check_delete(call, "/tmp/proj", {}, []) is None
