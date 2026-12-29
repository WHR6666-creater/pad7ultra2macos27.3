"""Independent offline checks for O80 desktop cadence and cross-component joins."""
from copy import deepcopy
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

from tools import desk_replay as d
from tools import desk_replay_fixture as demo
from tools import desk_replay_scan as scan
from tools import desk_replay_input as stream
from tools import input_demo, input_raw, input_replay


def fixture(name="synthetic"):
    return d.parse_json((d.FIX / (name+".json")).read_bytes())


def train(hz):
    return [[i+1, round(i*1e9/hz), i+1] for i in range(hz+1)]


class TimingTests(unittest.TestCase):
    def test_supported_modes_and_minimum_window(self):
        for hz in (60,90,120):
            rows = train(hz)
            result = scan.cadence(rows, hz)
            self.assertTrue(result["cadence_match"])
            self.assertEqual(result["rate_millihz"], hz*1000)
            self.assertEqual(result["samples"], hz+1)
            self.assertFalse(scan.cadence(rows[:-1],hz)["cadence_match"])
            self.assertFalse(scan.cadence(rows,0)["cadence_match"])
            self.assertIsNone(scan.cadence(rows[:1],hz)["rate_millihz"])

    def test_distinct_repeat_duplicate_and_missing_serial(self):
        rows = train(60)
        rows[3][2] = rows[2][2]
        rows.insert(15, rows[15][:])
        del rows[40]
        result = scan.cadence(rows,60)
        self.assertEqual((result["repeated_frames"],result["duplicates"],result["missing"]), (1,1,1))
        self.assertEqual(result["rate_millihz"],59000)
        self.assertEqual(result["off_period"],1)
        self.assertFalse(result["cadence_match"])

    def test_forbid_backwards_and_non_identical_duplicate(self):
        cases = ([[1,3,1],[1,4,1]], [[1,3,1],[1,3,2]], [[1,3,1],[2,3,2]],
                 [[3,3,1],[2,4,2]], [[1,3,2],[2,4,1]], [[1,3,1],[2,4,0]],
                 [[1,3,0],[2,4,1]], [[1,3,1],[2,2,1]])
        for case in cases:
            with self.subTest(case=case), self.assertRaisesRegex(ValueError,"order"):
                scan.cadence(case)

    def test_overflow_bounds_and_zero_duration(self):
        self.assertEqual(scan.cadence([[0,0,0],[scan.MAX32,scan.DAY,0]])["missing"], scan.MAX32-1)
        self.assertEqual(scan.cadence([[1,scan.MAX64-1,1],[2,scan.MAX64,2]])["rate_millihz"],10**12)
        self.assertIsNone(scan.cadence([[1,2,3]]*20)["rate_millihz"])
        for rows in ([], [[0,-1,0]], [[0,0,False]], [[1,2.0,1]], [[1,0,1],[2,scan.DAY+1,2]],
                     [[scan.MAX32+1,1,1]], [[0,scan.MAX64+1,0]], [[1,1,1]]*8193):
            with self.assertRaises(ValueError):
                scan.cadence(rows)
        for value in (59, True, 120.0, None, "120"):
            with self.assertRaisesRegex(ValueError,"mode"):
                scan.cadence([[1,1,1]], value)

    def test_mean_alone_cannot_hide_jitter(self):
        rows = train(120)
        rows[42][1] += 2_000_000
        result = scan.cadence(rows,120)
        self.assertEqual(result["rate_millihz"],120000)
        self.assertEqual(result["off_period"],2)
        self.assertFalse(result["cadence_match"])

    def test_timing_error_boundary(self):
        for delta, expected in ((-20000001,False), (-20000000,True), (20000000,True),
                                (20000001,False), (0,True)):
            rows = [[i, (1_000_000_000+delta)*i//60, 0] for i in range(61)]
            self.assertEqual(scan.cadence(rows,60)["cadence_match"], expected)
        for dt, outliers in ((15000000,0), (14999999,1), (18333333,0), (18333334,1)):
            self.assertEqual(scan.cadence([[1,0,1],[2,dt,2]],60)["off_period"],outliers)

    def test_seeded_count_oracle(self):
        rng = random.Random(17997)
        for _ in range(250):
            hz = rng.choice((60,90,120))
            raw = train(hz)
            misses = set(rng.sample(range(1,hz),rng.randrange(6)))
            duplicates = set(rng.sample(range(hz),rng.randrange(6))) - misses
            for i in range(len(raw)):
                raw[i][2] = i//3 + 1
            seen = [row for i,row in enumerate(raw) if i not in misses]
            full = [row for i,row in enumerate(raw) if i not in misses
                    for _ in range(1+int(i in duplicates))]
            out = scan.cadence(full,hz)
            self.assertEqual(out["duplicates"],len(duplicates))
            self.assertEqual(out["missing"],len(misses))
            self.assertEqual(out["rate_millihz"],1000*(len(seen)-1))
            self.assertEqual(out["repeated_frames"],sum(a[2] == b[2] and b[0] == a[0]+1
                                                       for a,b in zip(seen,seen[1:])))
            self.assertEqual(out["cadence_match"],not (duplicates or misses))


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.doc = fixture()
        self.cap = self.doc["capture"]
        self.parts = self.cap["epochs"]
        self.first, self.second, self.third, self.wake, self.last = self.parts

    def run_doc(self):
        return d.review(self.doc)

    def reject(self, row, updates, why):
        saved = dict(row)
        try:
            row.update(updates)
            with self.assertRaisesRegex(ValueError, why+"$"):
                self.run_doc()
        finally:
            row.clear()
            row.update(saved)

    def check_blocked(self, result):
        self.assertEqual(result["status"], "blocked")
        self.assertFalse(result["device_verified"])
        self.assertFalse(result["map_authorized"])
        self.assertFalse(result["darwin_hid_live"])
        self.assertEqual(result["verified"], dict.fromkeys(d.GATES))

    def test_fixtures_regenerate_and_blank_is_unknown(self):
        self.assertEqual(demo.samples(), {"blank":fixture("blank"), "synthetic":self.doc})
        result = d.review(fixture("blank"))
        self.check_blocked(result)
        self.assertIsNone(result["handoff"])
        self.assertEqual(result["epochs"],[])
        for label in d.GATES.values():
            self.assertIn("| "+label+" | 未知 |", d.render(result))

    def test_five_epochs_nominal_results(self):
        original = deepcopy(self.doc)
        result = self.run_doc()
        self.assertEqual(self.doc,original)
        self.check_blocked(result)
        self.assertTrue(result["record_valid"])
        self.assertEqual(result["handoff"]["page_sizes"], [4096,16384])
        self.assertIn("全部为合成数据",d.render(result))
        rows = result["epochs"]
        self.assertEqual([r["input"]["rotation"] for r in rows],[0,0,90,270,180])
        self.assertEqual([r["display"]["trace_supports_120_unique"] for r in rows],
                         [False,False,True,False,False])
        self.assertEqual([r["display"]["presentation_millihz"] for r in rows],
                         [60000,119000,120000,60000,None])
        self.assertEqual([r["input"]["clean_at_boundary"] for r in rows],[True]*5)

    def test_measure_60_not_120_on_p3(self):
        entry = self.run_doc()["epochs"][0]
        panel = entry["display"]
        self.assertEqual(panel["variant"],"p3")
        self.assertEqual(panel["scan"]["rate_millihz"],60000)
        self.assertEqual(panel["te"]["rate_millihz"],120000)
        self.assertEqual(entry["input"]["touch_reports"]["rate_millihz"],120000)
        self.assertTrue(panel["physical_timing_match"])
        self.assertTrue(panel["te_timing_match"])
        self.assertFalse(panel["complete_gpu_correlations"])
        self.assertFalse(panel["trace_supports_120_unique"])

    def test_other_skus_and_panel_revisions(self):
        for k,v in (("board","O81A"), ("ram_sku_gb",12.0), ("storage_sku_gb",256),
                    ("ProductBuildVersion","26C5035r"), ("arch","arm64e")):
            self.reject(self.doc["target"], {k:v}, "contract")
        self.reject(self.cap,{"sensor":"NT36536"},"sensor")
        self.reject(self.cap,{"panel_build_id":0xFF},"panel_id")
        self.reject(self.cap,{"panel_build_id":True},"panel_id")
        self.reject(self.cap,{"panel_build_id":None},"epochs")
        for ident,variant in ((0,"p1"),(0x40,"p2"),(0x80,"p3")):
            self.cap["panel_build_id"] = ident
            entry = self.run_doc()["epochs"][0]["display"]
            self.assertEqual(entry["variant"],variant)
            self.assertEqual(entry["te_timing_match"],variant=="p3")

    def test_gop_and_boot_order_and_memory(self):
        mode = self.cap["handoff"]["gop"]["mode"]
        self.reject(mode,{"format":0},"landscape_gop")
        self.reject(mode,{"size":mode["size"]-1},"buffer_too_small")
        self.reject(mode,{"rotation":90},"first_epoch")
        boot = self.cap["boot"]
        self.reject(boot,{"windowserver_ready_ns":None},"desktop_missing")
        self.reject(boot,{"exit_boot_services_ns":boot["gop_visible_ns"]},"boot_order")
        self.reject(boot,{"windowserver_ready_ns":5000000},"boot_order")
        self.reject(self.cap["handoff"]["memory"],{"capture_id":"sim-999"},"memory_identity")
        self.reject(self.cap["handoff"]["memory"],{"installed_bytes":8<<30},"memory_sku")
        self.reject(self.cap["handoff"]["memory"]["windows"][0],{"end":"0x21000001"},
                    "inconsistent_ownership")
        self.reject(self.cap["handoff"]["gop"],{"firmware":"stale"},"firmware")

    def test_gop_only_no_visible_desktop_or_mapping_claim(self):
        self.cap["boot"].update(gop_visible_ns=None,windowserver_ready_ns=None)
        self.cap["handoff"]["memory"] = None
        self.cap.update(epochs=[],panel_build_id=None)
        report = self.run_doc()
        self.check_blocked(report)
        boot = report["handoff"]
        self.assertFalse(boot["gop_visibility_recorded"])
        self.assertFalse(boot["windowserver_recorded"])
        self.assertEqual(boot["memory_crosscheck"],"not_provided")

    def test_missed_frame_vs_missing_capture(self):
        missed, high, wake, gap = [r["display"] for r in self.run_doc()["epochs"][1:]]
        self.assertEqual(missed["skipped_presentations"],1)
        self.assertEqual(missed["scan"]["repeated_frames"],1)
        self.assertEqual(missed["scan"]["missing"],0)
        self.assertTrue(high["complete_gpu_correlations"])
        self.assertTrue(wake["physical_timing_match"])
        self.assertEqual(wake["scan"]["repeated_frames"],60)
        self.assertEqual(wake["skipped_presentations"],0)
        self.assertEqual(gap["scan"]["missing"],1)
        self.assertEqual(gap["scan"]["duplicates"],1)
        self.assertIsNone(gap["skipped_presentations"])
        self.assertEqual(gap["unresolved_between_scans"],1)
        self.assertIsNone(gap["presentation_millihz"])

    def test_missing_untagged_or_duplicated_scan_sources(self):
        for source in ("te","software_clock","touch","unobserved"):
            self.reject(self.third,{"scan_source":source},"scan_source")
        saved = self.third["scans"]
        self.third.update(scans=[],scan_source="unobserved")
        result = self.run_doc()["epochs"][2]["display"]
        self.assertIsNone(result["physical_timing_match"])
        self.assertFalse(result["trace_supports_120_unique"])
        self.third.update(scans=[[n,t,0] for n,t,_ in saved],scan_source="hardware_vsync")
        result = self.run_doc()["epochs"][2]["display"]
        self.assertTrue(result["physical_timing_match"])
        self.assertIsNone(result["unique_each_scan"])
        self.assertFalse(result["trace_supports_120_unique"])
        self.third.update(scans=saved, te=[[n,t] for n,t,_ in saved])
        result = self.run_doc()["epochs"][2]["display"]
        self.assertTrue(result["identical_timestamps"])
        self.assertFalse(result["trace_supports_120_unique"])

    def test_conflicting_te_does_not_prove_full_refresh(self):
        self.third["te"] = self.third["te"][::2]
        result = self.run_doc()["epochs"][2]["display"]
        self.assertTrue(result["physical_timing_match"])
        self.assertFalse(result["te_timing_match"])
        self.assertFalse(result["trace_supports_120_unique"])

    def test_gpu_completion_and_submission_are_checked_separately(self):
        presents = deepcopy(self.third["presents"])
        presents[0][4] = self.third["scans"][0][1] + 1
        self.reject(self.third,{"presents":presents},"scan_before_completion")
        self.reject(self.third,{"compositor":"software"},"gpu_job")
        presents[0][4] = None
        self.third["presents"] = presents
        row = self.run_doc()["epochs"][2]["display"]
        self.assertFalse(row["complete_gpu_correlations"])
        self.assertTrue(row["trace_supports_120_unique"])
        self.assertEqual(row["matched_gpu_completions"],120)
        presents[1][2] = presents[0][2]
        with self.assertRaisesRegex(ValueError,"gpu_job"):
            self.run_doc()

    def test_scan_before_submit_and_untagged_gaps_rejected(self):
        frames = deepcopy(self.first["scans"])
        frames[0][1] = self.first["begin_ns"]
        self.reject(self.first,{"scans":frames},"scan_before_submit")
        frames[0][1] = self.first["begin_ns"]-1
        self.reject(self.first,{"scans":frames},"epoch_bounds")
        frames = deepcopy(self.first["scans"])
        frames[0][2] = 0
        self.reject(self.first,{"scans":frames},"order")
        self.reject(self.first,{"presents":self.first["presents"][:-1]},"scan_before_submit")

    def test_epoch_order_reentry_and_rotation(self):
        self.reject(self.second,{"transition":"rotate"},"epoch_transition")
        self.reject(self.wake,{"suspension_ns":None},"suspend_order")
        self.reject(self.wake,{"suspension_ns":[self.wake["begin_ns"],self.wake["begin_ns"]]},"suspend_order")
        self.reject(self.third,{"begin_ns":self.second["end_ns"]},"overlap")
        self.reject(self.third,{"touch_rotation":0},"touch_rotation")
        self.reject(self.third,{"desktop_px":[1600,1068]},"desktop_scale")
        self.reject(self.third,{"desktop_px":[0,0]},"desktop_scale")
        self.reject(self.third,{"capture_id":"sim-002"},"epoch_identity")
        self.reject(self.first,{"epoch":True},"epoch_identity")
        self.reject(self.first,{"mode_hz":120.0},"panel_mode")

    def test_logical_coordinates_and_latency_are_independent(self):
        rows = self.run_doc()["epochs"]
        self.assertEqual([r["application"]["max_axis_error_px"] for r in rows],[0,0,1,0,0])
        self.assertEqual(rows[2]["application"]["delta_x_px"]["median"],-1)
        self.assertEqual(rows[2]["application"]["delta_y_px"]["median"],0)
        self.assertEqual(rows[1]["application"]["referenced_not_scanned"],1)
        self.assertEqual(rows[1]["application"]["input_to_first_linked_scan_ns"]["n"],3)
        self.assertEqual(rows[1]["application"]["input_to_receipt_ns"]["median"],1000000)
        self.assertEqual(rows[2]["input"]["desktop_px"],[1068,1600])
        self.assertEqual(rows[2]["input"]["physical_px"],[2136,3200])
        self.assertEqual(rows[2]["input"]["max_hid_roundtrip_px"],0)

    def test_all_corners_and_absolute_hid_coordinates(self):
        native = [(0,0),(3199,0),(3199,2135),(0,2135)]
        cells = [(0,0),(0,75),(50,75),(50,0)]
        for turn in range(4):
            width,height = (2136,3200) if turn%2 else (3200,2136)
            corners = [(0,0),(width-1,0),(width-1,height-1),(0,height-1)]
            for idx,(row,col) in enumerate(cells):
                tr = input_replay.Tracker(input_replay.Tuning(90*turn,100,1,36,180))
                pt = tr.frame(1,[[row,col,100]])["events"][0]
                xy,loss = stream.project_contact(pt,(width,height),(width//2,height//2))
                expected = corners[(idx+turn)%4]
                self.assertEqual((pt["x"],pt["y"]),expected)
                self.assertEqual(xy,[x//2 for x in expected])
                self.assertEqual(loss,0)
                if not turn:
                    self.assertEqual(expected,native[idx])

    def test_raw_profiles_yield_same_normalized_motion(self):
        results = []
        for source in (input_raw.LINUX,input_raw.WOA):
            capture = input_demo.demo(source)
            calibrated = input_raw.baseline_of([input_raw.decode_b64(x["data_b64"],source)[2]
                                                for x in capture["quiet"]])
            records = []
            for idx,frame in enumerate(capture["frames"]):
                _,_,matrix = input_raw.decode_b64(frame["data_b64"],source)
                records.append([frame["sequence"],self.first["begin_ns"]+idx*10000000,
                                input_raw.residuals(matrix,calibrated,True)])
            self.first.update(touch=records,receipts=[],cover=[])
            result = self.run_doc()["epochs"][0]["input"]
            self.assertEqual(result["phases"]["touch_down"],2)
            self.assertEqual(result["phases"]["touch_up"],2)
            self.assertGreater(result["logical_events"],4)
            results.append(result)
        self.assertEqual(results[0],results[1])

    def test_duplicate_and_missing_touch_samples(self):
        inputs = self.run_doc()["epochs"][3]["input"]
        self.assertEqual(inputs["touch_reports"]["duplicates"],1)
        self.assertEqual(inputs["touch_reports"]["missing"],1)
        self.assertEqual(inputs["forced_releases"]["touch_gap"],1)
        self.assertEqual(inputs["forced_releases"]["touch_boundary"],1)
        rows = deepcopy(self.first["touch"])
        rows.insert(2,[rows[1][0],rows[1][1],[]])
        self.reject(self.first,{"touch":rows},"duplicate_payload")
        rows = deepcopy(self.first["touch"])
        rows[1][2] = [[51,0,150]]
        self.reject(self.first,{"touch":rows},"invalid_uint")

    def test_disconnect_requires_fresh_link_and_flushes(self):
        entry = self.run_doc()["epochs"]
        self.assertEqual(entry[0]["input"]["ignored_while_unlinked"],1)
        self.assertEqual(entry[0]["input"]["connections"],2)
        self.assertEqual(entry[0]["input"]["phases"]["key_down"],3)
        self.assertEqual(entry[0]["input"]["forced_releases"]["cover_link_loss"],1)
        self.assertEqual(entry[0]["input"]["forced_releases"]["cover_boundary"],1)
        self.assertEqual(entry[3]["input"]["ignored_while_unlinked"],3)
        self.assertEqual(entry[3]["input"]["connections"],1)
        self.assertEqual(entry[3]["application"]["sources"]["cover"],2)
        self.reject(self.first["receipts"][2],{"seq":4},"missing_or_reused_event")
        self.reject(self.first["receipts"][1],{"received_ns":self.first["cover"][2][1]},"late_after_reset")
        self.reject(self.wake["receipts"][0],{"received_ns":self.wake["touch"][2][1]},"late_after_reset")

    def test_cover_duplicate_truncation_and_sequence_loss(self):
        rows = deepcopy(self.first["cover"])
        rows[0][3] = "00"*67
        self.reject(self.first,{"cover":rows},"cover_payload")
        rows[0][3] = "00"*68
        self.reject(self.first,{"cover":rows},"malformed_cover")
        rows = deepcopy(self.first["cover"])
        rows[1][0] = 3
        for row in rows[2:]:
            row[0] += 1
        self.first.update(cover=rows,receipts=[])
        stats = self.run_doc()["epochs"][0]["input"]
        self.assertEqual(stats["cover_reports"]["missing"],1)
        self.assertEqual(stats["forced_releases"]["cover_gap"],1)

    def test_stale_receipt_and_reuse(self):
        ack = self.third["receipts"][0]
        for change,why in (({"epoch":2},"stale_receipt"),({"capture_id":"sim-991"},"stale_receipt"),
                           ({"phase":"up"},"receipt_identity"),({"contact_id":True},"receipt_identity"),
                           ({"seq":1},"missing_or_reused_event"),({"point":[1068,0]},"point_bounds"),
                           ({"received_ns":self.third["begin_ns"]},"receipt_time"),
                           ({"present_id":1},"receipt_after_submit"),
                           ({"key_text":"bad"},"receipt_fields")):
            self.reject(ack,change,why)
        self.reject(self.third,{"receipts":[ack,ack]},"missing_or_reused_event")
        self.reject(self.third["receipts"][1],{"point":[0,0]},"unexpected_point")

    def test_app_without_receipts_is_unknown(self):
        self.first["receipts"] = []
        app = self.run_doc()["epochs"][0]["application"]
        self.assertEqual(app["receipts"],0)
        self.assertIsNone(app["input_to_receipt_ns"])
        self.assertIsNone(app["input_to_first_linked_scan_ns"])
        self.assertIsNone(app["max_axis_error_px"])

    def activate_redacted(self):
        self.doc["kind"] = "observation"
        self.cap.update(capture_id="obs-801",at_utc="2026-01-01T00:00:00Z",
                        firmware_sha256="ab"*32,log_sha256="cd"*32,cover_format="wn8030-redacted-test-v1")
        self.cap["handoff"]["memory"] = None
        self.cap["handoff"]["gop"].update(capture_id="obs-801",kind="capture",firmware="ab"*32)
        self.cap["epochs"] = [self.first]
        seg = self.first
        seg["capture_id"] = "obs-801"
        seg["cover"] = [[i+1,seg["begin_ns"]+10+i,action,None]
                        for i,action in enumerate(("link_open","test_down","test_up","disconnect"))]
        seg["receipts"] = []
        self.rebind(seg)

    def rebind(self,seg):
        seg["series_sha256"] = {k:d.series_digest(seg,k) for k in
                                ("scans","te","touch","cover","receipts","presents")}

    def test_observation_requires_matching_sources_and_remains_blocked(self):
        self.activate_redacted()
        result = self.run_doc()
        self.check_blocked(result)
        self.assertEqual(result["blocked"],["manual_review"])
        self.assertEqual(result["epochs"][0]["input"]["phases"]["key_down"],1)
        self.reject(self.cap,{"firmware_sha256":"ab"},"provenance")
        self.reject(self.cap,{"log_sha256":"ab"*32},"provenance")
        self.reject(self.cap,{"at_utc":"2026-02-30T00:00:00Z"},"utc")
        self.reject(self.first,{"touch":self.first["touch"][1:]},"series_digest")
        self.reject(self.first,{"te":[]},"series_digest")
        self.reject(self.first,{"series_sha256":{}},"series_manifest")

    def test_observation_rejects_raw_keys_and_missing_link(self):
        self.activate_redacted()
        self.first["cover"] = [[1,self.first["begin_ns"]+1,"rx_open",demo.packet(demo.LINK,demo.KEY)]]
        self.rebind(self.first)
        with self.assertRaisesRegex(ValueError,"redacted_cover"):
            self.run_doc()
        self.first["cover"] = [[1,self.first["begin_ns"]+1,"test_down",None]]
        self.rebind(self.first)
        with self.assertRaisesRegex(ValueError,"unlinked_test_button"):
            self.run_doc()

    def test_bad_cli_input_invalidates_reports(self):
        build = d.ROOT/"build/desk-replay"
        build.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=build) as tmp:
            folder = Path(tmp)
            path = folder/"example.json"
            path.write_bytes((d.FIX/"synthetic.json").read_bytes())
            cmd = [sys.executable,"-B",str(d.ROOT/"tools/desk_replay.py"),
                   "--input",str(path),"--out",str(folder)]
            result = subprocess.run(cmd,capture_output=True,check=True)
            self.assertIn(b"device_verified False",result.stdout)
            md,js = folder/"summary.md",folder/"summary.json"
            snapshot = md.read_bytes(),js.read_bytes()
            d.run_file(path,folder)
            self.assertEqual(snapshot,(md.read_bytes(),js.read_bytes()))
            path.write_bytes(b'{"secret":"do-not-echo","secret":1}')
            failed = subprocess.run(cmd,capture_output=True)
            self.assertEqual(failed.returncode,2)
            record = json.loads(js.read_bytes())
            self.check_blocked(record)
            self.assertFalse(record["record_valid"])
            self.assertEqual(record["blocked"],["json.duplicate"])
            self.assertNotIn("epochs",record)
            self.assertNotIn(b"do-not-echo",md.read_bytes()+js.read_bytes()+failed.stdout+failed.stderr)
            for blob in (b'{"x":NaN}', b"\xff", b" "*2097153):
                path.write_bytes(blob)
                self.assertFalse(d.run_file(path,folder)["record_valid"])


if __name__ == "__main__":
    unittest.main()
