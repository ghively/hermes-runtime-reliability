"""Case 8: a job's lease renewal waits behind its own slow delivery, so the job runs twice.

Hit again in the author's own Hermes Agent fork (September 2026). Upstream had
fixed the same bug a week earlier (commit 87b013b2, by KoNit-K); the fork hit it again on its own
branch and landed the same fix. Credit for the first fix is upstream's.

A cron run claims its job with a lease (a ``fire_claim`` with a time-to-live). While the run works,
a heartbeat thread renews the lease. Side effects such as delivering the result to Slack run
inside a per-job "fire fence" lock, so a stale runner cannot deliver twice. The heartbeat took the
same fence. The fence's re-entry is per thread, so while the run thread held it across a slow
delivery, the heartbeat thread waited, timed out, and reported "ownership lost". The lease then
expired, another scheduler saw a free job, claimed it and fired it again: the user got the same
report twice, and the first run was recorded as failed although its delivery had landed.

The model uses real threads and a real lock with a timeout for the fence, and a fake clock for
the lease, so the outcome is deterministic.
"""
from __future__ import annotations

import threading

from hrr.case import Case, Evidence, Result

MAIN = "28829d1f330cd2488114ee51405f0194fbc32682"  # upstream main on 2026-12-04

TTL = 60            # lease length, seconds of fake time
RENEW_EVERY = 20    # heartbeat interval
DELIVERY_TAKES = 150
FENCE_WAIT = 0.05   # real seconds the heartbeat waits for a lock before giving up


class JobStore:
    def __init__(self):
        self.store_lock = threading.Lock()   # serializes every jobs-store mutation
        self.fence = threading.Lock()        # held across side effects
        self.claim = None                    # (owner, expires_at)
        self.deliveries: list[str] = []

    def try_claim(self, owner, now) -> bool:
        with self.store_lock:
            if self.claim is None or self.claim[1] <= now:
                self.claim = (owner, now + TTL)
                return True
            return False

    def _refresh(self, owner, now) -> bool:
        with self.store_lock:
            if self.claim is None or self.claim[0] != owner:
                return False
            self.claim = (owner, now + TTL)
            return True


def buggy_heartbeat(store: JobStore, owner, now) -> bool:
    if not store.fence.acquire(timeout=FENCE_WAIT):
        return False                         # reported as "ownership lost"
    try:
        return store._refresh(owner, now)
    finally:
        store.fence.release()


def fixed_heartbeat(store: JobStore, owner, now) -> bool:
    return store._refresh(owner, now)        # the store lock already serializes the compare-and-refresh


buggy = buggy_heartbeat
fixed = fixed_heartbeat


def run(heartbeat):
    """Runner A claims at t=0 and delivers slowly. Its heartbeat thread renews on schedule while A
    holds the fence. Scheduler B looks for a free job every 10 s and fires it if it can claim it."""
    store, renew_results = JobStore(), []
    assert store.try_claim("A", 0)
    with store.fence:                                  # A's slow delivery
        for now in range(10, DELIVERY_TAKES + 1, 10):
            if now % RENEW_EVERY == 0:
                out = {}
                t = threading.Thread(target=lambda n=now, o=out: o.setdefault("ok", heartbeat(store, "A", n)))
                t.start()
                t.join(timeout=5)
                renew_results.append(out.get("ok", False))
            if store.try_claim("B", now):              # another scheduler's tick
                store.deliveries.append(f"B@{now}")    # B fires the job again (it would take the fence later)
                break
        store.deliveries.append("A")                   # A's delivery lands
    return store.deliveries, renew_results


def check(heartbeat) -> Result:
    deliveries, renewals = run(heartbeat)
    lost = renewals.count(False)
    if len(deliveries) != 1 or lost:
        return Result(False, f"job delivered {len(deliveries)} times ({', '.join(deliveries)}); "
                             f"{lost} of {len(renewals)} lease renewals reported ownership lost")
    return Result(True, f"delivered once; all {len(renewals)} lease renewals succeeded during a "
                        f"{DELIVERY_TAKES} s delivery with a {TTL} s lease")


CASE = Case(
    number=8,
    slug="lease-renewal-blocked",
    title="A job's lease renewal waits behind its own slow delivery, so the job runs twice",
    failure_class="Coordination: lease heartbeat behind the lock it protects",
    issues=[],
    upstream_status="Fixed upstream first (87b013b2, 2026-09-12); fixed again in the fork (2026-09-19).",
    credit="Fixed first upstream by KoNit-K (87b013b2). Hit again and fixed in the author's own fork, "
           "working with an AI coding agent.",
    buggy=buggy,
    fixed=fixed,
    check=check,
    from_fork=True,
    upstream_first=True,
    evidence=[
        Evidence("main 2026-12-04", MAIN, "cron/jobs.py",
                 "Deliberately NOT under ``_under_fire_fence``: the run thread holds the per-job fence across",
                 True, "upstream's heartbeat no longer takes the fence, the same fix as the fork's"),
    ],
)
