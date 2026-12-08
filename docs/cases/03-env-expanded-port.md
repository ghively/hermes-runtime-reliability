# Case 3: a port set through ${VAR} stays a string and the Webapp silently stays off

**Failure class:** configuration, type lost in environment expansion
**Upstream:** [#160418](https://github.com/NousResearch/hermes-agent/issues/160418)
**Status upstream:** fixed in v0.23.6 by [#160532](https://github.com/NousResearch/hermes-agent/pull/160532) (merged as [`d3ecbeeb`](https://github.com/NousResearch/hermes-agent/commit/d3ecbeeb0952)), which carries bluefateludi's fix from #160424 ([`ec725af6`](https://github.com/NousResearch/hermes-agent/commit/ec725af63df2)); the rule lives in `configured_port` in `gateway/webapp_listener.py`.

```
python -m hrr run 3
```

## What a user sees

With `WEBAPP_PORT=9120` in the profile's `.env` and `port: ${WEBAPP_PORT}` in `config.yaml`, the
gateway starts but the Webapp never listens. The log says
`webapp.port must be a port number (1-65535)`, which reads like a typo hunt. Writing the literal
`port: 9120` works.

## Root cause

`${VAR}` expansion produces text, so the listener receives `'9120'`. Its check accepted only a real
integer:

```python
valid_port = isinstance(port, int) and not isinstance(port, bool) and 1 <= port <= 65535
```

## The fix

Read decimal text first, then apply the same rule: `"0*[1-9][0-9]{0,4}"` (ASCII only) becomes an
`int`. That is upstream's approach. The reproducer also checks the fix did not loosen validation:
words, `0`, `70000`, `True`, `+9120`, `" 9120"` and Arabic-Indic digits (which Python's `int()` would
accept) are all still refused.

## How faithful the model is

The ${VAR} expansion and the port rule are modelled; the rest of the listener (host, public URL)
is not. `python -m hrr upstream` confirms both quoted rules at v0.23.4 and v0.23.6.

## Field lesson

Any config layer that interpolates environment variables needs schema-aware coercion after expansion,
or validation that names the type mismatch. "must be a port number" for `'9120'` costs an operator
an afternoon.

## Credit

Reported by wbrione in #160418, which also proposed accepting digit-only text. Fixed upstream by
bluefateludi (#160424, `ec725af6`), carried with extra hardening by unsupportedpastels in #160532.
Hermes Agent is by Nous Research (MIT).
