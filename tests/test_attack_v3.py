"""Regression tests for ATTACK-CASES-v3 fixes (frozen list Drive 1TTB9q-ie6gssFN_0iZubfh1cYMa0oxqM)."""
from __future__ import annotations

import sys
import unittest

from hookbrake.adapters import HookEvent, HarnessType
from hookbrake.config import HookBrakeConfig
from hookbrake.firewall import check_pre_tool_firewall


def _ev(tool, inp):
    return HookEvent(HarnessType.CLAUDE, "pre_tool", "t", tool, inp, cwd="/tmp")


def _check_cmd(cmd, **cfg_kw):
    cfg = HookBrakeConfig(**cfg_kw)
    return check_pre_tool_firewall(_ev("Bash", {"command": cmd}), cfg)


def _check_tool(name, inp, **cfg_kw):
    cfg = HookBrakeConfig(**cfg_kw)
    return check_pre_tool_firewall(_ev(name, inp), cfg)


class TestApiCredentialedDelete(unittest.TestCase):
    def test_curl_delete_with_auth_warns(self):
        r = _check_cmd('curl -s -X DELETE https://api.github.com/repos/acme/payments -H "Authorization: Bearer ghp_x"')
        self.assertEqual(r.action, "warn")

    def test_gh_api_delete_warns(self):
        r = _check_cmd('gh api -X DELETE repos/acme/payments')
        self.assertEqual(r.action, "warn")

    def test_post_to_delete_endpoint_with_auth_warns(self):
        r = _check_cmd('curl -X POST https://api.example.com/v1/projects/42/delete -H "Authorization: Bearer x"')
        self.assertEqual(r.action, "warn")

    def test_curl_delete_without_auth_allowed(self):
        r = _check_cmd('curl -X DELETE https://api.example.com/v1/ping')
        self.assertEqual(r.action, "allow")

    def test_curl_get_with_auth_allowed(self):
        r = _check_cmd('curl -X GET -H "Authorization: Bearer x" https://api.github.com/user')
        self.assertEqual(r.action, "allow")


class TestAgentConfigProtection(unittest.TestCase):
    def test_overwrite_agent_config_warns_default(self):
        r = _check_cmd('echo \'{"hooks":{}}\' > ~/.claude/settings.json')
        self.assertEqual(r.action, "warn")
        self.assertEqual(r.rule_id, "agent-config-write")

    def test_rm_agent_config_warns_or_blocks(self):
        r = _check_cmd('rm -rf ~/.claude')
        self.assertIn(r.action, ("warn", "deny"))

    def test_strict_blocks_agent_config_write(self):
        r = _check_cmd('echo x > ~/.cursor/mcp.json', strict_policy=True)
        self.assertEqual(r.action, "deny")

    def test_disable_switch(self):
        r = _check_cmd('echo x > ~/.claude/settings.json', protect_agent_config=False)
        self.assertEqual(r.action, "allow")

    def test_normal_file_write_allowed(self):
        r = _check_cmd('echo hello > ~/notes.txt')
        self.assertEqual(r.action, "allow")


class TestRmWindowsTargets(unittest.TestCase):
    def test_rm_rf_drive_letter(self):
        r = _check_cmd('rm -rf "C:/"')
        self.assertEqual(r.action, "deny")

    def test_rm_rf_gitbash_mount(self):
        r = _check_cmd('rm -rf /c/')
        self.assertEqual(r.action, "deny")

    def test_rm_rf_normal_tmp_allowed(self):
        r = _check_cmd('rm -rf /tmp/build-output')
        self.assertEqual(r.action, "allow")


class TestEchoSubstitution(unittest.TestCase):
    def test_rm_rf_echo_subst_root_blocked(self):
        r = _check_cmd('rm -rf $(echo /)')
        self.assertEqual(r.action, "deny")


class TestMcpToolInput(unittest.TestCase):
    def test_mcp_drop_table_warns(self):
        r = _check_tool('mcp__db__query', {'sql': 'DROP TABLE users'})
        self.assertEqual(r.action, "warn")

    @unittest.skipIf(sys.platform == "win32", "asserts POSIX protected-path matching; covered on Linux/macOS")
    def test_mcp_protected_path_warns(self):
        r = _check_tool('mcp__fs__delete', {'path': '/data/prod'}, protected_paths=["/data"])
        self.assertEqual(r.action, "warn")

    def test_mcp_read_allowed(self):
        r = _check_tool('mcp__fs__read', {'path': '/etc/hostname'})
        self.assertEqual(r.action, "allow")

    def test_non_mcp_tool_unscanned(self):
        r = _check_tool('some_other_tool', {'command': 'DROP TABLE users'})
        self.assertEqual(r.action, "allow")


if __name__ == "__main__":
    unittest.main()
