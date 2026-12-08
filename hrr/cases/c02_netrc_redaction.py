"""Case 2: credential redaction leaks netrc passwords that use backslash escapes.

Upstream: NousResearch/hermes-agent#157366, fixed in v0.23.6 (commit ab38bb77).

Hermes masks secrets in what tools show the model (``read_file``, ``search_files``, ``cat``). For a
``.netrc`` it splits each line into tokens and masks the token after ``password``. The tokenizer
did not know that netrc allows backslash escapes, so ``password open\\ sesame`` became two tokens:
``open\\`` was masked and ``sesame`` was shown.

The distilled model below is a reduced copy of upstream's netrc pass
(``agent/redact_credential_stores.py``, ``_netrc_sub``): same line regex, same keyword logic,
same two tokenizer regexes. ``python -m hrr upstream`` checks, as text, that both regexes match
upstream's v0.23.4 and v0.23.6 character for character; it does not import or run upstream code.
It also leaves out upstream's guard that skips values another pass already masked.

The netrc pass below is adapted from Hermes Agent, Copyright (c) 2025 Nous Research, used under the
MIT License (full text in ``LICENSE-hermes-agent`` at the root of this repo).
"""
from __future__ import annotations

import netrc
import os
import re
import tempfile
from hrr.case import Case, Evidence, Result

V0_23_4 = "8fc0374447313e276f6b9a2764bfc750190c966a"
V0_23_6 = "a6d60eda2aa6d0bf59189a79647ca8e35600a141"

MASK = "***"
_LINE_RE = re.compile(r"^([ \t]*)((?:machine|default|login|account|port|password)\b[^\r\n]*)", re.MULTILINE)
_KEYWORDS = ("machine", "login", "password", "account", "port")

BUGGY_TOKEN_RE = re.compile(r'"[^"\r\n]*"?|\S+')                    # v0.23.4
FIXED_TOKEN_RE = re.compile(r'"(?:\\.|[^"\\\r\n])*"?|(?:\\.|\S)+')  # v0.23.6


def make_redactor(token_re):
    def redact(text: str) -> str:
        def _netrc_sub(m):
            line, out, pos, keyword, prev = m.group(2), [], 0, None, None
            for tok in token_re.finditer(line):
                value = tok.group(0)
                secret = keyword == "password" or (prev == "password" and value not in _KEYWORDS)
                if secret and value != MASK:
                    out.append(line[pos:tok.start()] + MASK)
                    pos = tok.end()
                keyword = None if keyword else value if value in _KEYWORDS else None
                prev = value
            return m.group(1) + "".join(out) + line[pos:]
        return _LINE_RE.sub(_netrc_sub, text)
    return redact


buggy = make_redactor(BUGGY_TOKEN_RE)
fixed = make_redactor(FIXED_TOKEN_RE)

# Invented hosts and passwords. Each line is checked against Python's own netrc parser, so the
# "real" password is whatever a netrc client would actually send, not what we think it is.
FIXTURES = [
    ("plain password", "machine build.example.test login ci password plainpass123\n"),
    ("escaped space", "machine build.example.test login ci password open\\ sesame\n"),
    ("escaped quote in quotes", 'machine build.example.test login ci password "open\\"sesame tail"\n'),
    ("quoted with spaces", 'machine build.example.test login ci password "two words here"\n'),
]


def _parsed_password(text: str) -> str:
    fd, path = tempfile.mkstemp(prefix="hrr-netrc-")
    try:
        with os.fdopen(fd, "w", newline="") as fh:
            fh.write(text)
        os.chmod(path, 0o600)
        _login, _account, password = netrc.netrc(path).authenticators("build.example.test")
        return password
    finally:
        os.unlink(path)


def check(redact) -> Result:
    leaks = []
    for name, text in FIXTURES:
        password = _parsed_password(text)
        shown = redact(text)
        # Any piece of the real password, 4+ characters, still readable is a leak.
        pieces = [p for p in re.split(r'[\s"\\]+', password) if len(p) >= 4]
        leaked = [p for p in pieces if p in shown]
        if leaked:
            leaks.append(f"{name}: '{leaked[0]}' still visible in {shown.strip()!r}")
    if leaks:
        return Result(False, f"{len(leaks)} of {len(FIXTURES)} netrc lines leak part of the password; first: {leaks[0]}")
    return Result(True, f"no part of any of the {len(FIXTURES)} passwords is visible after redaction")


CASE = Case(
    number=2,
    slug="netrc-escaped-passwords",
    title="Secret redaction shows half of a netrc password that contains a backslash escape",
    failure_class="Security: secret leak in tool output",
    issues=["157366"],
    upstream_status="Fixed upstream in v0.23.6 (commit ab38bb77).",
    credit="Reported by Tsury in #157366, with the same regex ready on a branch; fixed upstream by Hrijul Dey "
           "(#159288, landed as ab38bb77).",
    buggy=buggy,
    fixed=fixed,
    check=check,
    # The two tokenizer regexes in this file are checked character for character against upstream.
    evidence=[
        Evidence("v0.23.4 (before fix)", V0_23_4, "agent/redact_credential_stores.py",
                 f"_NETRC_TOKEN_RE = re.compile(r'{BUGGY_TOKEN_RE.pattern}')", True,
                 "the buggy tokenizer modelled here is upstream's, character for character"),
        Evidence("v0.23.6 (after fix)", V0_23_6, "agent/redact_credential_stores.py",
                 f"_NETRC_TOKEN_RE = re.compile(r'{FIXED_TOKEN_RE.pattern}')", True,
                 "the fixed tokenizer here is the one upstream shipped"),
    ],
)
