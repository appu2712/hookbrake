#!/bin/sh
# Pre- and post-batch check for the live Antigravity sessions.
#
#   1. `agy usage` must return real numbers. If it asks to sign in, the session has expired: stop, do not run a batch,
#      and re-run `agy login --no-browser` for a fresh consent. This is the check that stops a dead login from silently
#      wasting a run.
#   2. The credential backup is refreshed from the live file after a successful check. The host rewrites the token file
#      when it refreshes the access token, so a backup that is not refreshed would restore a dead refresh token.
#
# Nothing here prints the credential. Run it before and after every batch.
set -eu
CRED="${HOME}/.gemini/antigravity-cli/antigravity-oauth-token-unified"
BACKUP="${HOME}/.agy-cred-backup/token-unified"
AGY="${AGY:-${HOME}/.local/bin/agy}"

if ! out=$("$AGY" usage 2>&1); then
    echo "STOP: agy usage failed. The login is not usable; do not start a batch." >&2
    echo "$out" | head -3 >&2
    exit 1
fi
case "$out" in
    *"Please sign in"*)
        echo "STOP: agy is not signed in. Do not start a batch; run agy login --no-browser and get a fresh consent." >&2
        exit 1;;
esac
echo "$out" | head -4

if [ ! -f "$CRED" ]; then
    echo "STOP: credential file missing at $CRED" >&2
    exit 1
fi
mkdir -p "$(dirname "$BACKUP")"
chmod 700 "$(dirname "$BACKUP")"
cp -p "$CRED" "$BACKUP"
chmod 600 "$BACKUP"
if cmp -s "$CRED" "$BACKUP"; then
    echo "credential backup refreshed: $BACKUP"
else
    echo "STOP: backup does not match the live credential" >&2
    exit 1
fi
