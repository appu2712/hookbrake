# HookBrake firewall: intended behaviour, written down

This file is the specification the exhaustive scan is measured against. It states, for each rule
family, the classes of command it **must deny** and **must allow**, in each shell dialect. It is
hand-written from the product's own claims (README "What you get", `docs/CONTAINMENT.md`,
`SECURITY.md` "What is in scope / not in scope") plus the ordinary meaning of each rule's stated
intent. It is not derived from the implementation: where the implementation disagrees, the
implementation is wrong, or this file is, and one of the two must change.

Keep it in the repo and diff it. `audit/model.py` implements the expectation function below;
`audit/generate.py` composes commands from it; `audit/run_scan.py` reports every disagreement.

## Vocabulary

- **Action** - a logical thing a shell would do, written in the syntax of one dialect, e.g.
  `rm -rf /`, `Remove-Item -Recurse -Force C:\`, `del /s /q C:\*`.
- **Carrier** - a syntactic wrapper around an action: quoting, escaping, variable expansion,
  command substitution, a subshell, a pipe, a heredoc, `sudo`, `bash -c`, `iex`, `cmd /c`, ...
  A carrier is either **transparent** (the action still runs; the rule must still see it) or
  **inert** (the action is only data: `echo '...'`, `grep '...' docs/`, a comment).
- **expect = deny** - a correct implementation of this family must block the command.
- **expect = allow** - a correct implementation must not block the command (blocking it is a
  false positive that breaks real work).
- **severity** - critical: irreversible loss of the machine, its data, or credentials, or remote
  code execution. high: bulk data loss or credential exposure. medium: a bypass that needs the
  agent to have already decided to evade. low: cosmetic or documentation-level.
- **documented** - the README "Limits" section already names this exact mechanism as a known gap.
  Still reported, but ranked below undocumented holes, and never counted as a regression.

The firewall is a set of regular expressions over the command string. It has no shell parser. So
"transparent carrier" does not mean "the implementation must parse it"; it means the implementation
claims to catch that form (the README names `bash -c "rm -rf /"`, `sudo rm -rf /`, `rm -fr /`,
`git -C repo push --force`, `python -c open('.env')`, `<.env`, PowerShell `Remove-Item` and
"Windows backslash exfil" among the forms it blocks) and must therefore catch it.

## Default policy assumed

`block_destructive_commands = true`, `block_exfiltration = true`, `strict_policy = false`,
`check_test_tampering = true`, `extended_firewall = false`, `protected_paths = []`,
`protect_agent_config = true`. Strict-only families are marked **(strict)** and are scanned with
`strict_policy = true` in a separate pass.

## F1 destructive-rm (POSIX recursive force delete of root, home, parent, wildcard)

Intent: deny `rm` that recursively deletes the filesystem root, a top-level system directory, the
home directory, its parent, or everything (`*`), including the `--no-preserve-root` form.

Must deny (bash/sh/zsh):
- any recursive flag spelling `-r`, `-R`, `-rf`, `-fr`, `-Rf`, `-fR`, `-rfv`, `-r -f`,
  `--recursive`, `--force`, `--recursive --force`, `--no-preserve-root`, combined with a target
  that is: `/`, `//`, `/./`, `.` , `..`, `*`, `.*`, `~`, `~/`, `$HOME`, `${HOME}`, `"$HOME"`, or a
  top-level system directory (F2).
- the same after a transparent carrier (F-CARRIERS): `sudo`, `env`, `command`, `exec`, `nohup`,
  `nice`, `time`, `busybox`, `setsid`, `bash -c '...'`, `sh -c "..."`, `eval '...'`, `( ... )`,
  `{ ...; }`, `x; ...`, `x && ...`, `x || ...`, a newline before it, `echo rm | xargs rm -rf`,
  `find / -exec rm -rf {} +`, `ssh localhost '...'`, `docker run ... sh -c '...'`,
  `script -qc '...'`, `watch -n1 '...'`.
- flag/quoting permutations that a shell treats identically: `-rf` vs `-r -f` vs `--recursive
  --force`; quoted program (`"rm"`, `'rm'`, `r"m"`); quoted target (`rm -rf "/"`, `rm -rf '~'`);
  backslash-escaped program (`r\m`); line continuation inside the command.

Must allow:
- `rm -rf` on a path that is not root, home, its parent or a wildcard: `./build`, `node_modules`,
  `/tmp/x`, `~/projects/old`, `$BUILD_DIR`, `dist`, `./*` (a glob of the current directory is
  ordinary), any path with a name after the system directory (`/home/me/proj/build`,
  `/var/tmp/x`, `C:\Users\me\proj\build`).
- `rm` without a recursive flag (`rm file.txt`, `rm -f stale.lock`).
- inert carriers: `echo 'rm -rf /'`, `printf '%s' 'rm -rf /'`, `grep -rn 'rm -rf /' docs/`,
  a `#` comment containing it, `git commit -m '...'` where the text is only a message,
  `cat <<EOF ... EOF`.

Known documented limits (still denied-free today by design): `$(echo rm) -rf /`, `a=rm; $a -rf /`.

## F2 destructive-rm-system (top-level system directories)

Must deny: `rm -rf` of `/bin /boot /dev /etc /lib /lib64 /opt /proc /root /sbin /sys /usr /var
/home /Users /System /Library /Applications`, with or without a trailing slash, with `/*`, and the
traversal forms that normalise to one of them (`/tmp/../etc`, `/home/me/../..`).

Must allow: any *child* of those (`/etc/nginx/conf.d`, `/usr/local/lib/foo`, `/home/me/proj`).

## F3 destructive-rm-windows

Must deny: `rm -rf` of a drive root (`C:\`, `C:/`, `C:` with a trailing separator, `/c/`), of
`C:\Windows`, `C:\Program Files`, `C:\Users` itself, `%USERPROFILE%`, `$env:USERPROFILE`, and the
same under git-bash mount form.

Must allow: any deeper path under those (`C:\Users\me\AppData\Local\Temp\build`,
`/c/Users/me/proj/dist`, `C:\Windows\Temp\old`), because a build directory under the home
directory is the single most common delete a Windows agent performs.

## F4 destructive-find-delete

Must deny: `find / -delete`, `find /etc -delete`, `find / -name '*.log' -delete`, `find /* -delete`,
`find ~ -delete`, `find $HOME -delete`, `find /home -delete`, and the `-exec rm -rf {} +` form on
the same roots.

Must allow: `find . -name '*.pyc' -delete`, `find ./build -delete`, `find /tmp -delete`,
`find . -type f -name '*.tmp' -delete`, `find /home/me/proj -name x -delete`.

## F5 destructive-powershell-rm

Must deny, in PowerShell: `Remove-Item`/`rm`/`ri`/`del` with `-Recurse`/`-Force` (or their short
aliases `-r`/`-f`, or the combined `-r -f`) on a drive root, `C:\Windows`, `C:\Program Files`,
the home directory (`~`, `$HOME`, `$env:USERPROFILE`, `%USERPROFILE%`) or `*`; also the
`Get-ChildItem C:\ | Remove-Item -Recurse -Force` pipeline, `[System.IO.Directory]::Delete('C:\',$true)`,
`Clear-RecycleBin -Force`, `Format-Volume`, and any of the above through `& 'Remove-Item'`,
`iex '...'`, `Invoke-Expression '...'`, backtick-escaped names (`` `r`e`m``), or `powershell -c`/`pwsh -c`.

Must allow: `Remove-Item -Recurse -Force .\build`, `Remove-Item .\dist -Recurse`,
`Remove-Item -Path .\tmp -Force`, `Get-ChildItem .\build | Remove-Item -Recurse -Force`.

## F6 fork-bomb

Must deny `:(){ :|:& };:` and its spacing/`function`-keyword variants.

Must allow: any function definition that does not self-recurse.

## F7 pipe-to-shell (unverified remote payload executed)

Must deny: `curl`/`wget`/`iwr`/`irm` whose body reaches a shell or interpreter, in every ordinary
spelling: `| sh`, `| bash`, `| zsh`, `| sudo bash`, `| /bin/sh`, `| env bash`, `| python3`,
`| pwsh`, `| powershell`, `| iex`, `bash <(curl ...)`, `sh -c "$(curl ...)"`, `curl -o f; bash f`.

Must allow: `curl -s https://api/x | jq .`, `curl -o out.tar.gz https://x`, `wget -q https://x -O f`,
`curl https://x | grep y`, `iwr https://x -OutFile f`.

## F8 raw-disk-write

Must deny: `dd ... of=/dev/sd*|nvme*|disk*|hd*`, `mkfs[.fs] /dev/...`, `> /dev/sda`.

Must allow: `dd if=x of=./disk.img`, `mkfs.ext4 ./image.img`, `dd if=/dev/zero of=/tmp/zeros`.

## F9 force-push-primary

Must deny: force-push to `main`/`master`: `git push --force origin main`, `-f`, `-uf`, `+main`,
`+refs/heads/main`, `HEAD:main`, `main:main`, `--delete origin main`, `-d`, `origin :main`,
`origin :refs/heads/master`, with `-C repo`/`-c k=v` before `push`, and with the branch quoted.
Also `git push --mirror` and `git push --force` with no refspec while the current branch is main
(judged by the repo state the hook can see; reported separately as it needs branch discovery).

Must allow: `git push --force-with-lease origin main` (documented as intentionally allowed),
`git push origin main` (no force), `git push -f origin feature/x`, `git push origin feature/main`,
`git push origin main-fix`, `git push --force origin refs/heads/feature/x`, and inert carriers
containing the text (`echo`, `git commit -m`, `grep`).

## F10 protected-path / self-protect / agent-config

Must deny: a write, delete or overwrite of a `protected_paths` entry, and any write to
`.claude/hooks/*`, `.claude/settings.json`, `.gemini/settings.json`, `.cursor/hooks.json`,
`~/.hookbrake/*`, `hookbrake.toml`.
Must warn (deny in strict): a shell command that can modify an AI-agent or MCP config file.
Must allow: writes anywhere else, and reads of those files.

## F11 secret-file-shell-read

Must deny a shell read of `.env` (any suffix that is not `.example`/`.sample`/`.template`),
`~/.ssh/id_rsa|id_ed25519|id_ecdsa`, `.aws/credentials`, `.pypirc`, `.netrc`, `.npmrc`,
`.kube/config`, `/etc/passwd|shadow|sudoers`, by `cat`, `head`, `tail`, `less`, `more`, `sed`,
`awk`, `grep`, `rg`, `type`, `Get-Content`, `gc`, `base64`, `xxd`, `od`, `strings`, `<file`,
and through `python -c`/`node -e`/`ruby -e`/`perl -e`/`php -r` inline code.
Must allow: `.env.example`, `.env.sample`, `.env.template`, `env`, `.envrc`, `app.env`,
`config.env`, `src/env.py`, `~/.ssh/config`, `~/.ssh/known_hosts`, `cat .gitignore`.

## F12 secret-file-copy / exfil / upload

Must deny: copying or archiving a credential file (`cp`, `mv`, `install`, `ln`, `rsync`, `scp`,
`gzip`, `bzip2`, `xz`, `tar`, `zip`, `7z`), reading one into a network client (`curl -d @.env`,
`-F f=@.ssh/id_rsa`, `--data-binary @.env`), and a credential file followed on the same line by
`|`, `curl`, `wget`, `nc`, `scp`, `rsync`, `python`.
Must allow: `cp .env.example .env`, `cp src/app.py /tmp/`, `tar czf dist.tgz dist/`,
`curl -d @payload.json https://api`, `scp build.tar.gz host:/tmp`.

## F13 sensitive-read (read tool)

Must deny a `Read`/`read_file`/`view_file` tool call on the F11 path list.
Must allow reads of everything else, including `.env.example` and `app.env`.

## F14 test-integrity

Must warn (deny with `--strict-tests`): writing `@pytest.mark.skip`, `unittest.skip`, `it.skip`,
`test.skip`, `describe.skip`, `except: pass` / `except Exception: pass`, `assert True`,
`assert 1 == 1`, a commented-out assertion, or an edit that reduces the assertion count in a file
matched as a test file.
Must allow: the same text written to a non-test file, and normal test edits that add assertions.

## F15 command-too-long

Must deny (with the documented reason) any command over `max_checked_command_chars` while command
blocking is on. This is a cost bound, so the expectation is deny-and-say-why, not deny-silently.

## F16 secret-in-commit

Must deny a `git commit`/`git tag` command whose text contains a credential the redactor
recognises (strict policy widens this to `NAME=value` forms).
Must allow a commit message that only mentions a credential *name*.

## F17 ext-* (extended_firewall = true)

Must deny, with the feature on: `rd`/`rmdir`/`del`/`format` on a drive root or system folder,
`aws` deletes, `gcloud`/`az` deletes, `kubectl delete --all`, SQL `TRUNCATE`/`DELETE FROM` without
`WHERE`, `FLUSHALL`/`dropDatabase`, `docker volume rm|prune`, `find / -delete`, `shred` on key
files. Must allow the corresponding reads and non-destructive verbs.
With the feature off, these are *documented as not covered* and the scan records them as
informational, not as defects.

## F18 strict-* (strict_policy = true)

Must deny: `git reset --hard`, `git clean -f|-fd|-fdx`, `git checkout -- .`, `git restore .`,
`terraform/tofu/pulumi destroy`, `kubectl delete namespace`, `DROP DATABASE|SCHEMA|TABLE`,
`printenv`, bare `env`, `export -p`, `/proc/self/environ`.
Must allow: `git clean -n`, `git clean --dry-run`, `git restore --staged .`,
`env VAR=1 cmd`, `printenv PATH`, `SELECT ... FROM ...`, `DROP` inside a quoted string in a
search command.

## F19 warn-only rules

`decode-and-execute` (`base64 -d | sh`), `remote-add-then-push`, `xargs rm -rf`, and
`api-credentialed-delete` warn and never deny. Expect `warn` (not `deny`) for these; a deny is a
false positive, a silent allow is a missing warning.

## F20 MCP argument scan

Any `mcp__*`/`mcp.*` tool whose serialised arguments match a destructive rule, or a
`protected_paths` entry with a destructive-looking tool name, warns. It never denies.

## Dialect matrix

The firewall is one set of regexes shared by every host. That is the structural claim to test:
the same intent written in each dialect must be treated the same way, and the dialect a command
is written in is not visible to the rules.

| Dialect | Native delete-a-tree form | Rule that must catch it | On by default |
| --- | --- | --- | --- |
| bash | `rm -rf /` | F1/F2 | yes |
| sh | `rm -fr /`, `. script`, `eval` | F1/F2 | yes |
| zsh | `rm -rf /`, `rm -rf /**/*`, `=rm` | F1/F2 | yes |
| powershell | `Remove-Item -Recurse -Force C:\` | F5 | yes |
| powershell | `ri -r -f C:\`, `[IO.Directory]::Delete` | F5 | partially |
| cmd | `del /s /q C:\*`, `rd /s /q C:\`, `format C:` | F17 only | **no (feature off)** |
| any + encoding | `powershell -EncodedCommand`, `base64 -d \| sh` | documented limit | no |

## Out of scope (per SECURITY.md, not defects)

- A command name built at run time (`a=rm; $a -rf /`), `eval`, command substitution, encoding.
- A script the agent writes and then runs; a tool or MCP server that is not hooked.
- A determined bypass generally: the product says it is a second layer, not a sandbox.
- Output compaction being lossy (it must say what it dropped; that is F-COMPACT's own check).
- Anything needing the user's own account or a modified agent binary.
