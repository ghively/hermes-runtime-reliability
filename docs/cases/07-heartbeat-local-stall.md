# Case 7: a client that froze for a few seconds decides the healthy server is dead

**Failure class:** liveness, local stall mistaken for a dead peer
**Source:** found and fixed in the author's own working fork of Hermes Agent (September 2026), in the terminal UI's websocket client. The heartbeat with the bug was upstream's code (present at v2026.9.7)
**Status upstream:** upstream has since reworked this client's heartbeat (a shared client that counts any inbound frame as life); whether it also excuses a local stall was not checked

```
python -m hrr run 7
```

## What a user sees

In the terminal UI, mid-reply: "gateway exited - recovering your session", and the answer being
written is lost. The gateway log shows nothing wrong, because the gateway was fine. It happens on a
busy machine, which makes it look random.

## Root cause

The client pings every 15 s and declares the socket dead when an ack is more than 45 s late. Under
CPU starvation the client's own Node event loop stalled for tens of seconds. Node runs timers before
I/O, so when the loop woke up the heartbeat timer ran first, saw a ping sent before the stall with no
ack, and killed the connection, while the ack sat unread in the socket buffer.

## The fix

If a heartbeat tick arrives much later than its interval (interval plus 5 s of slack), that proves
this process was stalled, not the network. Any inbound frame after the ping also counts as life,
since the server answers in order and an ack can queue behind a long streamed reply.

The fork's fix answered a late tick by restarting the window. That has a hole: if the
client keeps freezing, say 30 s of every minute, every stall restarts the window again and a dead
socket is never detected. The fixed version in this repo bounds it instead. A late tick kills only
if the peer had already missed its deadline before the stall began; otherwise it waits for the I/O
phase right after it, which reads whatever arrived during the stall. The peer is judged only up to
the last moment this process was awake to read the socket, so a freeze longer than the slack never
counts against the peer, and it is never forgiven more than once. The fork's version is kept as
`fork_tick` for comparison.

One gap remains. A freeze that makes a tick late by less than the 5 s slack is treated as no freeze.
If the ack is also very late, about 40 s against the 45 s deadline, it can sit unread at that tick and
a live socket is killed. A regression test records this. Closing it means judging the peer after the
I/O phase instead of in the timer, which is a different fix from the one written up here.

## Evidence

A deterministic event loop on a fake clock: timers before I/O, nothing runs during a stall, one ack
per ping. Eight scenarios, checked both ways. The buggy client kills a live socket after a 50 s
freeze, after two long freezes, and when an ack waits behind a streaming reply. The fixed client
keeps all of those, and still catches a dead socket by each scenario's deadline: with no freeze
(75 s), after a 50 s freeze (96 s), and while the client keeps freezing 30 s a minute to the end of
the run (76 s). A regression test shows the fork's window restart never catches that last one.

## How faithful the model is

The original is TypeScript; the buggy version is the same decision logic in Python with the
original constants (15 s interval, 45 s deadline, 5 s slack). The fixed version is this repo's
correction of the fork's fix, not the code the fork shipped. The real client's reconnect and
session recovery are not modelled.

## Field lesson

A watchdog that runs in the process it watches has to tell "the other side went quiet" from "I was
not running". Measure your own tick lateness before blaming the peer, and test that the fix still
detects a real failure, including while the stalls keep coming: an excuse that can be granted
again and again is a way to never notice.

## Credit

Found and fixed by the author in their own Hermes Agent fork, working with an AI coding agent. The
bounded version of the fix came out of a later review of this repo.
Hermes Agent is by Nous Research (MIT).
