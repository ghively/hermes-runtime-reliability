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

## Check against real upstream code

The double run above is what the distilled model shows. It was also checked against the real upstream
code, before the fix (`476a45f4`) and after it (`87b013b2`), with the real 300 s lease, a 60 s heartbeat
and a 420 s delivery, and a second scheduler that claims the job only when it is listed as due:

- Before the fix the heartbeat waited 30 s on the fence, reported the lease lost at 90 s and stopped
  renewing. The delivery landed, and the run was recorded as failed. That part of "What a user sees"
  reproduced.
- After the fix all 6 renewals succeeded and the run was recorded as ok.
- The job ran **once** on both commits. During the delivery the second scheduler timed out on the fence,
  and in the 150 s after it the job was not due again. The second delivery was not reproduced on real code
  in that setup.

That check was run by hand. Its script and log are not in this repo.

So on real code the confirmed effect is a delivered run recorded as failed, with its lease no longer
renewed. Whether a second run follows depends on what the next scheduler tick finds.

## How faithful the model is

The fence, the store lock, the owner check and the renewal schedule are kept; the jobs file, the
scheduler loop and the real delivery are not.

## Field lesson

A lease heartbeat must never wait on a lock that the work it is keeping alive can hold. Give
liveness its own path.

## Credit

Fixed first upstream by KoNit-K (87b013b2). Hit again and fixed in the author's own fork, working
with an AI coding agent. Hermes Agent is by Nous Research (MIT).
