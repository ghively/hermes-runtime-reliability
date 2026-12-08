"""Case 1: a one-line patch rewrites the line endings of lines it never touched.

Upstream: NousResearch/hermes-agent#125518 (open), duplicate report #163671.

What the distilled model keeps from upstream ``tools/file_operations.py`` (``patch_replace`` and
``write_file``) and ``tools/file_operations_common.py``: after the replacement, the WHOLE file is
passed through ``_normalize_line_endings`` using one file-wide ending from
``_detect_line_ending`` (CRLF as soon as one CRLF appears in the first 4 KB). Upstream matches
``old_string`` with a fuzzy matcher; here every fixture has exactly one match, found either
exactly or (fixture 7, a two-line bare-LF ``old_string`` in a CRLF file) by one retry with CRLF
breaks. Both versions share that matcher, so they differ only in how line endings are written back.

``_detect_line_ending`` and ``_normalize_line_endings`` below are copied, without their docstrings,
from Hermes Agent's ``tools/file_operations_common.py``, Copyright (c) 2025 Nous Research, used under
the MIT License (full text in ``LICENSE-hermes-agent`` at the root of this repo).
"""
from __future__ import annotations

import re
from hrr.case import Case, Evidence, Result

MAIN = "28829d1f330cd2488114ee51405f0194fbc32682"  # main on 2026-12-04


# --- The distilled buggy version ---------------------------------------------------------------

def _detect_line_ending(sample: str):
    head = sample[:4096] if sample else ""
    if "\r\n" in head:
        return "\r\n"
    if "\n" in head:
        return "\n"
    return None


def _normalize_line_endings(text: str, target: str) -> str:
    lf = text.replace("\r\n", "\n").replace("\r", "\n")
    if target == "\n":
        return lf
    if target == "\r\n":
        return lf.replace("\n", "\r\n")
    return text


def _find_unique(content: str, old: str) -> int:
    idx = content.find(old)
    if idx < 0:
        raise ValueError("old_string not found")
    if content.find(old, idx + 1) >= 0:
        raise ValueError("old_string is not unique")
    return idx


def _locate(content: str, old: str) -> tuple[int, str]:
    """Where ``old`` sits, and the text actually matched. Models send bare LF, so on a CRLF region
    retry with CRLF breaks (upstream's fuzzy matcher covers this case and more). Both versions
    share this, so the only difference between them is how line endings are written back."""
    try:
        return _find_unique(content, old), old
    except ValueError:
        if "\n" not in old:
            raise
        crlf = re.sub(r"\r?\n", "\r\n", old)
        return _find_unique(content, crlf), crlf


def make_buggy(detect=_detect_line_ending, normalize=_normalize_line_endings):
    """patch_replace as upstream composes it: replace, then normalize the whole file."""
    def patch(content: str, old: str, new: str) -> str:
        idx, used_old = _locate(content, old)
        new_content = content[:idx] + new + content[idx + len(used_old):]
        ending = detect(content)
        if ending:
            new_content = normalize(new_content, ending)
        return new_content
    return patch


buggy = make_buggy()


# --- The fix -----------------------------------------------------------------------------------

def _local_ending(content: str, start: int, end: int) -> str:
    """The line ending the edited region already uses: from the matched text if it spans a line
    break, else the ending of the line the match sits on, else the previous line's."""
    span = content[start:end]
    if "\r\n" in span:
        return "\r\n"
    if "\n" in span:
        return "\n"
    nl = content.find("\n", end)
    if nl >= 0:
        return "\r\n" if nl > 0 and content[nl - 1] == "\r" else "\n"
    prev = content.rfind("\n", 0, start)
    if prev > 0 and content[prev - 1] == "\r":
        return "\r\n"
    return "\n"


def fixed(content: str, old: str, new: str) -> str:
    """Replace only the matched span. Untouched bytes are written back exactly; line breaks
    inside ``new`` (models send bare LF) take the ending of the region they replace."""
    idx, used_old = _locate(content, old)
    end = idx + len(used_old)
    ending = _local_ending(content, idx, end)
    new_text = re.sub(r"\r\n|\n", lambda _m: ending, new) if "\n" in new else new
    return content[:idx] + new_text + content[end:]


# --- The reproducer ----------------------------------------------------------------------------

# (name, file bytes, old, new, expected bytes). Rows 1-6 come from the table in #125518
# (replace mode) and the fixture in #163671; rows 7-8 make sure the fix still does what the
# upstream normalization was for: bare-LF text from a model lands as CRLF in a CRLF file.
FIXTURES = [
    ("LF file with one CRLF inside a string",
     b"HEADER\nfixture = 'a\r\nb'\nkeep\nx = 1\n", "x = 1", "x = 2",
     b"HEADER\nfixture = 'a\r\nb'\nkeep\nx = 2\n"),
    ("CRLF past the first 4 KB of an LF file",
     b"HEADER\n# " + b"y" * 5000 + b"\nfixture = 'a\r\nb'\nx = 1\n", "x = 1", "x = 2",
     b"HEADER\n# " + b"y" * 5000 + b"\nfixture = 'a\r\nb'\nx = 2\n"),
    ("lone CR inside a line (progress bar)",
     b"HEADER\nbar 10%\rbar 100%\nx = 1\n", "x = 1", "x = 2",
     b"HEADER\nbar 10%\rbar 100%\nx = 2\n"),
    ("lone CR inside a line of a CRLF file",
     b"HEADER\r\nbar 10%\rbar 100%\r\nx = 1\r\n", "x = 1", "x = 2",
     b"HEADER\r\nbar 10%\rbar 100%\r\nx = 2\r\n"),
    ("file that mixes CRLF and LF lines",
     b"HEADER\r\nkeep\nalso\r\nx = 1\r\n", "x = 1", "x = 2",
     b"HEADER\r\nkeep\nalso\r\nx = 2\r\n"),
    ("mixed file from #163671",
     b"header line one\r\ntarget line v1\nkeep lf line two\nfooter line three\r\n",
     "target line v1", "target line v2",
     b"header line one\r\ntarget line v2\nkeep lf line two\nfooter line three\r\n"),
    ("CRLF file, model sends a two-line bare-LF replacement",
     b"a = 0\r\nx = 1\r\nz = 9\r\n", "x = 1", "x = 2\ny = 3",
     b"a = 0\r\nx = 2\r\ny = 3\r\nz = 9\r\n"),
    ("CRLF file, model sends a bare-LF two-line old_string",
     b"a = 0\r\nx = 1\r\ny = 1\r\nz = 9\r\n", "x = 1\ny = 1", "x = 2\ny = 2",
     b"a = 0\r\nx = 2\r\ny = 2\r\nz = 9\r\n"),
]


def _decode(data: bytes) -> str:
    return data.decode("utf-8", "surrogateescape")


def _encode(text: str) -> bytes:
    return text.encode("utf-8", "surrogateescape")


def check(patch) -> Result:
    failures = []
    for name, data, old, new, expected in FIXTURES:
        try:
            got = _encode(patch(_decode(data), old, new))
        except ValueError as exc:
            failures.append(f"{name}: edit refused ({exc})")
            continue
        if got != expected:
            failures.append(f"{name}: untouched text rewritten ({len(expected)} bytes expected, "
                            f"{len(got)} written)")
    if failures:
        return Result(False, f"{len(failures)} of {len(FIXTURES)} edits changed more than the edit; "
                             f"first: {failures[0]}")
    return Result(True, f"all {len(FIXTURES)} edits changed only the edited text, byte for byte")


CASE = Case(
    number=1,
    slug="patch-line-endings",
    title="A one-line patch rewrites line endings across the whole file",
    failure_class="Data integrity: silent whole-file churn",
    issues=["125518", "163671"],
    upstream_status="Open upstream as of main 28829d1f (2026-12-04). The fix here is a proposal, not upstream's.",
    credit="Reported by jonpol01 in #125518 (with the full table of cases, a proposed fix and open PR #125519) "
           "and again by quietorbyte in #163671.",
    buggy=buggy,
    fixed=fixed,
    check=check,
    evidence=[
        Evidence("main 2026-12-04", MAIN, "tools/file_operations.py",
                 "new_content = _normalize_line_endings(new_content, file_ending)", True,
                 "patch_replace still normalizes the whole result"),
        Evidence("main 2026-12-04", MAIN, "tools/file_operations_common.py",
                 'lf_normalized = text.replace("\\r\\n", "\\n").replace("\\r", "\\n")', True,
                 "the normalizer turns every CRLF and lone CR into LF first, as modelled here"),
    ],
)
