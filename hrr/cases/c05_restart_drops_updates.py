"""Case 5: a planned restart loses Telegram messages the old process had already confirmed.

Upstream: NousResearch/hermes-agent#163098, closed as fixed on 2026-12-03. On main the restart
path settles inbound input before it starts draining (``gateway/restart_when_idle.py``,
``settle_inbound_for_restart``).

Telegram's Bot API confirms updates through ``getUpdates``: a call with ``offset=N`` tells the server
every update below N was received, and the server forgets them. The gateway fetches, holds messages
briefly in a debounce buffer, then hands them to its handler. During an in-band restart the old
process took its idle verdict, set "draining", and stopped (withdrawing the handler and confirming
the offset). Anything fetched but still buffered at that moment was already confirmed, so the server
would never send it again, and the old process had no handler left to answer it: the message was
dropped ("no gateway message handler is installed") or refused as draining. The model reproduces
the first path; its buggy order never flushes while the handler is still installed, so the
"refused as draining" path exists in the code but is not exercised.

The model here is deterministic: a mock Bot API with real offset-confirmation rules, a gateway that
polls, buffers and flushes, and a restart plan run step by step. Like the reporter's sweep, it
sends one uniquely marked message at every point of the restart and checks that each one gets
exactly one reply across the old and the new process. Distilled only: no network, no Telegram,
no Hermes gateway is started.
"""
from __future__ import annotations

from hrr.case import Case, Evidence, Result

V0_23_6 = "a6d60eda2aa6d0bf59189a79647ca8e35600a141"
MAIN = "28829d1f330cd2488114ee51405f0194fbc32682"  # main on 2026-12-04


class MockBotAPI:
    """Just enough of getUpdates: ``offset`` confirms (deletes) every update below it."""
    def __init__(self):
        self.pending: list[tuple[int, str]] = []
        self.next_id = 1

    def send(self, text: str):
        self.pending.append((self.next_id, text))
        self.next_id += 1

    def get_updates(self, offset: int):
        self.pending = [u for u in self.pending if u[0] >= offset]
        return list(self.pending)


class Gateway:
    def __init__(self, name: str, api: MockBotAPI, replies: dict, log: list):
        self.name, self.api, self.replies, self.log = name, api, replies, log
        self.offset = 0
        self.buffer: list[tuple[int, str]] = []
        self.fetching = True
        self.handler_installed = True
        self.draining = False

    # --- the pieces a restart plan is made of ---
    def poll(self):
        if not self.fetching:
            return
        batch = self.api.get_updates(self.offset)   # also confirms the previous batch
        self.buffer.extend(batch)
        if batch:
            self.offset = batch[-1][0] + 1

    def flush(self):
        batch, self.buffer = self.buffer, []
        for _uid, text in batch:
            if not self.handler_installed:
                self.log.append(f"{self.name}: dropping {text!r}: no gateway message handler is installed")
            elif self.draining:
                self.log.append(f"{self.name}: refusing {text!r}: gateway is draining")
            else:
                self.replies.setdefault(text, []).append(self.name)

    def idle_verdict(self):
        pass  # no turn is running in this model; the bug is in what the verdict ignores

    def set_draining(self):
        self.draining = True

    def stop_fetching(self):
        self.fetching = False   # nothing new is fetched, so nothing new is confirmed

    def settle(self):
        self.flush()            # handler and admission still open

    def confirm(self):
        self.api.get_updates(self.offset)   # confirm only what was fetched

    def withdraw_handler(self):
        self.handler_installed = False

    def stop(self):
        self.fetching = False
        self.withdraw_handler()
        self.confirm()


NORMAL_RUNNING = ["poll", "flush", "poll"]
# The old order: idle verdict, draining, and stop, while the poller can still run once and the
# debounce buffer flushes after the handler is gone.
buggy = ["idle_verdict", "set_draining", "poll", "stop", "flush"]
# Upstream's direction: stop fetching, settle what was fetched with the handler and admission open,
# take a fresh verdict, then fence and confirm.
fixed = ["stop_fetching", "settle", "idle_verdict", "set_draining", "confirm", "withdraw_handler"]


def run_once(plan, probe_at: int):
    """One restart with one probe message sent just before step ``probe_at`` of the whole timeline
    (normal running, then the restart plan, then the new process)."""
    api, replies, log = MockBotAPI(), {}, []
    old = Gateway("old", api, replies, log)
    new = Gateway("new", api, replies, log)
    timeline = [(old, op) for op in NORMAL_RUNNING + list(plan)] + [(new, op) for op in ("poll", "flush")]
    for step, (gateway, op) in enumerate(timeline):
        if step == probe_at:
            api.send("probe")
        getattr(gateway, op)()
    for op in ("poll", "flush", "poll", "flush"):   # let the new process catch up; no probes here
        getattr(new, op)()
    return replies.get("probe", []), log, len(timeline)


def check(plan) -> Result:
    _, _, steps = run_once(plan, 0)
    lost, doubled, example = 0, 0, ""
    for probe_at in range(steps):
        answered_by, log, _ = run_once(plan, probe_at)
        if not answered_by:
            lost += 1
            example = example or (log[-1] if log else "confirmed by the old process, never delivered to the new one")
        elif len(answered_by) > 1:
            doubled += 1
    if lost or doubled:
        return Result(False, f"{lost} of {steps} probes got no reply, {doubled} got two; e.g. {example}")
    return Result(True, f"all {steps} probes across the restart got exactly one reply")


CASE = Case(
    number=5,
    slug="restart-drops-confirmed-updates",
    title="A planned restart loses messages Telegram already counts as delivered",
    failure_class="Delivery: acknowledgement before durable handling",
    issues=["163098"],
    upstream_status="Fixed upstream by #163116 (merged 2026-12-03 as 46616bef); main settles inbound input before draining.",
    credit="Reported by edgecatlab in #163098 (with a synthetic real-gateway sweep) and fixed by them in #163116, "
           "with follow-ups by Teknium.",
    buggy=buggy,
    fixed=fixed,
    check=check,
    evidence=[
        Evidence("v0.23.6 (affected)", V0_23_6, "gateway/restart_when_idle.py",
                 "settle_inbound_for_restart", False, "the restart path had no inbound settle step"),
        Evidence("main 2026-12-04", MAIN, "gateway/restart_when_idle.py",
                 "settle_inbound_for_restart", True, "the restart path now settles inbound input first"),
    ],
)
