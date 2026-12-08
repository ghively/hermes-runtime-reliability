# Case 2: secret redaction shows half of a netrc password with a backslash escape

**Failure class:** security, secret leak in tool output
**Upstream:** [#157366](https://github.com/NousResearch/hermes-agent/issues/157366)
**Status upstream:** fixed in v0.23.6 by [`ab38bb77`](https://github.com/NousResearch/hermes-agent/commit/ab38bb77bf9a) (Hrijul Dey).

```
python -m hrr run 2
```

## What a user sees

Hermes masks secrets in what its tools show the model (`read_file`, `search_files`, `cat` in the
terminal). For a `.netrc` line like `password open\ sesame`, the model was shown
`password *** sesame`: half the password, in a transcript that may be logged or shared.

## Root cause

The netrc pass in `agent/redact_credential_stores.py` splits each line into tokens and masks the
token after `password`. Its tokenizer, `"[^"\r\n]*"?|\S+`, did not know netrc's backslash escapes.
Python's `netrc` module honours them (and curl accepts `\"` inside a quoted token). `open\ sesame`
became two tokens, and only the first was masked. `"open\"sesame tail"` broke the same way inside
quotes.

## The fix

Let a token hold `\.` escapes: `"(?:\\.|[^"\\\r\n])*"?|(?:\\.|\S)+`. Lines without backslashes
tokenize exactly as before. This is the regex upstream shipped; `python -m hrr upstream` checks that
the buggy and fixed regexes in this repo match v0.23.4 and v0.23.6 character for character.

## Evidence

The reproducer does not decide what the password "should" be. It writes each fixture to a temporary
netrc file, asks Python's own `netrc` parser what password a client would send, and then fails if any
4+ character piece of that password is still visible after redaction. The buggy tokenizer leaks on 2
of 4 lines; the fixed one on none. Hosts and passwords are invented.

## How faithful the model is

The netrc pass is a reduced copy of upstream's `_netrc_sub` (same line pattern, same keyword logic,
upstream's exact tokenizers). Left out: the INI and other credential-store passes in the same file,
and the small guard in `_netrc_sub` that skips a value another pass has already masked.
`python -m hrr upstream` compares the two tokenizer regexes as text; it never imports upstream code.

## Field lesson

A redactor must tokenize the way the consumer parses. When in doubt, test against the real parser
rather than against what the format "looks like".

## Credit

Reported by Tsury in #157366, with the same regex ready on a branch (GitHub would not let them open
the pull request). Fixed upstream by Hrijul Dey in #159288, landed by Teknium as `ab38bb77`.
Hermes Agent is by Nous Research (MIT).
