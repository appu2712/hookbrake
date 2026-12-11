# Security policy

## Supported versions

Only the newest release on PyPI gets fixes. If you are on an older version, upgrade first (`pip install -U hookbrake`) and check whether the issue is still there.

## What leaves your machine

Nothing, unless you turn on the package check.

- Off by default, and the only code that makes a network request: `package_check` (the `strict` and `balanced` presets turn it on,
  `minimal` leaves it off) sends a `HEAD` request to `https://pypi.org/pypi/<name>/json` or `https://registry.npmjs.org/<name>` for each package name it finds in a
  `pip`, `uv pip`, `pipx`, `npm` or `pnpm` install command, with the user agent `hookbrake-package-check`. It sends the package name and
  nothing else, and it caches the answers.
- Everything else reads local files only: `audit`, `stats`, `ledger`, `ceiling`, `report`, `reasoning`, `retrieve` and `artifact` never
  open a socket.
- Hook invocations make no network calls while `package_check` is off, so the guard path works on a machine with no route out.
  With it on, a PreToolUse call for a matching install command makes the same `HEAD` request described above, from inside the hook.

If you need a hard no-egress guarantee, check that `package_check` is off (`hookbrake config get package_check`); the `strict` and
`balanced` presets both turn it on and `minimal` leaves it off. Every other setting is local.

## Reporting a vulnerability

Please do not open a public issue for a security problem.

Report it privately through GitHub: [Security](https://github.com/appu2712/hookbrake/security) -> **Report a vulnerability**. That opens a private advisory only the maintainer can read.

Include what you can:

- `hookbrake --version`, your OS and Python version.
- The exact command, hook payload or config that triggers it.
- What HookBrake did, and what it should have done.
- A repro with fake secrets. Never send a real token or key.

A single maintainer reads these, best effort. Expect a first reply within about a week, and a fix in the next patch release. If you want credit in the release notes, say so; if you would rather stay unnamed, say that instead.

## What is in scope

- A destructive command the firewall lets through that the README's Limits section does not already list as a known gap.
- A secret that matches one of the documented patterns and still reaches the model unredacted.
- A retrieve handle that reads a file outside `~/.hookbrake/artifacts/`, or through a symlink.
- Hook or installer code that writes outside its own state and the files it says it touches.
- A config file, project file or hook payload that turns a protection off without the person asking for it.

## What is not in scope

These are documented limits, not bugs, and the README says so:

- Hooks are not a security boundary or a sandbox. A determined bypass, such as a command name built at run time (`a=rm; $a -rf /`), is expected to get through.
- Output compaction is lossy on purpose and says what it dropped; the full original stays on disk behind the retrieve handle.
- Anything that needs the user's own account, credentials or a modified agent binary.
