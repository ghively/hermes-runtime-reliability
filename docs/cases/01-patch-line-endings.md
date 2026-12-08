# Case 1: a one-line patch rewrites line endings across the whole file

**Failure class:** data integrity, silent whole-file churn
**Upstream:** [#125518](https://github.com/NousResearch/hermes-agent/issues/125518) (open; fix proposed in open PR [#125519](https://github.com/NousResearch/hermes-agent/pull/125519)), duplicate report [#163671](https://github.com/NousResearch/hermes-agent/issues/163671)
**Status upstream:** still open on main [`28829d1f`](https://github.com/NousResearch/hermes-agent/blob/28829d1f330cd2488114ee51405f0194fbc32682/tools/file_operations.py) (2026-12-04). The fix in this repo is a proposal, not upstream's.

```
python -m hrr run 1
```

## What a user sees

The agent edits one line of a file with its `patch` tool and reports success. `git diff` then shows
every line of the file changed, or a CRLF inside a test fixture silently turned into LF, or a
progress-bar capture with a lone `\r` split into two lines. The tool's own diff does not show any of it.

## Root cause

`patch_replace` in `tools/file_operations.py` replaces the matched text, then passes the **whole
file** through one normalizer:

```python
file_ending = _detect_line_ending(content)          # CRLF if any CRLF in the first 4 KB
if file_ending:
    new_content = _normalize_line_endings(new_content, file_ending)
```

`_normalize_line_endings` turns CRLF, lone CR and LF alike into the one target ending. The intent was
narrow (models send bare-LF text, so a replacement in a CRLF file should land as CRLF), but the call
covers every byte of the file.

## The fix (proposed)

Normalize only the replacement. Untouched bytes are written back exactly; line breaks inside the
new text take the ending of the region they replace (from the matched text if it spans a break,
otherwise from the line it sits on). See `fixed()` in [`hrr/cases/c01_line_endings.py`](../../hrr/cases/c01_line_endings.py).

## Evidence

The reproducer runs eight edits. Six come straight from the table in #125518 and the fixture in
#163671; the buggy version rewrites untouched text in all six. Two more make sure the fix keeps what
the normalization was for (bare-LF text from a model lands as CRLF in a CRLF file); both versions
pass those. `python -m hrr upstream` confirms the quoted call is still on main.

## How faithful the model is

Distilled. The line-ending helpers are copied in behaviour from `tools/file_operations_common.py`.
Upstream's fuzzy matcher is replaced by exact matching plus one retry with CRLF breaks (for a
bare-LF `old_string` in a CRLF file); every fixture has exactly one match, and both versions share
the matcher, so they differ only in how endings are written back. The full fix upstream would also
need `write_file`'s own CRLF pass and the V4A patch mode changed; #125518 lists both.

## Field lesson

"Preserve the file" has to mean bytes, not "same text after normalizing". A post-write check that
compares after normalizing endings (as upstream's does) cannot catch this class of bug.

## Credit

Found and documented by jonpol01 in #125518, with the full table of cases, a proposed fix and an
open pull request (#125519); reported again by quietorbyte in #163671. The fix in this repo is an
independent sketch, not theirs. Hermes Agent is by Nous Research (MIT).
