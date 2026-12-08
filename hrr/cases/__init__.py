"""The case studies, in reading order. 1-5 come from public upstream issues; 6-8 were hit
in the author's own Hermes Agent fork (6 and 8 had been reported or fixed upstream first)."""
from hrr.cases import (c01_line_endings, c02_netrc_redaction, c03_env_port_type,
                       c04_cron_teardown_leak, c05_restart_drops_updates, c06_trace_context_pairing,
                       c07_heartbeat_local_stall, c08_lease_renewal_blocked)

ALL = [m.CASE for m in (c01_line_endings, c02_netrc_redaction, c03_env_port_type,
                        c04_cron_teardown_leak, c05_restart_drops_updates, c06_trace_context_pairing,
                        c07_heartbeat_local_stall, c08_lease_renewal_blocked)]


def by_number(number: int):
    for case in ALL:
        if case.number == number:
            return case
    raise KeyError(number)
