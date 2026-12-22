"""Regression tests for the fixed versions, beyond what each reproducer checks."""
import unittest

from hrr.cases import c01_line_endings as c1
from hrr.cases import c02_netrc_redaction as c2
from hrr.cases import c03_env_port_type as c3
from hrr.cases import c04_cron_teardown_leak as c4
from hrr.cases import c05_restart_drops_updates as c5
from hrr.cases import c06_trace_context_pairing as c6
from hrr.cases import c07_heartbeat_local_stall as c7
from hrr.cases import c08_lease_renewal_blocked as c8


class LineEndings(unittest.TestCase):
    def test_pure_lf_file_stays_lf(self):
        self.assertEqual(c1.fixed("a\nx = 1\nb\n", "x = 1", "x = 2\ny = 2"), "a\nx = 2\ny = 2\nb\n")

    def test_last_line_without_newline_takes_previous_ending(self):
        self.assertEqual(c1.fixed("a\r\nx = 1", "x = 1", "x = 2\ny"), "a\r\nx = 2\r\ny")

    def test_lone_cr_inside_new_text_is_kept(self):
        self.assertEqual(c1.fixed("x = 1\n", "x = 1", "bar 1%\rbar 2%"), "bar 1%\rbar 2%\n")

    def test_ambiguous_match_is_refused(self):
        with self.assertRaises(ValueError):
            c1.fixed("x = 1\nx = 1\n", "x = 1", "x = 2")

    def test_missing_match_is_refused(self):
        with self.assertRaises(ValueError):
            c1.fixed("a\n", "zzz", "x")


class NetrcRedaction(unittest.TestCase):
    def test_login_and_host_stay_readable(self):
        out = c2.fixed("machine build.example.test login ci password open\\ sesame\n")
        self.assertIn("build.example.test", out)
        self.assertIn("login ci", out)
        self.assertNotIn("sesame", out)

    def test_two_entries_on_one_line(self):
        out = c2.fixed("machine a.test login u password p1\\ x machine b.test login v password p2\\ y\n")
        for secret in ("p1", "p2"):
            self.assertNotIn(secret, out)
        self.assertIn("b.test", out)

    def test_plain_text_is_untouched(self):
        text = "# my notes about passwords\nPATH=/a:/b\n"
        self.assertEqual(c2.fixed(text), text)


class EnvPort(unittest.TestCase):
    def test_leading_zeros_accepted(self):
        self.assertEqual(c3.fixed_port("08080"), 8080)

    def test_bounds(self):
        self.assertEqual(c3.fixed_port("65535"), 65535)
        self.assertIsNone(c3.fixed_port("65536"))
        self.assertIsNone(c3.fixed_port(""))
        self.assertIsNone(c3.fixed_port(False))

    def test_unset_variable_is_refused(self):
        self.assertIsNone(c3.fixed({"port": "${NOT_SET}"}, {}))

    def test_another_variable_name_resolves_to_an_int(self):
        # Not the reproducer's fixture: any ${VAR} must come back as a usable int port.
        port = c3.fixed({"enabled": True, "host": "127.0.0.1", "port": "${PORT}"}, {"PORT": "8443"})
        self.assertEqual(port, 8443)
        self.assertIsInstance(port, int)


class CronTeardown(unittest.TestCase):
    def tearDown(self):
        c4.Agent.close_all()

    def test_store_failure_never_masks_the_run_result(self):
        db = c4.LatchedSessionDB(healthy=False)
        self.assertEqual(c4.fixed(db, "job", "cron_000001"), "ok: job done")
        self.assertEqual(len(c4.Agent.live), 0)

    def test_teardown_still_runs_when_the_job_itself_raises(self):
        class Boom(c4.Agent):
            def run(self, job_name):
                raise ValueError("job failed")
        original = c4.Agent
        c4.Agent = Boom
        try:
            with self.assertRaises(ValueError):
                c4.fixed(c4.LatchedSessionDB(healthy=False), "job", "cron_000002")
        finally:
            c4.Agent = original
        self.assertEqual(len(c4.Agent.live), 0)

    def test_healthy_store_gets_titles_and_ends(self):
        db = c4.LatchedSessionDB(healthy=True)
        c4.fixed(db, "job", "cron_000003")
        self.assertEqual(db.titles["cron_000003"], "cron job run")
        self.assertIn("cron_000003", db.ended)


class RestartDelivery(unittest.TestCase):
    def test_mock_api_confirms_only_below_offset(self):
        api = c5.MockBotAPI()
        for text in "abc":
            api.send(text)
        self.assertEqual([t for _, t in api.get_updates(2)], ["b", "c"])
        self.assertEqual([t for _, t in api.get_updates(0)], ["b", "c"])  # a is gone for good

    def test_burst_during_restart(self):
        """Several messages arriving at once around the restart: none lost, none doubled."""
        api, replies, log = c5.MockBotAPI(), {}, []
        old, new = c5.Gateway("old", api, replies, log), c5.Gateway("new", api, replies, log)
        for i, op in enumerate(c5.NORMAL_RUNNING + c5.fixed):
            api.send(f"m{i}")
            getattr(old, op)()
        for op in ("poll", "flush", "poll", "flush"):
            getattr(new, op)()
        self.assertEqual(len(replies), len(c5.NORMAL_RUNNING + c5.fixed))
        self.assertTrue(all(len(v) == 1 for v in replies.values()), replies)
        self.assertEqual(log, [])


class TraceContext(unittest.TestCase):
    def test_closing_on_the_opening_thread_works_for_both(self):
        # Sanity check on the model: the bug needs the close to happen in another Context.
        for cls in (c6.buggy, c6.fixed):
            tracer = c6.Tracer()
            plugin = cls(tracer)
            plugin.open_turn(1)
            plugin.end_turn(1)
            self.assertEqual(tracer.detach_failures, 0)

    def test_fixed_close_restores_the_outer_span(self):
        tracer, hooks = c6.Tracer(), c6.HookRunner()
        try:
            plugin = c6.fixed(tracer)
            hooks.run(plugin.open_turn, 7)
            hooks.run(plugin.end_turn, 7)
            self.assertIsNone(plugin.state[7]["context"].run(c6.CURRENT_SPAN.get))
        finally:
            hooks.close()


class HeartbeatStall(unittest.TestCase):
    def test_stall_just_under_the_slack_is_not_excused(self):
        # A tick only slightly late is not proof of a stall; a dead socket is still caught on time.
        killed_at = c7.simulate(c7.fixed, alive=False, stalls=[(31, 49)])
        self.assertIsNotNone(killed_at)
        self.assertLessEqual(killed_at, c7.simulate(c7.buggy, alive=False, stalls=[(31, 49)]))

    def test_repeated_freezes_never_hide_a_dead_socket_forever(self):
        # The freezes run to the very end of the simulation, so a fix that forgives every stall
        # cannot pass by waiting for them to stop.
        for frozen, every in ((30, 60), (25, 30), (19, 20)):
            with self.subTest(frozen=frozen, every=every):
                freezes = [(s, s + frozen) for s in range(31, 3000, every)]
                killed_at = c7.simulate(c7.fixed, alive=False, stalls=freezes, duration=3000)
                self.assertIsNotNone(killed_at)
                self.assertLessEqual(killed_at, 15 + c7.DEAD + 2 * c7.INTERVAL + 2 * every)

    def test_the_forks_window_restart_misses_a_dead_socket_under_recurring_freezes(self):
        # Why this repo's fix differs from the fork's: restarting the window on every late tick
        # hides a dead socket for as long as the freezes keep coming.
        freezes = [(s, s + 30) for s in range(31, 3000, 60)]
        self.assertIsNone(c7.simulate(c7.fork_tick, alive=False, stalls=freezes, duration=3000))
        self.assertFalse(c7.check(c7.fork_tick).passed)

    def test_short_freeze_with_a_very_late_ack_is_a_known_gap(self):
        # The second freeze delays a tick by less than the slack, while the ack, 40 s late, sits unread.
        # The write-up states this limit; if the fix ever covers it, update both.
        freezes = [(11, 31), (68, 77)]
        self.assertEqual(c7.simulate(c7.fixed, alive=True, stalls=freezes, ack_delay=40), 77)
        self.assertIsNone(c7.simulate(c7.fixed, alive=True, stalls=freezes, ack_delay=30))

    def test_freeze_right_after_a_ping_keeps_a_live_socket(self):
        # The client sends a ping at 15 s and freezes from 16 s to 70 s, so the ack waits unread.
        self.assertIsNone(c7.simulate(c7.fixed, alive=True, stalls=[(16, 70)]))


class LeaseRenewal(unittest.TestCase):
    def test_a_stale_owner_cannot_renew(self):
        store = c8.JobStore()
        store.try_claim("A", 0)
        store.try_claim("B", 61)            # A's lease expired, B took over
        self.assertFalse(c8.fixed(store, "A", 70))
        self.assertEqual(store.claim[0], "B")

    def test_renewal_extends_the_lease(self):
        store = c8.JobStore()
        store.try_claim("A", 0)
        self.assertTrue(c8.fixed(store, "A", 50))
        self.assertFalse(store.try_claim("B", 70))

    def test_renewal_succeeds_while_the_fence_is_held(self):
        # The run thread holds the fence across a slow delivery; the heartbeat must not wait on it.
        store = c8.JobStore()
        store.try_claim("A", 0)
        with store.fence:
            self.assertTrue(c8.fixed(store, "A", 50))
        self.assertEqual(store.claim, ("A", 50 + c8.TTL))


if __name__ == "__main__":
    unittest.main()
