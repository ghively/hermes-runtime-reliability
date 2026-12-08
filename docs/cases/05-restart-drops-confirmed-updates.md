# Case 5: a planned restart loses messages Telegram already counts as delivered

**Failure class:** delivery, acknowledgement before durable handling
**Upstream:** [#163098](https://github.com/NousResearch/hermes-agent/issues/163098)
**Status upstream:** fixed by [#163116](https://github.com/NousResearch/hermes-agent/pull/163116) (merged as `46616bef` on 2026-12-03). On main the restart path settles inbound input before draining ([`gateway/restart_when_idle.py`](https://github.com/NousResearch/hermes-agent/blob/28829d1f330cd2488114ee51405f0194fbc32682/gateway/restart_when_idle.py)).

```
python -m hrr run 5
```

## What a user sees

An operator restarts the gateway the polite way (`SIGUSR1`, restart when idle). A user who sent a
message in the second or two around the restart never gets an answer. Nothing is in the server-side
queue to retry, because Telegram considers it delivered.

## Root cause

Telegram's `getUpdates` confirms by offset: a call with `offset=N` tells the server every update below
N was received, and the server forgets them. The gateway fetches, holds messages briefly in a debounce
buffer, then hands them to its handler. The old restart order was:

1. take an idle verdict,
2. set "draining",
3. stop: withdraw the handler and confirm the offset.

Anything fetched but still buffered was confirmed in step 3, then flushed to a process with no
handler: "Dropping inbound message: no gateway message handler is installed". The new process starts
from the server's offset and never sees it.

## The fix

Upstream's direction, modelled here: stop fetching (so nothing new is confirmed), settle everything
already fetched with the handler and admission still open, take a fresh idle verdict, then fence and
confirm. Unfetched messages stay on the server for the new process.

## Evidence

The model is deterministic: a mock Bot API with Telegram's offset rules, a gateway that polls, buffers
and flushes, and the restart plan run step by step. Like the reporter's real-gateway sweep, it sends
one marked message at every point of the restart and checks it gets exactly one reply across both
processes. Old order: 5 of 10 probes get no reply. New order: 11 of 11 get exactly one.

## How faithful the model is

Distilled only: no network, no Telegram, no Hermes gateway. It captures the ordering bug, not
upstream's concurrency (the real poller runs alongside the restart; here its last poll is one step).
No turn is ever running, so `idle_verdict` is a no-op: the model checks that fetched input is settled
before the offset is confirmed, not that the verdict is fresh. It also only exercises the "no
handler" drop, not the "refused as draining" one.
`python -m hrr upstream` confirms that `settle_inbound_for_restart` is absent at v0.23.6 and present on main.

## Field lesson

Acknowledge after durable handling, not on receipt. And test a restart by sweeping message arrival
across every step of it: a test that only sends after the last poll passes on the buggy order.

## Credit

Reported by edgecatlab in #163098 with a synthetic real-gateway sweep, and fixed by them in #163116,
with follow-up commits by Teknium, who merged it. Hermes Agent is by Nous Research (MIT).
