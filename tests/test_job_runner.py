import threading
import unittest
from translator.job_runner import run_jobs


class JobRunnerTests(unittest.TestCase):
    def test_all_items_translate_in_order(self):
        events = []
        pumps = [0]
        finished, cancelled = run_jobs(
            ["a", "b", "c"], lambda item: item.upper(),
            lambda *args: events.append(args),
            lambda: pumps.__setitem__(0, pumps[0] + 1),
            poll_interval=0.001, sleep=lambda seconds: None)
        self.assertEqual((finished, cancelled), (3, False))
        self.assertEqual([e[3] for e in events if e[0] == "done"],
                         ["A", "B", "C"])
        self.assertEqual([e[1] for e in events if e[0] == "start"], [0, 1, 2])
        # Every start is followed by its done.
        kinds = [e[0] for e in events]
        self.assertEqual(kinds, ["start", "done", "start", "done",
                                 "start", "done"])

    def test_empty_items_finish_immediately(self):
        calls = []
        finished, cancelled = run_jobs(
            [], lambda item: calls.append(item), lambda *args: None,
            lambda: None)
        self.assertEqual((finished, cancelled), (0, False))
        self.assertEqual(calls, [])

    def test_preset_cancel_translates_nothing(self):
        cancel = threading.Event()
        cancel.set()
        calls = []
        finished, cancelled = run_jobs(
            ["a", "b"], lambda item: calls.append(item), lambda *args: None,
            lambda: None, cancel_event=cancel)
        self.assertEqual((finished, cancelled), (0, True))
        self.assertEqual(calls, [])

    def test_cancel_mid_run_stops_worker_and_keeps_completed_result(self):
        calls = []
        gates = {item: threading.Event() for item in ("a", "b")}
        cancel = threading.Event()

        def translate(item):
            calls.append(item)
            gates[item].wait(2.0)
            return item.upper()

        def pump():
            if len(calls) == 1 and not gates["a"].is_set():
                gates["a"].set()
            elif len(calls) == 2:
                # User pressed cancel while the second item was in flight.
                cancel.set()
                gates["b"].set()

        def on_event(kind, index, item, result, error):
            if kind == "start" and item == "b" and len(calls) == 1:
                # Worker already reached "b" before the cancel was observed;
                # let its translate proceed so the join never times out.
                gates["b"].set()

        finished, cancelled = run_jobs(["a", "b"], translate, on_event,
                                       pump, cancel,
                                       poll_interval=0.001,
                                       sleep=lambda seconds: None)
        self.assertTrue(cancelled)
        self.assertEqual(finished, 1)          # "a" completed and delivered
        self.assertEqual(calls, ["a", "b"])    # "c"-like later items: none
        self.assertNotIn("c", calls)

    def test_per_item_errors_do_not_stop_the_run(self):
        events = []

        def translate(item):
            if item == "b":
                raise RuntimeError("boom")
            return item.upper()

        finished, cancelled = run_jobs(
            ["a", "b", "c"], translate,
            lambda *args: events.append(args), lambda: None,
            poll_interval=0.001, sleep=lambda seconds: None)
        self.assertEqual((finished, cancelled), (3, False))
        errors = [e for e in events if e[0] == "done" and e[4] is not None]
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0][1], 1)      # index of "b"
        self.assertIn("boom", str(errors[0][4]))
        self.assertEqual([e[3] for e in events
                          if e[0] == "done" and e[4] is None],
                         ["A", "C"])

    def test_pump_runs_while_worker_is_busy(self):
        gate = threading.Event()
        pumps = [0]

        def translate(item):
            gate.wait(2.0)
            return item.upper()

        def pump():
            pumps[0] += 1
            if pumps[0] >= 3:
                gate.set()

        finished, cancelled = run_jobs(
            ["a"], translate, lambda *args: None, pump,
            poll_interval=0.001, sleep=lambda seconds: None)
        self.assertEqual((finished, cancelled), (1, False))
        self.assertGreaterEqual(pumps[0], 2)   # the loop really pumped


if __name__ == "__main__":
    unittest.main()
