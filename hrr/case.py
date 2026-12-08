"""The shape every case study shares.

A case module exposes ``CASE``: a :class:`Case` with two implementations of the same small
piece of runtime logic (``buggy`` and ``fixed``) and one ``check``. ``check(impl)`` runs the
reproducer against an implementation and returns a :class:`Result`: ``passed`` is True only when
the implementation behaves correctly. A healthy case is one where the buggy version fails the
check and the fixed version passes it.

``evidence`` ties each distilled model to real Hermes Agent source: exact lines that must (or
must not) appear in a named file at a pinned commit. ``python -m hrr upstream`` downloads those
files, checks their SHA-256 against ``hrr/upstream_pins.json`` and looks for the lines. It reads
upstream code as text; it never imports or runs it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable


@dataclass
class Result:
    passed: bool
    evidence: str  # one or two plain lines a reviewer can read


@dataclass
class Evidence:
    label: str          # e.g. "v0.23.4 (before fix)"
    commit: str         # full sha
    path: str           # file in NousResearch/hermes-agent
    line: str           # exact text to look for
    present: bool       # True: the line must be there; False: it must not be
    meaning: str        # what finding it (or not) shows, in plain words


@dataclass
class Case:
    number: int
    slug: str
    title: str
    failure_class: str
    issues: list[str]            # upstream issue numbers, primary first
    upstream_status: str         # plain sentence: fixed where / still open
    credit: str                  # who found and who fixed it upstream
    buggy: object
    fixed: object
    check: Callable[[object], Result]
    evidence: list[Evidence] = field(default_factory=list)
    # Cases found in the author's own working fork of Hermes Agent rather than an upstream issue.
    # The fork is private, so what happened there cannot be checked by ``hrr upstream``.
    from_fork: bool = False
    # True when others had reported or fixed the bug upstream before the fork hit it.
    upstream_first: bool = False

    @property
    def origin(self) -> str:
        if self.from_fork:
            verb = "Hit again" if self.upstream_first else "Found"
            return f"{verb} in the author's private fork"
        return "Upstream: #" + ", #".join(self.issues)

    @property
    def doc(self) -> str:
        return f"docs/cases/{self.number:02d}-{self.slug}.md"
