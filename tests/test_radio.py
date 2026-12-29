"""MT6639 ownership and concurrency tests. All events and lease ranges are fictitious."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
import json
import unittest

from drivers.radio.mt6639 import Denied, Radio
from tools.radio_replay import replay

ROOT = Path(__file__).resolve().parents[1]


class RadioTests(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads((ROOT / "fixtures/radio/dual.json").read_bytes())
        self.config = self.doc["config"]
        self.radio = Radio(self.config)

    def activate(self, client="wifi"):
        ticket = self.radio.step("start", client=client)
        self.radio.step("ready", client=client, ticket=ticket)
        return ticket

    def denied(self, op, **args):
        before = self.radio.snapshot()
        with self.assertRaises(Denied):
            self.radio.step(op, **args)
        self.assertEqual(before, self.radio.snapshot())

    def race(self, *commands):
        barrier = Barrier(len(commands))

        def invoke(command):
            barrier.wait(timeout=5)
            try:
                return self.radio.step(**command)
            except Denied as err:
                return str(err)

        with ThreadPoolExecutor(max_workers=len(commands)) as workers:
            return list(workers.map(invoke, commands))

    def test_deterministic_dual_trace(self):
        result = replay(self.doc)
        self.assertEqual(replay(self.doc), result)
        self.assertEqual(result["rejected"], 4)
        self.assertFalse(result["device_verified"])
        self.assertEqual(result["trace"][-1]["phase"], "off")
        self.assertEqual(result["trace"][-2]["leases"], {"wifi": 1})
        self.doc["events"][1].pop("expect")
        with self.assertRaises(Denied):
            replay(self.doc)

    def test_unknown_or_foreign_platform(self):
        for key, value in (("kind", "capture"), ("board", "O81A"), ("build", "26C91"),
                           ("device", "violin"), ("schema_version", True)):
            with self.subTest(field=key), self.assertRaises(Denied):
                Radio(self.config | {key: value})
        self.denied("set_register")
        self.denied("start", client="wifi", forced=True)
        self.denied("ready", client="wifi", ticket=True)

    def test_unsupported_start_and_power_overlap(self):
        self.denied("start", client="bt")
        wifi, bt = self.activate(), self.activate("bt")
        self.denied("stop", client="wifi", ticket=wifi)
        self.denied("reset", client="wifi", ticket=wifi)
        self.denied("reset", client="bt", ticket=bt)
        self.denied("stop", client="bt", ticket=wifi)
        self.radio.step("stop", client="bt", ticket=bt)
        self.assertEqual(self.radio.snapshot()["shared_holds"], 1)

    def test_cold_start_concurrency_and_generation(self):
        wifi, duplicate, bt = self.race({"op": "start", "client": "wifi"},
                                        {"op": "start", "client": "wifi"}, {"op": "start", "client": "bt"})
        self.assertCountEqual([wifi, duplicate], [1, "start.busy"])
        self.assertIn(bt, ("start.busy", "bt.standalone_unproven"))
        self.radio.step("ready", client="wifi", ticket=1)
        new = self.radio.step("reset", client="wifi", ticket=1)
        self.denied("ready", client="wifi", ticket=1)
        self.radio.step("ready", client="wifi", ticket=new)
        self.denied("timeout", ticket=new)

    def test_dma_extent_and_provenance(self):
        for fields in ({"owner": "bt"}, {"lease": "reusable"}, {"bank": "Bank2"}, {"pa": 65535},
                       {"bus": 1048577}, {"bus": (1 << 32) - 4096}, {"pa": (1 << 64) - 8192},
                       {"size": 0}, {"size": True}, {"bus": -1}):
            bad = self.config["dma"]["payload"] | fields
            with self.subTest(fields=fields), self.assertRaises(Denied):
                Radio(self.config | {"dma": self.config["dma"] | {"payload": bad}})
        self.config["dma"].pop("emi")
        with self.assertRaises(Denied):
            Radio(self.config)

    def test_missing_proofs_never_inferred(self):
        for key in self.config["proofs"]:
            proof = [name for name in self.config["proofs"] if name != key]
            self.radio = Radio(self.config | {"proofs": proof})
            with self.subTest(missing=key), self.assertRaisesRegex(Denied, "evidence.missing"):
                wifi, bt = self.activate(), self.activate("bt")
                self.radio.step("arm", client="wifi", ticket=wifi)
                self.radio.step("arm", client="bt", ticket=bt)
                self.radio.step("quiesce")

    def test_dma_exclusivity_and_stale_completion(self):
        wifi = self.activate()
        request = {"client": "wifi", "ticket": wifi, "length": 1024, "published": True}
        for invalid in ({"published": False}, {"published": 1}, {"length": 0}, {"length": 8193}):
            self.denied("submit", **(request | invalid))
        transfer = self.radio.step("submit", **request)
        self.denied("complete", client="wifi", ticket=transfer, synchronized=False)
        self.denied("complete", client="bt", ticket=transfer, synchronized=True)
        self.denied("reset", client="wifi", ticket=wifi)
        self.denied("stop", client="wifi", ticket=wifi)
        self.denied("quiesce")
        self.radio.step("complete", client="wifi", ticket=transfer, synchronized=True)
        other = self.radio.step("submit", **request)
        self.denied("complete", client="wifi", ticket=transfer, synchronized=True)
        self.assertEqual(self.radio.snapshot()["dma"], other)

    def test_reset_submit_race_has_single_winner(self):
        wifi = self.activate()
        results = self.race({"op": "reset", "client": "wifi", "ticket": wifi},
                            {"op": "submit", "client": "wifi", "ticket": wifi, "length": 1, "published": True})
        self.assertIn(results, ([2, "stale.ticket"], ["dma.busy", 2]))
        state = self.radio.snapshot()
        self.assertNotEqual(state["starting"] is None, state["dma"] is None)

    def test_timeout_quarantines_inflight_dma(self):
        wifi = self.activate()
        tx = self.radio.step("submit", client="wifi", ticket=wifi, length=64, published=True)
        self.denied("timeout", ticket=wifi)
        self.radio.step("timeout", ticket=tx)
        self.assertEqual(self.radio.snapshot()["phase"], "quarantined")
        self.assertEqual(self.radio.snapshot()["dma"], tx)
        self.denied("complete", client="wifi", ticket=tx, synchronized=True)
        self.denied("reset", client="wifi", ticket=wifi)
        self.denied("stop", client="wifi", ticket=wifi)

    def test_wake_races_sleep_commit(self):
        wifi, bt = self.activate(), self.activate("bt")
        self.radio.step("arm", client="wifi", ticket=wifi)
        self.denied("quiesce")
        self.radio.step("arm", client="bt", ticket=bt)
        ticket = self.radio.step("quiesce")
        self.denied("sleep", ticket=ticket, idle=False, firmware_owns=True)
        self.denied("sleep", ticket=ticket, idle=True, firmware_owns=False)
        self.denied("wake", client="bt", ticket=bt)
        sleep, wake = self.race({"op": "sleep", "ticket": ticket, "idle": True, "firmware_owns": True},
                                {"op": "wake", "client": "bt", "ticket": ticket})
        self.assertIn(sleep, ("sleep.raced", None))
        self.assertIsNone(wake)
        self.assertEqual(self.radio.snapshot()["phase"], "waking")
        self.denied("resume", ticket=ticket, host_owns=True, links_ok=False)
        self.denied("resume", ticket=ticket, host_owns=False, links_ok=True)
        self.radio.step("resume", ticket=ticket, host_owns=True, links_ok=True)
        self.denied("quiesce")
        self.denied("wake", client="bt", ticket=ticket)

    def test_wifi_only_sleep_fault_retains_shared_power(self):
        wifi = self.activate()
        self.radio.step("arm", client="wifi", ticket=wifi)
        ticket = self.radio.step("quiesce")
        self.radio.step("sleep", ticket=ticket, idle=True, firmware_owns=True)
        self.denied("wake", client="bt", ticket=ticket)
        self.denied("start", client="bt")
        self.radio.step("fault")
        self.assertEqual(self.radio.snapshot()["shared_holds"], 1)
        self.denied("resume", ticket=ticket, host_owns=True, links_ok=True)


if __name__ == "__main__":
    unittest.main()
