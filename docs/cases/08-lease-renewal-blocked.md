# Case 8: a job's lease renewal waits behind its own slow delivery, so the job runs twice

**Failure class:** coordination, lease heartbeat behind the lock it protects
**Source:** hit and fixed in the author's own working fork of Hermes Agent (2026-09-19)
**Status upstream:** upstream fixed it first, in [`87b013b2`](https://github.com/NousResearch/hermes-agent/commit/87b013b2) by KoNit-K (2026-09-12); the fork hit it again on its own branch and landed the same fix

```
python -m hrr run 8
```

## What a user sees

A scheduled report arrives twice, and the job's history says the first run failed with
"fire claim ownership lost", although its delivery landed. It only happens when delivery is slow,
for example when the chat platform is lagging.

## Root cause

A cron run claims its job with a lease (a fire claim with a time-to-live), and a heartbeat thread
renews it while the run works. Side effects, such as delivering the result, run inside a per-job
"fire fence" lock so a stale runner cannot deliver twice. The heartbeat took the same fence. Its
re-entry is per thread, so while the run thread held the fence across a slow delivery, the heartbeat
thread waited, timed out and reported the lease lost. The lease then expired, another scheduler tick
found the job free, claimed it and fired it again.

## The fix

The heartbeat does not take the fence. The jobs-store lock already serializes the compare-and-refresh
of the lease, and the owner check stops a stale runner from renewing a claim someone else has
taken. Side effects and terminal writes stay behind the fence.

## Evidence

Real threads and a real lock with a timeout for the fence; a fake clock for the lease. A 150 s
delivery with a 60 s lease: the buggy heartbeat loses all three renewals before the lease expires,
and a second scheduler fires the job again at 60 s. The fixed heartbeat renews seven times and the
job is delivered once. `python -m hrr upstream` confirms upstream main carries the same fix.

## How faithful the model is

The fence, the store lock, the owner check and the renewal schedule are kept; the jobs file, the
scheduler loop and the real delivery are not.

## Field lesson

A lease heartbeat must never wait on a lock that the work it is keeping alive can hold. Give
liveness its own path.

## Credit

Fixed first upstream by KoNit-K (87b013b2). Hit again and fixed in the author's own fork, working
with an AI coding agent. Hermes Agent is by Nous Research (MIT).
