"""Case 4: a failed session-title lookup skips agent teardown, so every cron tick leaks.

Upstream: NousResearch/hermes-agent#138160 and #146855 (duplicate report #164177), fixed in v0.23.6
(commit 19f897b8).

``run_job`` in ``cron/scheduler.py`` finalizes the cron session in a ``finally`` block and then
tears the agent down (its HTTP client, sandbox processes, browser daemons). When the session
database had already failed, finalization tried a fallback title, and the fallback lookup
(``next_title_in_lineage``) was evaluated OUTSIDE the ``try`` that guarded the title writes. Its
exception escaped ``_finalize_cron_session``, skipped the teardown below it, and replaced the job's
real result with a misleading cleanup error. Upstream's comment on that code names the end state:
the gateway runs out of file descriptors (EMFILE).

The distilled model keeps that control flow and gives each agent a real OS pipe, so a skipped
teardown is a real leaked file descriptor. The upstream scheduler is not loaded (it needs the whole
runtime), so this case is distilled only.
"""
from __future__ import annotations

import os

from hrr.case import Case, Evidence, Result

V0_23_4 = "8fc0374447313e276f6b9a2764bfc750190c966a"
V0_23_6 = "a6d60eda2aa6d0bf59189a79647ca8e35600a141"


class SessionStoreDown(RuntimeError):
    pass


class LatchedSessionDB:
    """A session store that has latched itself off after a timed-out write: every call raises."""
    def __init__(self, healthy: bool):
        self.healthy = healthy
        self.titles: dict[str, str] = {}
        self.ended: set[str] = set()

    def _guard(self):
        if not self.healthy:
            raise SessionStoreDown("session finalization disabled after prior cleanup failure")

    def set_title(self, session_id, title):
        self._guard()
        self.titles[session_id] = title

    def next_title_in_lineage(self, base):
        self._guard()
        return f"{base} #2"

    def end_session(self, session_id):
        self._guard()
        self.ended.add(session_id)


class Agent:
    """Owns one OS resource (a pipe) the way a real agent owns an HTTP client and subprocesses."""
    live: set = set()

    def __init__(self):
        self.fds = os.pipe()
        Agent.live.add(self)

    def run(self, job_name):
        return f"ok: {job_name} done"

    def teardown(self):
        for fd in self.fds:
            os.close(fd)
        Agent.live.discard(self)

    @classmethod
    def close_all(cls):
        for agent in list(cls.live):
            agent.teardown()


# --- Buggy: the fallback lookup sits outside its guard ----------------------------------------

def buggy_finalize(db, job_id, session_id):
    try:
        db.set_title(session_id, f"cron {job_id} run")
    except Exception:
        fallbacks = (
            db.next_title_in_lineage(f"cron {job_id}"),   # evaluated here, unguarded
            f"cron {job_id} {session_id[-6:]}",
        )
        for title in fallbacks:
            try:
                db.set_title(session_id, title)
                break
            except Exception:
                continue
    try:
        db.end_session(session_id)
    except Exception:
        pass


def buggy(db, job_id, session_id):
    agent = Agent()
    try:
        return agent.run(job_id)
    finally:
        buggy_finalize(db, job_id, session_id)
        agent.teardown()   # never reached when finalize raises


# --- Fixed --------------------------------------------------------------------------------------

def fixed_finalize(db, job_id, session_id):
    try:
        db.set_title(session_id, f"cron {job_id} run")
    except Exception:
        fallbacks = [f"cron {job_id} {session_id[-6:]}"]
        try:   # the upstream fix: the lookup gets its own guard
            fallbacks.insert(0, db.next_title_in_lineage(f"cron {job_id}"))
        except Exception:
            pass
        for title in fallbacks:
            try:
                db.set_title(session_id, title)
                break
            except Exception:
                continue
    try:
        db.end_session(session_id)
    except Exception:
        pass


def fixed(db, job_id, session_id):
    agent = Agent()
    try:
        return agent.run(job_id)
    finally:
        # Belt and braces (this repo's addition): cleanup of the record can never stand
        # between the run and the release of its resources.
        try:
            fixed_finalize(db, job_id, session_id)
        finally:
            agent.teardown()


TICKS = 200


def check(run_job) -> Result:
    Agent.close_all()
    try:
        wrong_outcomes = 0
        for healthy in (True, False):
            db = LatchedSessionDB(healthy)
            for tick in range(TICKS):
                try:
                    outcome = run_job(db, "nightly-report", f"cron_{tick:06d}")
                except SessionStoreDown:
                    outcome = None
                wrong_outcomes += outcome != "ok: nightly-report done"
            if healthy and len(db.ended) != TICKS:
                return Result(False, f"healthy store: only {len(db.ended)} of {TICKS} sessions ended")
        leaked = len(Agent.live)
    finally:
        Agent.close_all()
    if leaked or wrong_outcomes:
        return Result(False, f"after {TICKS} ticks with the store down: {leaked} agents never torn down "
                             f"({2 * leaked} file descriptors leaked), {wrong_outcomes} runs reported a cleanup "
                             f"error instead of their real result")
    return Result(True, f"{TICKS} ticks with the store down: 0 leaked agents, every run kept its real result")


CASE = Case(
    number=4,
    slug="cron-teardown-leak",
    title="A failed title lookup in cleanup skips agent teardown on every cron tick",
    failure_class="Resource leak: cleanup that can raise inside finally",
    issues=["138160", "146855", "164177"],
    upstream_status="Fixed upstream in v0.23.6 (commit 19f897b8, guards the lookup).",
    credit="Reported by arminpressler in #138160 and by Yolo521-bot in #146855 (again in #164177); "
           "fixed upstream by KoNit-K, with liuhao1024 and Teknium (19f897b8).",
    buggy=buggy,
    fixed=fixed,
    check=check,
    evidence=[
        Evidence("v0.23.4 (before fix)", V0_23_4, "cron/scheduler.py",
                 'getattr(_sessions, "next_title_in_lineage", lambda b: b)(f"cron {job_id}"),', True,
                 "the lookup sits inside the fallback tuple, outside any try"),
        Evidence("v0.23.6 (after fix)", V0_23_6, "cron/scheduler.py",
                 '_fallback_titles.insert(0, getattr(_sessions, "next_title_in_lineage", lambda b: b)(f"cron {job_id}"))',
                 True, "the lookup moved under its own guard"),
    ],
)
