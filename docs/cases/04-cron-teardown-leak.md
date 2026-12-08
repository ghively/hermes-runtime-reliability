# Case 4: a failed title lookup in cleanup skips agent teardown on every cron tick

**Failure class:** resource leak, cleanup that can raise inside `finally`
**Upstream:** [#138160](https://github.com/NousResearch/hermes-agent/issues/138160); the teardown leak itself is [#146855](https://github.com/NousResearch/hermes-agent/issues/146855) (still open), with duplicate report [#164177](https://github.com/NousResearch/hermes-agent/issues/164177)
**Status upstream:** fixed in v0.23.6 by [`19f897b8`](https://github.com/NousResearch/hermes-agent/commit/19f897b831ac) (KoNit-K, with liuhao1024 and Teknium; a salvage of #138164).

```
python -m hrr run 4
```

## What a user sees

Once the session database hiccups (a timed-out write latches it off), every scheduled job reports a
confusing "session finalization disabled" error instead of its real result, and the gateway slowly
runs out of file descriptors (EMFILE). Upstream's own comment on that code names the end state.

## Root cause

`run_job` in `cron/scheduler.py` finalizes the session in a `finally` block, then tears the agent
down (HTTP client, sandbox processes, browser daemons). On a failed title write, finalization built
its fallback titles like this, outside the `try` that guarded the writes:

```python
fallbacks = (
    getattr(_sessions, "next_title_in_lineage", lambda b: b)(f"cron {job_id}"),   # can raise
    f"cron {job_id} {session_id[-6:]}",
)
```

With the store down, the lookup raised, the exception left the `finally`, and teardown never ran.

## The fix

Upstream gave the lookup its own guard. This repo's fixed version does that and one more thing:
teardown sits in its own `finally`, so no cleanup of the record can ever stand between a run and the
release of its resources. Both are in [`hrr/cases/c04_cron_teardown_leak.py`](../../hrr/cases/c04_cron_teardown_leak.py).

## Evidence

Each simulated agent owns a real OS pipe, so a skipped teardown is a real leaked file descriptor.
200 ticks with the store down: the buggy version leaks 200 agents (400 descriptors) and loses all 200
real results; the fixed version leaks none and keeps every result.

## How faithful the model is

Distilled: the control flow (finally, then finalize, then teardown) and the unguarded lookup are kept;
the real scheduler needs the whole Hermes runtime to import, so it is not loaded.
`python -m hrr upstream` confirms the quoted line at v0.23.4 and its guarded form at v0.23.6.

## Field lesson

Code in `finally` must not be able to raise before the part that releases resources. Put each
release in its own `finally`, and treat "best effort" bookkeeping as best effort for real.

## Credit

Reported by arminpressler in #138160 (the finalization crash), and by Yolo521-bot in #146855 (the
teardown leak) and again in #164177. Fixed upstream by KoNit-K, liuhao1024 and Teknium.
Hermes Agent is by Nous Research (MIT).
