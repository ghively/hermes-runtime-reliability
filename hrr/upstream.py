"""Tie each case to real Hermes Agent source at pinned commits.

Nothing from upstream is vendored here, imported or run. The files each case cites are downloaded
from GitHub at exact commits into a local cache. Every file must match the SHA-256 recorded in
``hrr/upstream_pins.json`` before it is read, and then it is only searched as text for the lines
the case quotes. This is the only part of the repo that needs the network, and only once: later
runs use the cache.
"""
from __future__ import annotations

import hashlib
import json
import urllib.request
from pathlib import Path

RAW = "https://raw.githubusercontent.com/NousResearch/hermes-agent/{commit}/{path}"
PINS = Path(__file__).with_name("upstream_pins.json")


class PinMismatch(RuntimeError):
    pass


def fetch(commit: str, rel_path: str, cache: Path) -> str:
    target = cache / commit / rel_path
    if not target.exists():
        with urllib.request.urlopen(RAW.format(commit=commit, path=rel_path), timeout=30) as resp:  # noqa: S310
            data = resp.read()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    data = target.read_bytes()
    expected = json.loads(PINS.read_text()).get(f"{commit}:{rel_path}")
    if hashlib.sha256(data).hexdigest() != expected:
        target.unlink()
        raise PinMismatch(f"{rel_path} at {commit[:10]} does not match its pinned SHA-256")
    return data.decode("utf-8")


def verify(cases, cache: Path):
    """Yield ``(case, evidence, found, as_expected)`` for every line every case cites."""
    for case in cases:
        for ev in case.evidence:
            found = ev.line in fetch(ev.commit, ev.path, cache)
            yield case, ev, found, found == ev.present
