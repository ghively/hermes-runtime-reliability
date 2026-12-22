"""Case 7: a client that froze for a few seconds decides the healthy server is dead.

Found in the author's own Hermes Agent fork (September 2026), in the terminal
UI's websocket client (TypeScript, ``ui-tui/src/gatewayClient.ts``). Modelled here in Python. The
heartbeat with the bug was upstream's code (present at v2026.9.7); the fix is the fork's.

The client pings the gateway every 15 s and declares the socket dead when an ack is 45 s late.
Under CPU starvation the client's own event loop can stall for tens of seconds. Node runs timers
before I/O, so when the loop wakes up the heartbeat timer fires FIRST, sees an old unanswered ping,
and kills the connection, while the ack that would have cleared it sits unread in the socket
buffer. The user sees "gateway exited - recovering your session" and loses the reply in flight;
the gateway was healthy the whole time.

The fork's fix: a heartbeat tick that arrives much later than its interval proves this process
was stalled, so it restarted the window instead of killing the socket. Any inbound frame after the
ping also counts as proof of life, since an ack can queue behind a slow reply.

Restarting the window has a hole: if the client keeps freezing (say 30 s of every minute), every
stall restarts the window again and a dead socket is never detected. This repo's version keeps
the idea but bounds it. A tick that arrives late kills only if the peer had already missed its
deadline before the stall began; otherwise it waits for the I/O phase that follows it to read
whatever arrived during the stall. In other words the peer is judged only up to the last moment
this process was awake to read the socket (the previous tick, after which I/O ran), so a stall
longer than the slack never counts against the peer, and is never forgiven more than once either.
A shorter one still can, if the ack is about 40 s late as well; the write-up says so.

The model is a deterministic event loop on a fake clock: timers before I/O, nothing runs during a
stall, one ack per ping. It checks both directions: a live socket must never be killed, and a dead
one must still be detected in bounded time, including while the client keeps freezing.
"""
from __future__ import annotations

from hrr.case import Case, Evidence, Result

V2026_9_7 = "2237be355906fbe6065ce1815711eee52b2d646e"

INTERVAL, DEAD, SLACK = 15, 45, 5


class Client:
    def __init__(self):
        self.pending = False
        self.sent_at = 0
        self.last_activity = 0
        self.last_tick = 0


def buggy_tick(c: Client, now: int) -> bool:
    """Returns True when the client kills the connection."""
    c.last_tick = now
    return c.pending and now - c.sent_at > DEAD


def fork_tick(c: Client, now: int) -> bool:
    """The fork's first fix: a late tick restarts the window. Kept for comparison only:
    repeated freezes restart it again and again, so a dead socket is never caught."""
    gap, c.last_tick = now - c.last_tick, now
    if c.pending:
        if gap > INTERVAL + SLACK:
            c.sent_at = now                       # we were stalled: restart the window
        elif c.last_activity > c.sent_at:
            c.sent_at = c.last_activity           # something arrived since the ping: socket is alive
    return c.pending and now - c.sent_at > DEAD


def fixed_tick(c: Client, now: int) -> bool:
    """Judge the peer only up to the last moment this process could read the socket."""
    awake_until, c.last_tick = c.last_tick, now   # the previous tick; its I/O phase ran after it
    if not c.pending:
        return False
    if c.last_activity > c.sent_at:
        c.sent_at = c.last_activity               # something arrived since the ping: socket is alive
    if now - awake_until > INTERVAL + SLACK:      # we were stalled: what arrived meanwhile is unread,
        return awake_until - c.sent_at > DEAD     # so only count time we were awake
    return now - c.sent_at > DEAD


buggy = buggy_tick
fixed = fixed_tick


def simulate(tick, *, alive=True, stalls=(), ack_delay=1, frames_every=0, duration=400):
    """Seconds until the client kills the socket, or None. ``stalls`` are (start, end) windows in
    which the client's loop runs nothing. A live server acks each ping after ``ack_delay`` s and,
    if ``frames_every``, also streams other frames (a long reply) that often."""
    c, inbound, next_tick = Client(), [], INTERVAL
    for now in range(duration + 1):
        if alive and frames_every and now % frames_every == 0:
            inbound.append((now, "frame"))
        if any(a <= now < b for a, b in stalls):
            continue
        if now >= next_tick:                       # timers first
            if tick(c, now):
                return now
            next_tick = now + INTERVAL
            if not c.pending:
                c.pending, c.sent_at = True, now
                if alive:
                    inbound.append((now + ack_delay, "ack"))
        arrived = [m for m in inbound if m[0] <= now]   # then I/O
        inbound = [m for m in inbound if m[0] > now]
        for _t, kind in arrived:
            c.last_activity = now
            if kind == "ack":
                c.pending = False
    return None


FOREVER = [(s, s + 30) for s in range(31, 400, 60)]   # 30 s frozen in every minute, to the end

# (name, kwargs, should be killed?, latest acceptable kill time)
SCENARIOS = [
    ("healthy, no stall", dict(alive=True), False, None),
    ("healthy, client froze 50 s", dict(alive=True, stalls=[(31, 81)]), False, None),
    ("healthy, two long freezes", dict(alive=True, stalls=[(31, 81), (150, 230)]), False, None),
    ("healthy, client keeps freezing 30 s a minute", dict(alive=True, stalls=FOREVER), False, None),
    ("healthy, ack queued 60 s behind a streaming reply",
     dict(alive=True, ack_delay=60, frames_every=5), False, None),
    ("dead socket", dict(alive=False), True, 15 + DEAD + INTERVAL),
    ("dead socket and a 50 s freeze", dict(alive=False, stalls=[(31, 81)]), True, 81 + DEAD + INTERVAL),
    ("dead socket while the client keeps freezing 30 s a minute",
     dict(alive=False, stalls=FOREVER), True, 15 + DEAD + 2 * INTERVAL + 30),
]


def check(tick) -> Result:
    wrong = []
    for name, kwargs, should_kill, deadline in SCENARIOS:
        killed_at = simulate(tick, **kwargs)
        if should_kill and (killed_at is None or killed_at > deadline):
            wrong.append(f"{name}: not detected by {deadline} s")
        elif not should_kill and killed_at is not None:
            wrong.append(f"{name}: live connection killed at {killed_at} s")
    if wrong:
        return Result(False, f"{len(wrong)} of {len(SCENARIOS)} scenarios wrong; first: {wrong[0]}")
    return Result(True, f"all {len(SCENARIOS)} scenarios right: live sockets survive freezes, dead ones are still caught")


CASE = Case(
    number=7,
    slug="heartbeat-local-stall",
    title="A client that froze for a few seconds decides the healthy server is dead",
    failure_class="Liveness: local stall mistaken for a dead peer",
    issues=[],
    upstream_status="Upstream has since reworked this client's heartbeat; whether it covers a local stall was not checked.",
    credit="Found and fixed by the author in their own Hermes Agent fork, working with an AI coding agent; "
           "the bounded fix here came out of a later review of this repo.",
    buggy=buggy,
    fixed=fixed,
    check=check,
    from_fork=True,
    evidence=[
        Evidence("v2026.9.7 (affected)", V2026_9_7, "ui-tui/src/gatewayClient.ts",
                 "if (this.heartbeatPendingId && now - this.heartbeatSentAt > WS_HEARTBEAT_DEAD_MS) {", True,
                 "upstream's client killed the socket on a late ack without checking its own tick lateness"),
    ],
)
