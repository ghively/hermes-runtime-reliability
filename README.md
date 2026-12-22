# hermes-runtime-reliability

Eight real bugs from [Hermes Agent](https://github.com/NousResearch/hermes-agent), the open-source
agent by Nous Research, written up the way a field engineer would hand them to a team: what the
user saw, why it happened, a reproducer that fails, a fix that passes, and a regression test that
keeps it fixed.

Everything runs offline with the Python standard library. No GPU, no API keys, no Hermes install.

```
git clone https://github.com/ghively/hermes-runtime-reliability && cd hermes-runtime-reliability
python -m hrr
```

(Use Python 3.11 or newer; on systems where `python` is not on the path, use `python3`.)

That one command runs every reproducer twice: against a model of the buggy code (the bug must show)
and against the fixed code (the check must pass). It exits 0 only when all eight do both.

## The cases

Cases 1 to 5 come from public upstream issues. Cases 6 to 8 are bugs the author hit and fixed in
their own private fork of Hermes Agent. Others had reported case 6 and fixed case 8 upstream first.
The fork is private, so its history can't be checked from here; take those three accounts of it on the author's word.

| # | What broke | Kind of failure | Where it came from | Status upstream |
|---|---|---|---|---|
| 1 | [A one-line patch rewrites line endings across the whole file](docs/cases/01-patch-line-endings.md) | Data integrity | [#125518](https://github.com/NousResearch/hermes-agent/issues/125518) | Still open; fix here is a proposal |
| 2 | [Secret redaction shows half of a netrc password with a backslash escape](docs/cases/02-netrc-escaped-passwords.md) | Security | [#157366](https://github.com/NousResearch/hermes-agent/issues/157366) | Fixed in v0.23.6 |
| 3 | [A port set through `${VAR}` stays a string, so the Webapp stays off](docs/cases/03-env-expanded-port.md) | Configuration | [#160418](https://github.com/NousResearch/hermes-agent/issues/160418) | Fixed in v0.23.6 |
| 4 | [A failed title lookup in cleanup skips agent teardown on every cron tick](docs/cases/04-cron-teardown-leak.md) | Resource leak | [#138160](https://github.com/NousResearch/hermes-agent/issues/138160) | Fixed in v0.23.6 |
| 5 | [A planned restart loses messages Telegram already counts as delivered](docs/cases/05-restart-drops-confirmed-updates.md) | Message delivery | [#163098](https://github.com/NousResearch/hermes-agent/issues/163098) | Fixed on main by #163116, Dec 2026 |
| 6 | [A tracing span opened in one context is closed in another, so every turn leaks](docs/cases/06-trace-context-pairing.md) | Observability | [#95057](https://github.com/NousResearch/hermes-agent/issues/95057); hit again in the private fork | Reported by others first; fixed in [hermes-official-plugins#74](https://github.com/NousResearch/hermes-official-plugins/pull/74) |
| 7 | [A client that froze for a few seconds decides the healthy server is dead](docs/cases/07-heartbeat-local-stall.md) | Liveness | Private fork; the buggy code was upstream's | Upstream reworked this code; not checked. Fix here bounds the fork's |
| 8 | [A job's lease renewal waits behind its own slow delivery, so the job runs twice](docs/cases/08-lease-renewal-blocked.md) | Coordination | Private fork | Fixed upstream first ([`87b013b2`](https://github.com/NousResearch/hermes-agent/commit/87b013b2)) |

They were picked to cover different ways an agent runtime fails in the field, and because each one
can be reproduced honestly without a model or a network.

## What you see when you run it

```
Case 4: A failed title lookup in cleanup skips agent teardown on every cron tick
  Resource leak: cleanup that can raise inside finally. Upstream: #138160, #146855, #164177. Fixed upstream in v0.23.6 (commit 19f897b8, guards the lookup).
  buggy version  REPRODUCED   after 200 ticks with the store down: 200 agents never torn down (400 file descriptors leaked), 200 runs reported a cleanup error instead of their real result
  fixed version  PASSES       200 ticks with the store down: 0 leaked agents, every run kept its real result

Case 5: A planned restart loses messages Telegram already counts as delivered
  Delivery: acknowledgement before durable handling. Upstream: #163098. Fixed upstream by #163116 (merged 2026-12-03 as 46616bef); main settles inbound input before draining.
  buggy version  REPRODUCED   5 of 10 probes got no reply, 0 got two; e.g. old: dropping 'probe': no gateway message handler is installed
  fixed version  PASSES       all 11 probes across the restart got exactly one reply

Case 8: A job's lease renewal waits behind its own slow delivery, so the job runs twice
  Coordination: lease heartbeat behind the lock it protects. Hit again in the author's private fork. Fixed upstream first (87b013b2, 2026-09-12); fixed again in the fork (2026-09-19).
  buggy version  REPRODUCED   job delivered 2 times (B@60, A); 3 of 3 lease renewals reported ownership lost
  fixed version  PASSES       delivered once; all 7 lease renewals succeeded during a 150 s delivery with a 60 s lease

8 of 8 cases: bug reproduced and fix verified.
```

Other commands:

| Command | What it does |
|---|---|
| `python -m hrr run 2` | One case only |
| `python -m hrr list` | List the cases |
| `python -m unittest discover -s tests -v` | The regression tests |
| `python -m hrr upstream` | Ties each case to real Hermes Agent source (below). The only command that uses the network |

`make run`, `make test` and `make upstream` do the same.

## How the reproducers stay tied to the real code

The bugs live in a large runtime, so each case keeps a **distilled model**: the few lines that matter,
with the same control flow, regexes and rules as upstream, and nothing else. Each write-up has a
"How faithful the model is" section that says what was kept and what was left out.

To keep the models tied to the real code, `python -m hrr upstream` downloads the exact upstream files
each case cites, at pinned commits (v0.23.4 before the fixes, v0.23.6 after, and main on 2026-12-04; cases 6 and 7 at the releases that had the bug; case 8 checks that upstream main carries the same fix as the fork),
checks each file's SHA-256 against [`hrr/upstream_pins.json`](hrr/upstream_pins.json), and confirms
the quoted lines are where the write-up says they are: the buggy line before the fix, the fixed line
after. For case 2 the buggy and fixed regexes in this repo are compared with upstream's character for
character. It reads upstream code as text and never imports or runs it.

```
13 of 13 upstream source checks match the case write-ups.
```

Five more things keep the reproducers honest:

- Case 2 does not decide what a password "should" be: it asks Python's own `netrc` parser.
- Case 4 gives each simulated agent a real OS pipe, so a leak is a real leaked file descriptor.
- Case 6 uses Python's real `contextvars` on a real thread pool, so the failure is CPython's own `ValueError`.
- Case 8 uses real threads and a real lock with a timeout; only the lease clock is simulated. It was
  also checked by hand against real upstream code before and after the fix. There the first run was
  recorded as failed, but the double run was not reproduced, and the script for that check is not in this
  repo (see the [write-up](docs/cases/08-lease-renewal-blocked.md#check-against-real-upstream-code)).
- Case 7 models TypeScript code in Python on a fake event-loop clock, and says so. Its fixed version
  is a bounded correction of the fork's fix, which a recurring freeze could defeat; the write-up shows both,
  and the one shape of freeze the fixed version still gets wrong.

## Repo layout

```
hrr/
  cases/c0N_*.py      one file per case: buggy version, fixed version, reproducer, upstream evidence
  case.py             the shape every case shares
  cli.py              python -m hrr
  upstream.py         pinned-source check (text only, SHA-256 verified)
  upstream_pins.json
docs/cases/           one write-up per case
tests/                reproducer tests and extra regression tests per fix
```

Adding a case means one module in `hrr/cases/`, one write-up in `docs/cases/`, and one line in
`hrr/cases/__init__.py`. The tests pick it up.

## What "finished" means for this repo

- [x] Eight cases, each covering a different failure class: five from public Hermes Agent issues, three hit in the author's own fork
- [x] One command runs every reproducer offline and exits non-zero if any bug stops reproducing or any fix fails
- [x] Each fix has regression tests beyond its reproducer (edge cases, no loosened validation), and each of
  them fails on its own if that case's fix is reverted to the buggy version
- [x] Each write-up says what the user saw, the root cause, the fix, how faithful the model is, and who to credit
- [x] Each case is tied to pinned upstream source, SHA-256 verified, read as text only
- [x] Standard library only; tested on Python 3.11, 3.12 and 3.13
- [x] CI on Linux and Windows, plus the upstream source check
- [x] Invented data only (hosts, passwords, job names); nothing from any employer, nothing personal

## Credit

The bugs were found and reported by the people named in each write-up, and fixed upstream by the
Hermes Agent contributors named there. Case 1 is still open upstream; its fix here is a proposal.
Cases 6 to 8 were hit and fixed by the author in their own Hermes Agent fork, working with an AI
coding agent. Case 6 had been reported first by kfezer and shauneccles, and upstream's fix is
kfezer's, salvaged by jonpol01, with aahmed954 credited. Case 8 had already been fixed upstream by
KoNit-K. Case 7's bug was in upstream's code; no claim is made that nobody else saw it.
This repo reproduces and explains their work; it does not claim it. Hermes Agent is by
[Nous Research](https://nousresearch.com) under the MIT license. No upstream file is vendored here;
two modules carry copied upstream code: case 1 (`_detect_line_ending`, `_normalize_line_endings`) and
case 2 (a reduced, adapted `_netrc_sub`). Both are credited in place, and Nous Research's copyright and
permission notice is in [LICENSE-hermes-agent](LICENSE-hermes-agent).

## License

MIT. See [LICENSE](LICENSE).

## Related

- [hermes-operator-toolkit](https://github.com/ghively/hermes-operator-toolkit): guard rails, checks and runbooks for a running Hermes.
- [hermes-field-engineering-lab](https://github.com/ghively/hermes-field-engineering-lab): a made-up company deploying Hermes end to end.
