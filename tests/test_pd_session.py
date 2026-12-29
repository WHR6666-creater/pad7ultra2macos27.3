"""Session audit tests use pre-existing, normalized synthetic SOP records only."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tools import pd_session as p


def sample(name="synthetic"):
    return p.parse_json(p.read_bytes(p.FIX/(name+".json")))


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.doc=sample()
        self.cap=self.doc["capture"]
        self.events=self.cap["events"]
        self.exchanges=[e for e in self.events if e["op"]=="exchange"]
        self.status=[e for e in self.events if e["op"]=="status"]
        self.meters=[e for e in self.events if e["op"]=="meter"]

    def assert_unverified(self,d):
        self.assertFalse(d["device_verified"])
        self.assertEqual(d["status"],"blocked")
        self.assertEqual(d["hardware_commands"],0)
        for key in ("verified_protocol","verified_5v_contract","verified_65w_pd",
                    "verified_65w_pps","measured_input_mw","measured_battery_mw"):
            self.assertIsNone(d[key])

    def reject(self,row,changes,reason=""):
        old=dict(row)
        try:
            row.update(changes)
            with self.assertRaisesRegex(ValueError,reason):
                p.review(self.doc)
        finally:
            row.clear()
            row.update(old)

    def renumber(self):
        for index,event in enumerate(self.events,1):
            event["sequence"]=index

    def test_template_static_only_and_12v_not_5a(self):
        out=p.review(sample("blank"))
        self.assert_unverified(out)
        self.assertEqual((out["timeline"],out["contracts"]),([],[]))
        ref=out["static"]
        self.assertEqual((ref["mv"],ref["ma"],ref["source_ma"]),(5000,2000,3000))
        self.assertIsNone(ref["active_contract_mw"])
        self.assertIsNone(ref["measured_input_mw"])
        self.assertFalse(ref["twelve_volt_five_amp_in_reference"])
        self.assertEqual((ref["fixed_12v_max_ma"],ref["pps_12v_max_ma"]),(3000,3250))

    def test_same_session_six_exchanges(self):
        before=deepcopy(self.doc)
        result=p.review(self.doc)
        self.assertEqual(self.doc,before)
        self.assert_unverified(result)
        rows=result["contracts"]
        self.assertEqual(len(result["timeline"]),30)
        self.assertEqual([w["nominal_mw"] for w in rows],[10000,65000,65000,60000,36000,10000])
        self.assertEqual([w["protocol"] for w in rows],["pd_fixed","pd_fixed","pps","pps","pps","pd_fixed"])
        self.assertEqual([w["change"] for w in rows],
                         ["first_or_recovered","higher","same_watts","lower","lower","first_or_recovered"])
        self.assertEqual(result["lower_contracts"],2)
        self.assertEqual(result["final_phase"],"offline")
        self.assertTrue(result["terminal_record"])
        self.assertEqual(rows[2]["duplicates"],1)
        self.assertIn("仅用于对照",p.render(result))

    def test_meter_time_weighting_and_gaps(self):
        row=p.review(self.doc)["contracts"][0]
        self.assertEqual(row["meter_duration_ms"],300)
        self.assertEqual(row["longest_adjacent_meter_ms"],180)
        self.assertEqual(row["mean_usb_w"],5.8)
        self.assertEqual(row["mean_battery_charge_w"],1.8)
        self.assertEqual(row["mean_battery_discharge_w"],0.2)
        self.assertEqual(row["net_battery_uj"],480000)
        self.assertEqual(row["unmetered_ns"],197000000)
        self.assertTrue(row["positive_net_charge"])
        self.meters[1]["begin_ns"]=self.meters[0]["end_ns"]
        row=p.review(self.doc)["contracts"][0]
        self.assertEqual(row["longest_adjacent_meter_ms"],320)

    def test_raw_objects_unchanged_from_saved_synthetic_records(self):
        saved={c["id"]:c for c in p.parse_json(p.read_bytes(p.sop.SOURCE))["cases"]}
        for row,n in zip(self.exchanges,(100,106,117,116,112,100)):
            ref=saved[f"sim-{n}"]
            left=p.sop.from_hex(row["sop_hex"],5000,True,row["pdp_mw"])
            right=p.sop.from_hex(ref["trace_hex"],5000,True,ref["pdp_mw"])
            for key in ("protocol","source_words","request_word","position","mv","ma","nominal_mw"):
                self.assertEqual(left[key],right[key])
        self.assertEqual([p.role_ids(bytes.fromhex(e["sop_hex"]))[2:4] for e in self.exchanges],
                         [(7,2),(2,3),(5,4),(0,5),(3,6),(7,2)])

    def test_unrelated_adapter_firmware_or_revision(self):
        self.reject(self.doc,{"model":"HW-200500C00"},"identity")
        self.reject(self.doc,{"port":"USB-A"},"identity")
        self.reject(self.doc,{"protection_policy":"changed"},"identity")
        self.reject(self.doc,{"clock":"wall"},"identity")
        self.reject(self.doc,{"kind":"template"},"kind")
        self.reject(self.doc["target"],{"ProductBuildVersion":"26C5035r"},"identity")
        self.reject(self.doc["target"],{"board":"O81A"},"identity")
        self.reject(self.doc["target"],{"storage_sku_gb":512.0},"identity")
        self.reject(self.cap,{"log_sha256":"ab"*32},"synthetic_metadata")

    def test_unknown_cable_and_marker_fail_closed(self):
        for val in (0,True,3250,4999):
            self.reject(self.events[0],{"cable_ma":val},"cable")
        self.reject(self.events[0],{"marker_5a":1},"cable")
        self.reject(self.events[0],{"marker_5a":False},"marker")
        self.reject(self.events[0],{"marker_5a":False,"cable_ma":3000})
        self.reject(self.events[0],{"marker_5a":True,"cable_ma":3000},"cable")
        self.reject(self.exchanges[1],{"pdp_mw":64000},"pdp")
        self.reject(self.exchanges[2],{"pdp_mw":60000},"pps_offer")

    def test_attach_only_proves_no_pd_contract(self):
        self.cap["events"]=[self.events[0],{**self.events[-1],"sequence":2}]
        result=p.review(self.doc)
        self.assert_unverified(result)
        self.assertEqual(result["contracts"],[])
        self.assertEqual(result["observed_protocol_labels"],[])

    def test_status_without_handshake_is_invalid(self):
        self.events.pop(1)
        self.renumber()
        with self.assertRaisesRegex(ValueError,"no_contract"):
            p.review(self.doc)

    def test_all_four_stages_in_order(self):
        first=self.exchanges[0]
        for field,value in (("request_ns",first["begin_ns"]),("accept_ns",first["request_ns"]),
                            ("end_ns",first["accept_ns"]),("accept_ns",True),("request_ns",None)):
            self.reject(first,{field:value})
        for lost in (2,4,8,16):
            self.reject(first,{"sop_hex":first["sop_hex"][:-lost]},"pd.")
        self.reject(first,{"sop_hex":""},"pd.hex")

    def test_data_role_must_be_complementary(self):
        first=self.exchanges[0]
        raw=bytearray.fromhex(first["sop_hex"])
        raw[2]^=0x20
        self.reject(first,{"sop_hex":raw.hex()},"data_roles")
        self.reject(first,{"sop_hex":"00"*385},"pd.hex")

    def test_source_or_sink_message_number_cannot_restart(self):
        second=self.exchanges[1]
        independent=next(c for c in p.parse_json(p.read_bytes(p.sop.SOURCE))["cases"] if c["id"]=="sim-106")
        self.reject(second,{"sop_hex":independent["trace_hex"]},"message_continuity")
        # Only the saved request ID changes. Its request object is untouched.
        data=bytearray.fromhex(second["sop_hex"])
        request=data[0]+1
        data[request+3]^=0x02
        self.reject(second,{"sop_hex":data.hex()},"message_continuity")

    def test_no_binding_between_two_equal_nominal_watts(self):
        fixed,pps=self.status[1:3]
        self.reject(pps,{"protocol":"pd_fixed"},"status_conflict")
        self.reject(fixed,{"protocol":"pps"},"status_conflict")
        self.reject(pps,{"exchange_sha256":fixed["exchange_sha256"]},"stale_measurement")
        self.reject(self.meters[4],{"exchange_sha256":fixed["exchange_sha256"]},"stale_measurement")
        self.reject(self.meters[4],{"generation":2},"stale_measurement")
        self.reject(self.status[4],{"ma":5000},"status_conflict")
        self.reject(self.status[4],{"ma":3000.0},"status_conflict")

    def test_identical_packet_hash_after_reset_still_requires_new_generation(self):
        self.assertEqual(self.status[0]["exchange_sha256"],self.status[-1]["exchange_sha256"])
        self.reject(self.status[-1],{"generation":1},"stale_measurement")
        self.reject(self.meters[-1],{"generation":1},"stale_measurement")

    def test_capture_and_event_sequence_integrity(self):
        self.reject(self.meters[0],{"capture_id":"sim-999"},"identity_or_end")
        self.reject(self.meters[0],{"stream":701.0},"identity_or_end")
        self.reject(self.meters[0],{"sequence":3},"identity_or_end")
        self.reject(self.meters[0],{"sequence":5},"identity_or_end")
        self.reject(self.events[0],{"sequence":True},"identity_or_end")
        self.reject(self.events[-1],{"serial_number":"private"},"event_fields")
        self.reject(self.exchanges[0],{"generation":True},"generation")
        self.reject(self.exchanges[1],{"generation":1},"generation")

    def test_meter_needs_fresh_status_after_renegotiation(self):
        self.events.remove(self.status[1])
        self.renumber()
        with self.assertRaisesRegex(ValueError,"missing_status"):
            p.review(self.doc)

    def test_no_samples_no_invented_energy(self):
        self.cap["events"]=self.events[:2]
        result=p.review(self.doc)
        self.assert_unverified(result)
        self.assertFalse(result["terminal_record"])
        self.assertIn("no_terminal_record",result["blocked"])
        self.assertIn("missing_status_or_meter",result["blocked"])
        rec=result["contracts"][0]
        self.assertEqual(rec["close_reason"],"end_of_record")
        self.assertIsNone(rec["mean_usb_w"])
        self.assertIsNone(rec["controller_status_ns"])
        self.assertIsNone(rec["positive_net_charge"])

    def test_reject_mixed_windows_and_meter_inconsistency(self):
        b=self.meters[1]
        self.reject(b,{"begin_ns":self.meters[0]["end_ns"]-1},"time_overlap")
        self.reject(b,{"end_ns":b["end_ns"]+1},"meter_duration")
        self.reject(b,{"end_ns":b["begin_ns"]},"meter_duration")
        self.reject(b,{"battery_mW":7001},"meter_power")
        self.reject(b,{"usb_input_mW":10001},"meter_power")
        self.reject(b,{"battery_mW":True},"meter_power")
        self.reject(b,{"battery_direction":"discharge"},"meter_context")
        self.reject(b,{"charge_permille":1001},"meter_context")
        self.reject(b,{"battery_temp_mC":-273151},"meter_context")
        self.reject(self.exchanges[1],{"begin_ns":b["end_ns"]-1},"time_overlap")
        self.reject(self.meters[6],{"usb_input_mW":65000},"meter_power")

    def test_missing_input_and_net_discharge_do_not_prove_charging(self):
        self.meters[1].update(battery_mW=0,battery_direction="idle",usb_input_mW=0)
        result=p.review(self.doc)
        self.assert_unverified(result)
        self.assertFalse(result["contracts"][0]["positive_net_charge"])
        self.assertFalse(result["contracts"][0]["all_intervals_have_input"])

    def test_protection_latches_across_reset_and_clears_only_on_release(self):
        result=p.review(self.doc)
        rows={r["op"]:r for r in result["timeline"]}
        for name in ("protection","reset"):
            self.assertTrue(rows[name]["protection_latched"])
            self.assertEqual(rows[name]["phase"],"inhibited")
        self.assertFalse(rows["released"]["protection_latched"])
        for name in ("protection","reset","released","expired","detach"):
            self.assertFalse(rows[name]["meter_valid"])
            self.assertIsNone(rows[name]["active_nominal_mw"])
        self.events.remove(next(e for e in self.events if e["op"]=="released"))
        self.renumber()
        with self.assertRaisesRegex(ValueError,"inhibited"):
            p.review(self.doc)

    def test_reset_is_only_precedent_for_restarted_message_ids(self):
        reset=next(e for e in self.events if e["op"]=="reset")
        self.reject(reset,{"op":"expired"},"message_continuity")
        self.reject(self.events[-2],{"op":"released"},"unexpected_release")
        self.reject(self.events[-2],{"op":"role_lost"},"identity_or_end")

    def test_role_lost_stops_and_clears_old_contract(self):
        self.events[-2]["op"]="role_lost"
        self.events.pop()
        result=p.review(self.doc)
        self.assertTrue(result["terminal_record"])
        self.assertEqual(result["contracts"][-1]["close_reason"],"role_lost")
        self.assertIsNone(result["timeline"][-1]["active_nominal_mw"])
        self.assertFalse(result["timeline"][-1]["meter_valid"])

    def test_complete_redacted_shape_is_still_not_hardware(self):
        self.doc["kind"]="observation"
        self.cap.update(capture_id="obs-701",at_utc="2026-01-01T00:00:00Z",log_sha256="ab"*32,
                        firmware_sha256="cd"*32)
        for event in self.events:
            event["capture_id"]="obs-701"
        out=p.review(self.doc)
        self.assert_unverified(out)
        self.assertIn("manual_review",out["blocked"])
        self.reject(self.cap,{"firmware_sha256":"ab"*32},"provenance")
        self.reject(self.cap,{"at_utc":"2026-02-30T00:00:00Z"},"utc")

    def test_invalid_cli_overwrites_stale_outputs(self):
        build=p.ROOT/"build/pd-session"
        build.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=build) as tmp:
            out=Path(tmp)
            src=out/"session.json"
            src.write_bytes((p.FIX/"synthetic.json").read_bytes())
            command=[sys.executable,"-B",str(p.ROOT/"tools/pd_session.py"),"--input",str(src),"--out",str(out)]
            subprocess.run(command,check=True,capture_output=True)
            md,js=out/"summary.md",out/"summary.json"
            first=md.read_bytes(), js.read_bytes()
            p.run_file(src,out)
            self.assertEqual(first,(md.read_bytes(),js.read_bytes()))
            self.meters[0]["usb_input_mW"]=12000
            src.write_text(json.dumps(self.doc),"utf8")
            bad=subprocess.run(command,capture_output=True)
            self.assertEqual(bad.returncode,2)
            obj=json.loads(js.read_bytes())
            self.assert_unverified(obj)
            self.assertNotIn("contracts",obj)
            self.assertNotIn("timeline",obj)
            self.assertNotIn("65",md.read_text("utf8"))
            src.write_bytes(b'{"note":"sensitive","note":2}')
            record=p.run_file(src,out)
            self.assertEqual(record["blocked"],["json.duplicate"])
            self.assertNotIn(b"sensitive",md.read_bytes()+js.read_bytes())


if __name__=="__main__":
    unittest.main()
