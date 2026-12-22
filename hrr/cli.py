"""Command line: ``python -m hrr`` runs every case offline."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from hrr import cases as registry

GREEN, RED, DIM, RESET = "\033[32m", "\033[31m", "\033[2m", "\033[0m"


def _color(ok: bool, text: str, use: bool) -> str:
    return f"{GREEN if ok else RED}{text}{RESET}" if use else text


def cmd_run(numbers, use_color: bool) -> int:
    known = {case.number for case in registry.ALL}
    unknown = [n for n in numbers if n not in known]
    if unknown:
        print(f"No case {', '.join(map(str, unknown))}. Cases are numbered "
              f"{min(known)} to {max(known)}; `python -m hrr list` shows them.", file=sys.stderr)
        return 2
    chosen = [registry.by_number(n) for n in numbers] if numbers else registry.ALL
    healthy = 0
    for case in chosen:
        bad, good = case.check(case.buggy), case.check(case.fixed)
        ok = (not bad.passed) and good.passed
        healthy += ok
        print(f"\nCase {case.number}: {case.title}")
        print(f"  {case.failure_class}. {case.origin}. {case.upstream_status}")
        print("  buggy version  " + _color(not bad.passed, "REPRODUCED " if not bad.passed else "NOT REPRODUCED", use_color)
              + f"  {bad.evidence}")
        print("  fixed version  " + _color(good.passed, "PASSES     " if good.passed else "STILL FAILS", use_color)
              + f"  {good.evidence}")
        print(f"  write-up: {case.doc}")
    print(f"\n{healthy} of {len(chosen)} cases: bug reproduced and fix verified.")
    return 0 if healthy == len(chosen) else 1


def cmd_list() -> int:
    for case in registry.ALL:
        print(f"{case.number}. {case.title}  [{case.origin}]")
    return 0


def cmd_upstream(cache: Path, use_color: bool) -> int:
    from hrr.upstream import PinMismatch, verify
    total = matched = 0
    print("Checking each case against real Hermes Agent source at pinned commits (read as text).\n")
    try:
        for case, ev, found, as_expected in verify(registry.ALL, cache):
            total += 1
            matched += as_expected
            state = "found" if found else "absent"
            print(f"Case {case.number} @ {ev.label} [{ev.commit[:10]}] {ev.path}: "
                  + _color(as_expected, f"line {state}", use_color) + f"\n    {ev.meaning}")
    except PinMismatch as exc:
        print(f"Stopped: {exc}. The cached or downloaded file is not the pinned upstream file.")
        return 1
    except OSError as exc:
        print(f"Could not download upstream files ({exc}). This check needs the network once; "
              "`python -m hrr` does not.")
        return 2
    print(f"\n{matched} of {total} upstream source checks match the case write-ups.")
    return 0 if matched == total else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m hrr", description=__doc__)
    sub = parser.add_subparsers(dest="cmd")
    run = sub.add_parser("run", help="run cases offline (default)")
    run.add_argument("numbers", nargs="*", type=int)
    sub.add_parser("list", help="list the cases")
    up = sub.add_parser("upstream", help="check each case against pinned upstream source (downloads once)")
    up.add_argument("--cache", type=Path, default=Path(".upstream-cache"))
    parser.add_argument("--no-color", action="store_true")
    for command in (run, up):   # accepted after the command too; SUPPRESS keeps a flag given before it
        command.add_argument("--no-color", action="store_true", default=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    use_color = sys.stdout.isatty() and not args.no_color
    if args.cmd == "list":
        return cmd_list()
    if args.cmd == "upstream":
        return cmd_upstream(args.cache, use_color)
    return cmd_run(getattr(args, "numbers", []), use_color)
