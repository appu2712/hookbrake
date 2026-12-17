#!/bin/sh
# Pre- and post-batch check for the live Antigravity sessions.
#
# `agy usage` must return real numbers. If it asks to sign in, the session has expired: stop, do not run a batch, and
# re-run `agy login --no-browser` for a fresh consent. This is the check that stops a dead login from silently wasting a
# run.
#
# There is deliberately no credential backup here. An OAuth refresh token has no supported secure retention route in this
# environment, so a second copy would be a second secret with no protection and no owner. The live file under ~/.gemini
# is the one that matters; if a reset takes it, one more consent restores it and costs no quota. Nothing in this script
# reads or prints the credential.
set -eu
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
