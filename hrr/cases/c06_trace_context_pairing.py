"""Case 6: a tracing span opened in one context is closed in another, so every turn leaks.

An upstream bug in the Langfuse observability plugin that Hermes Agent then bundled. kfezer reported
it with a fix (NousResearch/hermes-agent#62882, July 2026) and shauneccles filed #95057 (August
2026). The author hit it again and fixed it independently in a private fork
(September 2026). Credit for finding it is theirs.

Hermes runs plugin hooks on a bounded worker thread and gives each call its own
``contextvars.copy_context()``. The tracing plugin opened a turn's root span in one hook
(``pre_llm_call``), which attaches it to the OpenTelemetry context, and closed it from another
(``post_llm_call``, a cache eviction, or the ``atexit`` finalizer on the main thread). An attach is a
``ContextVar.set``; its token can only be reset in the ``Context`` that created it. So every close
raised inside ``detach``, OpenTelemetry logged "Failed to detach context", and the attach was never
unwound. Some turns also reached the close from two paths, and their root span ended twice.

The model uses Python's real ``contextvars`` (the same machinery OpenTelemetry uses), so the
failure here is the real ``ValueError`` CPython raises, not a simulation of it. Only the tracer is
stubbed.
"""
from __future__ import annotations

import contextvars
import threading
from concurrent.futures import ThreadPoolExecutor

from hrr.case import Case, Evidence, Result

V2026_9_21 = "d337b736aa1e8ebecfab043842d13e4a2d2f48a3"

CURRENT_SPAN: contextvars.ContextVar = contextvars.ContextVar("current_span", default=None)


class Tracer:
    """Just enough of an OpenTelemetry-style tracer: attach/detach on a ContextVar, and counters."""
    def __init__(self):
        self.lock = threading.Lock()
        self.detach_failures = 0
        self.ends: dict[str, int] = {}

    def attach(self, span):
        return CURRENT_SPAN.set(span)

    def detach(self, token):
        try:
            CURRENT_SPAN.reset(token)
        except ValueError:   # "...was created in a different Context"
            with self.lock:
                self.detach_failures += 1   # OpenTelemetry logs "Failed to detach context" here

    def end(self, span):
        with self.lock:
            self.ends[span] = self.ends.get(span, 0) + 1


class HookRunner:
    """Hermes-style dispatch: each hook call runs on a worker thread in its own copied Context."""
    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=2)

    def run(self, fn, *args):
        ctx = contextvars.copy_context()
        return self.pool.submit(ctx.run, fn, *args).result()

    def close(self):
        self.pool.shutdown(wait=True)


# --- Buggy: attach in the opening hook's Context, detach wherever the close happens -----------

class BuggyPlugin:
    def __init__(self, tracer):
        self.tracer, self.state = tracer, {}

    def open_turn(self, turn):
        span = f"root:{turn}"
        self.state[turn] = {"span": span, "token": self.tracer.attach(span)}

    def end_turn(self, turn):
        st = self.state.get(turn)
        if st is None:
            return
        self.tracer.end(st["span"])
        self.tracer.detach(st["token"])


# --- Fixed: the trace owns the Context it was entered in, and the close is idempotent -----------

class FixedPlugin:
    def __init__(self, tracer):
        self.tracer, self.state = tracer, {}

    def open_turn(self, turn):
        span = f"root:{turn}"
        owned = contextvars.copy_context()           # inherits the caller's context; the root span is
        token = owned.run(self.tracer.attach, span)  # current only inside ``owned`` (see the docs)
        self.state[turn] = {"span": span, "token": token, "context": owned,
                            "closed": False, "lock": threading.Lock()}

    def end_turn(self, turn):
        st = self.state.get(turn)
        if st is None:
            return
        with st["lock"]:                               # a finish, an eviction and atexit can all get here
            if st["closed"]:
                return
            st["closed"] = True
        self.tracer.end(st["span"])
        st["context"].run(self.tracer.detach, st["token"])   # unwind where it was wound


buggy = BuggyPlugin
fixed = FixedPlugin

TURNS = 50


def check(plugin_cls) -> Result:
    tracer, hooks = Tracer(), HookRunner()
    plugin = plugin_cls(tracer)
    try:
        for turn in range(TURNS):
            hooks.run(plugin.open_turn, turn)    # pre_llm_call
            hooks.run(plugin.end_turn, turn)     # post_llm_call, on another worker / Context
            if turn % 5 == 0:
                hooks.run(plugin.end_turn, turn)  # an eviction reaches the same turn
        for turn in range(TURNS):
            plugin.end_turn(turn)                # the atexit finalizer, on the main thread
    finally:
        hooks.close()
    double_ended = sum(1 for n in tracer.ends.values() if n > 1)
    if tracer.detach_failures or double_ended:
        return Result(False, f"{TURNS} turns: {tracer.detach_failures} 'Failed to detach context' errors, "
                             f"{double_ended} root spans ended more than once")
    return Result(True, f"{TURNS} turns: every attach detached in its own Context, every root ended exactly once")


CASE = Case(
    number=6,
    slug="trace-context-pairing",
    title="A tracing span opened in one context is closed in another, so every turn leaks",
    failure_class="Observability: context token reset across threads",
    issues=["95057"],
    upstream_status="Reported upstream first (#62882, #95057); fixed there on 2026-10-13 (hermes-official-plugins#74).",
    credit="Reported first by kfezer (#62882) and shauneccles (#95057). Upstream's fix is kfezer's, salvaged by "
           "jonpol01 (#120454), with aahmed954 credited (#120878). Hit again and fixed independently in the "
           "author's own fork, working with an AI coding agent.",
    upstream_first=True,
    evidence=[
        Evidence("v2026.9.21 (affected)", V2026_9_21, "plugins/observability/langfuse/__init__.py",
                 "return ctx, ctx.__enter__()", True,
                 "upstream's bundled plugin entered the root span in one hook and exited it in a later one"),
    ],
    buggy=buggy,
    fixed=fixed,
    check=check,
    from_fork=True,
)
