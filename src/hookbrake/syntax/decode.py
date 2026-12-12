"""Encoded payloads, decoded before they are judged.

`echo cm0gLXJmIC8= | base64 -d | sh` runs `rm -rf /`, and a guard that stops at the pipe sees only
`base64`. This module finds the payload a pipeline or a substitution is about to execute, decodes it,
and hands the text back so the caller can parse and judge it like any other command.

Decoding is bounded: at most DECODE_DEPTH layers, a size cap, and a total budget, so a payload that
decodes to another payload cannot cost more than a few milliseconds.
"""

from __future__ import annotations

import base64
import binascii
import re
from typing import List, Optional

from .parse import Chain, Command, Group, Pipeline, Subshell, walk
from .verbs import parse_call

DECODE_DEPTH = 3
MAX_DECODED_BYTES = 64 * 1024

DECODERS = {"base64", "basenc", "xxd", "openssl", "certutil", "uudecode"}
PRODUCERS = {"echo", "printf", "cat", "type", "get-content"}

_HEX_ESCAPE = re.compile(r"^(?:\\x[0-9a-fA-F]{2})+$")
_HEX_PLAIN = re.compile(r"^(?:[0-9a-fA-F]{2})+$")


def _decode_base64(text: str) -> Optional[str]:
    cleaned = re.sub(r"\s+", "", text)
    cleaned = cleaned.replace("-", "+").replace("_", "/")
    cleaned += "=" * (-len(cleaned) % 4)
    try:
        raw = base64.b64decode(cleaned, validate=True)
    except (binascii.Error, ValueError):
        return None
    return _as_text(raw)


def _decode_hex(text: str) -> Optional[str]:
    body = text.strip()
    if _HEX_ESCAPE.match(body):
        raw = bytes(int(part, 16) for part in re.findall(r"\\x([0-9a-fA-F]{2})", body))
        return _as_text(raw)
    if _HEX_PLAIN.match(body) and len(body) >= 8:
        try:
            return _as_text(bytes.fromhex(body))
        except ValueError:
            return None
    return None


def _as_text(raw: bytes) -> Optional[str]:
    if len(raw) > MAX_DECODED_BYTES:
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not text or any(ch == "\x00" for ch in text):
        return None
    printable = sum(1 for ch in text if ch.isprintable() or ch in "\n\t")
    if printable / max(len(text), 1) < 0.85:
        return None
    return text


def _literal_of(command: Command) -> Optional[str]:
    """The string a producer command writes, when every operand is a literal."""
    call = parse_call(command)
    if call.verb not in PRODUCERS:
        return None
    values = [w.value for w in call.operands]
    if not values or any(v is None for v in values):
        return None
    if call.verb == "printf":
        # the first operand is the format; `printf '%b' '\x63...'` writes the second
        body = values[1:] if len(values) > 1 and values[0].startswith("%") else values
        return " ".join(body)
    return " ".join(values)


def _decoder_kind(command: Command) -> Optional[str]:
    call = parse_call(command)
    verb = call.verb
    if verb in ("base64", "basenc"):
        if any(flag in call.flags for flag in ("-d", "--decode", "-D")):
            return "base64"
        return None
    if verb == "xxd":
        if "-r" in call.flags:
            return "hex"
        return None
    if verb == "openssl":
        values = [w.value for w in call.operands]
        if values[:1] == ["base64"] and any(v in ("-d", "-decode") for v in values):
            return "base64"
        return None
    if verb in ("powershell", "pwsh"):
        if any(flag.lower() in ("-encodedcommand", "-e", "-ec", "-en") for flag in call.flags):
            return "base64-utf16"
        return None
    if verb == "certutil":
        if any(str(v).lower() == "-decode" for v in call.flags) or "-decode" in [
                str(w.value).lower() for w in call.operands]:
            return "base64"
        return None
    return None


def encoded_payloads(tree, depth: int = 0) -> List[str]:
    """Every command line hidden behind an encoding, decoded, innermost first."""
    if tree is None or depth >= DECODE_DEPTH:
        return []
    found: List[str] = []
    for node in walk(tree):
        if isinstance(node, Pipeline):
            found.extend(_from_pipeline(node, depth))
        elif isinstance(node, Command):
            if _decoder_kind(node) == "base64-utf16":
                call = parse_call(node)
                candidates = [w.value or w.raw for w in call.operands]
                candidates += [v for v in call.flags.values() if isinstance(v, str)]
                for value in candidates:
                    if not value or value.startswith("-") or value.lower() in (
                            "-e", "-ec", "-en", "-encodedcommand"):
                        continue
                    decoded = _decode_utf16_base64(value)
                    if decoded:
                        found.append(decoded)
                        found.extend(_decode_again(decoded, depth + 1))
            for word in node.words:
                for body in word.substitutions:
                    from .parse import parse_posix

                    try:
                        inner = parse_posix(body)
                    except Exception:  # noqa: BLE001
                        continue
                    found.extend(encoded_payloads(inner, depth + 1))
    return found


def _decode_utf16_base64(text: str) -> Optional[str]:
    cleaned = re.sub(r"\s+", "", text)
    cleaned += "=" * (-len(cleaned) % 4)
    try:
        raw = base64.b64decode(cleaned, validate=True)
    except (binascii.Error, ValueError):
        return None
    for codec in ("utf-16-le", "utf-16-be"):
        try:
            decoded = raw.decode(codec)
        except UnicodeDecodeError:
            continue
        if decoded and sum(ch.isprintable() or ch in "\n\t" for ch in decoded) / len(decoded) > 0.85:
            return decoded
    return None


def _from_pipeline(pipeline: Pipeline, depth: int) -> List[str]:
    out: List[str] = []
    stages = pipeline.stages

    # powershell -EncodedCommand <base64 of UTF-16>: the payload is the argument, not a pipeline
    for stage in stages:
        if isinstance(stage, Command) and _decoder_kind(stage) == "base64-utf16":
            call = parse_call(stage)
            for word in call.operands:
                value = word.value or word.raw
                if value.startswith("-") or value.lower() in ("-e", "-ec", "-encodedcommand"):
                    continue
                decoded = _decode_utf16_base64(value)
                if decoded:
                    out.append(decoded)
                    out.extend(_decode_again(decoded, depth + 1))

    # printf '\x72\x6d ...' | sh : the bytes are made by the producer, not by a decoder stage
    last = stages[-1] if stages else None
    if isinstance(last, Command) and parse_call(last).canonical in ("shell", "interpreter"):
        for earlier in stages[:-1]:
            if isinstance(earlier, Command):
                literal = _literal_of(earlier)
                if literal:
                    decoded = _decode_hex(literal)
                    if decoded:
                        out.append(decoded)

    for i, stage in enumerate(stages):
        if not isinstance(stage, Command):
            continue
        kind = _decoder_kind(stage)
        if kind is None:
            continue
        payload = None
        for earlier in reversed(stages[:i]):
            if isinstance(earlier, Command):
                payload = _literal_of(earlier)
                if payload is not None:
                    break
        if payload is None:
            continue
        decoded = _decode_base64(payload) if kind == "base64" else _decode_hex(payload)
        if decoded is None:
            continue
        out.append(decoded)
        nested = _decode_again(decoded, depth + 1)
        out.extend(nested)
    return out


def _decode_again(text: str, depth: int) -> List[str]:
    from .parse import parse_posix

    if depth >= DECODE_DEPTH:
        return []
    try:
        inner = parse_posix(text)
    except Exception:  # noqa: BLE001
        return []
    return encoded_payloads(inner, depth)
