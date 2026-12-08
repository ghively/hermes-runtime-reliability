"""Case 3: a port set through ``${VAR}`` stays a string, so the gateway keeps its Webapp off.

Upstream: NousResearch/hermes-agent#160418, fixed in v0.23.6 (``configured_port``).

Hermes expands ``${VAR}`` references in ``config.yaml`` from the profile's ``.env``. Expansion
produces text, so ``port: ${WEBAPP_PORT}`` with ``WEBAPP_PORT=9120`` reaches the Webapp listener
as the string ``'9120'``. The listener accepted only a real integer, logged
"webapp.port must be a port number (1-65535)" and stayed off. A literal ``port: 9120`` worked.

The distilled model is a small config loader with the same ``${VAR}`` expansion and the same
port rule. ``python -m hrr upstream`` checks, as text, that the old rule is in
``gateway/webapp_listener.py`` at v0.23.4 and the new ``_DECIMAL_PORT`` pattern at v0.23.6; it does
not import or run upstream code.
"""
from __future__ import annotations

import re
from hrr.case import Case, Evidence, Result

V0_23_4 = "8fc0374447313e276f6b9a2764bfc750190c966a"
V0_23_6 = "a6d60eda2aa6d0bf59189a79647ca8e35600a141"

_VAR = re.compile(r"\$\{(\w+)\}")


def expand(value, env: dict):
    """``${NAME}`` expansion as a YAML loader sees it: a whole-value reference becomes text."""
    if isinstance(value, str):
        return _VAR.sub(lambda m: env.get(m.group(1), m.group(0)), value)
    return value


def buggy_port(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 65535 else None


_DECIMAL_PORT = re.compile(r"0*[1-9][0-9]{0,4}", re.ASCII)


def fixed_port(value):
    """Accept decimal text (what expansion produces), then apply the same rule as before.
    Booleans, signs, spaces, non-ASCII digits and out-of-range numbers are still refused."""
    if isinstance(value, str) and _DECIMAL_PORT.fullmatch(value):
        value = int(value.lstrip("0"))
    return buggy_port(value)


def webapp_port(block: dict, env: dict, port_rule):
    return port_rule(expand(block.get("port"), env))


def make_impl(port_rule):
    return lambda block, env: webapp_port(block, env, port_rule)


buggy = make_impl(buggy_port)
fixed = make_impl(fixed_port)

ENV = {"WEBAPP_PORT": "9120", "BAD_PORT": "ninety", "BIG_PORT": "70000", "ZERO_PORT": "0"}
# (config value, expected port or None). The first two are the bug report; the rest make sure the
# fix did not loosen validation.
FIXTURES = [
    ("${WEBAPP_PORT}", 9120),
    (9120, 9120),
    ("${BAD_PORT}", None),
    ("${BIG_PORT}", None),
    ("${ZERO_PORT}", None),
    (True, None),
    ("+9120", None),
    (" 9120", None),
    ("٩١٢٠", None),   # Arabic-Indic digits: int() accepts them, a port must not
]


def check(impl) -> Result:
    wrong = []
    for value, expected in FIXTURES:
        got = impl({"enabled": True, "host": "127.0.0.1", "port": value}, ENV)
        if got != expected:
            wrong.append(f"port {value!r} read as {got!r}, expected {expected!r}")
    if wrong:
        return Result(False, f"{len(wrong)} of {len(FIXTURES)} port values read wrong; first: {wrong[0]}")
    return Result(True, f"all {len(FIXTURES)} port values read right, including ${{WEBAPP_PORT}} -> 9120")


CASE = Case(
    number=3,
    slug="env-expanded-port",
    title="A port set through ${VAR} stays a string and the Webapp silently stays off",
    failure_class="Configuration: type lost in environment expansion",
    issues=["160418"],
    upstream_status="Fixed upstream in v0.23.6 by #160532 (d3ecbeeb), carrying ec725af6 from #160424.",
    credit="Reported by wbrione in #160418, which proposed accepting digit-only text; fixed upstream by "
           "bluefateludi (#160424, ec725af6), carried by unsupportedpastels in #160532.",
    buggy=buggy,
    fixed=fixed,
    check=check,
    evidence=[
        Evidence("v0.23.4 (before fix)", V0_23_4, "gateway/webapp_listener.py",
                 "valid_port = isinstance(port, int) and not isinstance(port, bool) and 1 <= port <= 65535", True,
                 "the old rule accepted only a real integer, as buggy_port does"),
        Evidence("v0.23.6 (after fix)", V0_23_6, "gateway/webapp_listener.py",
                 f'_DECIMAL_PORT = re.compile(r"{_DECIMAL_PORT.pattern}", re.ASCII)', True,
                 "the fix reads decimal text with the same pattern fixed_port uses"),
    ],
)
