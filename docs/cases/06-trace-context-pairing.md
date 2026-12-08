# Case 6: a tracing span opened in one context is closed in another, so every turn leaks

**Failure class:** observability, context token reset across threads
**Source:** an upstream bug in the then-bundled Langfuse plugin, first reported by kfezer ([#62882](https://github.com/NousResearch/hermes-agent/pull/62882), July 2026) and shauneccles ([#95057](https://github.com/NousResearch/hermes-agent/issues/95057), August 2026). The author hit it again and fixed it independently in a private fork (September 2026)
**Status upstream:** fixed on 2026-10-13 in [hermes-official-plugins#74](https://github.com/NousResearch/hermes-official-plugins/pull/74), where the plugin had moved

```
python -m hrr run 6
```

## What a user sees

Traces in the observability backend come out partial or nameless, and the gateway log fills with
"Failed to detach context", roughly once per agent turn. Nothing crashes, so it is easy to live with
until the traces are needed.

## Root cause

Hermes runs plugin hooks on a bounded worker thread, and gives each call its own
`contextvars.copy_context()`. The tracing plugin opened a turn's root span in one hook
(`pre_llm_call`); entering it attaches the span to the OpenTelemetry context, which is a
`ContextVar.set` that returns a token. It closed the span from a different hook (`post_llm_call`),
from a cache eviction, or from the `atexit` finalizer on the main thread. A `ContextVar` token can only
be reset in the `Context` that created it, so every close raised `ValueError` inside `detach`, and
the attach was never unwound. Some turns also reached the close from two paths and ended twice.

## The fix

This is the fork's fix. The trace owns the `Context` it was entered in: open the span inside `copy_context().run(...)`, keep
that `Context` on the trace's state, and run the close inside the same `Context`, whichever thread
ends the turn. The close is idempotent (a lock and a flag), so a finish, an eviction and the
finalizer can all reach it and the span still ends exactly once.

Upstream fixed it another way: it opens the root with the detached `start_observation()`, so nothing is
attached and there is no token to unwind. That is kfezer's fix, salvaged by jonpol01
([#120454](https://github.com/NousResearch/hermes-agent/pull/120454)).

## Evidence

The model uses Python's real `contextvars`, the machinery OpenTelemetry uses, on a real thread
pool, so the failure is CPython's own `ValueError`. 50 turns, with one in five also hitting the
eviction path and all of them hitting the finalizer: the buggy plugin has 110 detach failures and 50
spans ended twice; the fixed one has none.

## How faithful the model is

The hook dispatcher (worker thread plus a copied context per call) and the open/close paths are
kept. The tracer is a stub: no Langfuse or OpenTelemetry SDK is installed. The check counts detach
failures and span ends; it does not check parenting. In the fixed version the root span is current
only inside the trace's own private `Context`, so child spans opened by other hook calls do not see
it as their parent unless they are handed it explicitly. Whether that matches the fork's real
plugin is not tested here.

## Field lesson

Anything that hands out a token for "undo" (context attach, a lock, a span) has to be undone in the
same scope that did it. When the close can come from several places, make it idempotent too.

## Credit

Reported first by kfezer (#62882) and shauneccles (#95057). Upstream's fix is kfezer's, salvaged by
jonpol01 (#120454), with aahmed954 credited (#120878). Hit again and fixed independently in the
author's own fork, working with an AI coding agent.
Hermes Agent is by Nous Research (MIT).
