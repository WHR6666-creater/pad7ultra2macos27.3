"""Read-only PPS checks. Only metadata and existing simulated RDOs are replayed."""
from copy import deepcopy
from itertools import product
import json
import unittest
from unittest.mock import patch

from tools import pps_refresh as r
from tools.pps_refresh_examples import example_record


def links(doc):
    """Rebind test annotations after changing clock or identity fields."""
    anchor=doc["anchor"]
    rows=anchor["capture"]["events"]
    packet_list=[]
    for index,event in enumerate(doc["events"],rows[-1]["sequence"]+1):
        event["sequence"]=index
        event["capture_id"]=anchor["capture"]["capture_id"]
        event["stream"]=anchor["capture"]["stream"]
        event["anchor_sha256"]=r.pd.energy_digest(anchor)
        if event["op"]=="packet":
            packet_list.append(event)
        elif event["op"]=="status":
            event["receipt_sha256"]=r.receipt(packet_list)
            packet_list=[]
    return doc


def clipped(n):
    d=example_record()
    d["events"]=d["events"][:n]
    return d


def end(doc,reason,when=None,initiator="source"):
    rows=doc["events"]
    t=rows[-1]["at_ns"] if rows else doc["anchor"]["capture"]["events"][-1]["begin_ns"]
    row={"op":reason,"at_ns":when if when is not None else t+1,
         "attempt":rows[-1]["attempt"] if rows else 0}
    if reason=="hard_reset":
        row["initiator"]=initiator
    rows.append(row)
    return links(doc)


def first_interval(ns,error=0):
    d=clipped(5)
    shift=ns-9*r.SECOND
    for row in d["events"]:
        row["at_ns"]+=shift
        if row["op"]=="status":
            row["source_ready_rx_eop_ns"]+=shift
    d["uncertainty_ns"]=error
    return links(d)


def stored(protocol,mv,ma):
    return next(row["request_word"] for row in r.session.charge_paths.load_matrix()["profiles"]
                if (row["protocol"],row["mv"],row["ma"])==(protocol,mv,ma))


class RefreshTests(unittest.TestCase):
    def reject(self,doc,reason=""):
        with self.assertRaisesRegex(ValueError,reason):
            r.review(doc)

    def no_claim(self,result):
        self.assertEqual(result["status"],"blocked")
        for k in ("verified_protocol","verified_65w_pd","verified_65w_pps",
                  "measured_input_mw","measured_battery_mw","verified_pps_persistence",
                  "source_timeout_cause"):
            self.assertIsNone(result[k])
        self.assertFalse(result["device_verified"])
        self.assertFalse(result["power_policy_changed"])
        self.assertEqual((result["hardware_commands"],result["packets_transmitted"]),(0,0))

    def test_real_template_is_unfilled(self):
        d=r.blank()
        result=r.review(d)
        self.no_claim(result)
        self.assertEqual(result["attempts"],[])
        self.assertEqual(result["blocked"],["no_device_record"])
        self.reject({**d,"continuous":False},"template")
        self.reject({**d,"schema_version":True},"profile")
        self.reject({**d,"timer_reference":"other"},"profile")

    def test_all_cases_and_no_side_effects(self):
        d=example_record()
        saved=deepcopy(d)
        out=r.review(d)
        self.assertEqual(d,saved)
        self.no_claim(out)
        self.assertEqual((out["identical_confirmed"],out["identical_within_reference"],
                          out["negative_responses"],out["lower_confirmed"],
                          out["adjacent_retries"]),(1,1,2,1,1))
        self.assertEqual([q["observed_change"] for q in out["attempts"]],
                         ["identical_refresh","old_point_after_negative_response",
                          "old_point_after_negative_response","lower_pps","fixed_exit"])
        self.assertTrue(out["fixed_exit_recorded"])
        self.assertEqual(out["terminal_event"],"detach")
        self.assertIsNone(out["sink_quiet_tail"])
        self.assertEqual([q["confirmed_point"]["nominal_mw"] for q in out["attempts"]],
                         [65000,65000,65000,60000,60000])
        self.assertEqual(out["attempts"][-1]["confirmed_point"]["protocol"],"pd_fixed")

    def test_anchor_is_original_complete_session(self):
        d=example_record()
        original=r.session.parse_json(r.read_bytes(r.session.FIX/"synthetic.json"))
        self.assertEqual(d["anchor"]["capture"]["events"],original["capture"]["events"][:11])
        self.assertEqual(len(r.session.review(original)["contracts"]),6)
        for n in (1,2,3,7,10,12):
            d=example_record()
            d["anchor"]["capture"]["events"]=original["capture"]["events"][:n]
            self.reject(links(d))
        for key,bad in (("model","other"),("port","USB-A"),("protection_policy","changed")):
            d=example_record()
            d["anchor"][key]=bad
            self.reject(links(d),"session.identity")

    def test_anchor_requires_status_after_supply_ready(self):
        d=clipped(0)
        rows=d["anchor"]["capture"]["events"]
        rows[-1]["begin_ns"]=rows[-2]["end_ns"]
        self.reject(d,"anchor_status_time")

    def test_mixed_observation_and_log_binding(self):
        d=example_record()
        d["kind"]="observation"
        self.reject(d,"anchor_kind")
        anchor=d["anchor"]
        anchor["kind"]="observation"
        cap=anchor["capture"]
        self.reject(d,"capture_id")
        cap.update(capture_id="obs-304",at_utc="2026-12-28T09:35:00Z",
                   log_sha256="1a"*32,firmware_sha256="2b"*32)
        for e in cap["events"]:
            e["capture_id"]=cap["capture_id"]
        self.reject(d,"identity")
        out=r.review(links(d))
        self.assertIn("manual_review",out["blocked"])
        self.no_claim(out)
        public=json.dumps(out)+r.render(out)
        for hidden in (cap["capture_id"],cap["log_sha256"],cap["firmware_sha256"],
                       cap["events"][-2]["sop_hex"],d["events"][0]["objects"][0]):
            self.assertNotIn(hidden,public)

    def test_cable_and_pdp_scope_always_from_anchor(self):
        for change in ({"marker_5a":False},{"cable_ma":3000,"marker_5a":False},
                       {"cable_ma":0},{"marker_5a":1}):
            d=example_record()
            d["anchor"]["capture"]["events"][0].update(change)
            self.reject(links(d))
        d=example_record()
        d["anchor"]["capture"]["events"][-2]["pdp_mw"]=60000
        self.reject(links(d),"pps_offer")
        d=example_record()
        d["events"][0]["cable_ma"]=5000
        self.reject(d,"refresh.packet")

    def test_fixed_and_pps_at_same_watts_are_not_refreshes(self):
        d=clipped(5)
        for e in d["events"][:2]:
            e["objects"]=[stored("pd_fixed",20000,3250)]
        d["events"][-1].update(protocol="pd_fixed",source_ready_rx_eop_ns=None)
        out=r.review(links(d))
        self.assertTrue(out["fixed_exit_recorded"])
        self.assertEqual(out["identical_confirmed"],0)
        self.assertEqual(out["lower_confirmed"],0)
        self.assertFalse(out["attempts"][0]["same_rdo"])
        d["events"][-1].update(protocol="pps")
        self.reject(d,"controller_mismatch")

    def test_fixed_lower_contract_and_active_point_unchanged_on_rejection(self):
        d=clipped(5)
        for e in d["events"][:2]:
            e["objects"]=[stored("pd_fixed",5000,2000)]
        d["events"][-1].update(protocol="pd_fixed",mv=5000,ma=2000,source_ready_rx_eop_ns=None)
        out=r.review(links(d))
        self.assertTrue(out["fixed_exit_recorded"])
        self.assertEqual(out["lower_confirmed"],1)
        d=clipped(8)
        d["events"][5]["objects"]=[stored("pd_fixed",5000,2000)]
        out=r.review(links(d))
        self.assertFalse(out["fixed_exit_recorded"])
        self.assertEqual(out["attempts"][-1]["confirmed_point"]["nominal_mw"],65000)
        self.assertEqual(out["lower_confirmed"],0)

    def test_unknown_or_non_sop_requests(self):
        for key,bad in (("frame","SOP_PRIME"),("type_code",True),("type_code",1),
                        ("objects",[]),("objects",[1]),("objects",["unknown"]),
                        ("objects",["0x00000000"]),("objects",[None,None]),
                        ("data_role",True),("revision",1),("revision",2.0),
                        ("message_id",8),("message_id",False),("data_role",1),
                        ("power_role","source")):
            d=clipped(1)
            d["events"][0][key]=bad
            self.reject(d)

    def test_declared_request_is_bound_to_last_offer_not_another_record(self):
        ref=r.session.charge_paths.load_matrix()
        caps=tuple(int(w,16) for w in ref["source_words"])
        word=stored("pps",20000,3250)
        self.assertEqual(r.saved_point(word,caps,5000,True,65000)["nominal_mw"],65000)
        for shortened in (caps[:5],caps[:1]):
            with self.assertRaisesRegex(ValueError,"object_position"):
                r.saved_point(word,shortened,5000,True,65000)
        for cable,mark,pdp in ((3000,False,65000),(5000,False,65000),(5000,True,60000)):
            with self.assertRaisesRegex(ValueError,"outside_last_offer"):
                r.saved_point(word,caps,cable,mark,pdp)
        # Only a power-limited offer requires an explicit PDP in this audit.
        self.assertEqual(r.saved_point(word,caps,5000,True,0)["nominal_mw"],65000)
        limited=caps[:-1]+(caps[-1] | (1<<27),)
        reduced=tuple(int(w,16) for w in ref["reduced_words"])
        for offers,pdp in ((limited,0),(reduced,65000)):
            with self.assertRaisesRegex(ValueError,"outside_last_offer"):
                r.saved_point(word,offers,5000,True,pdp)

    def test_all_eighteen_saved_operating_points_are_cross_checked(self):
        data=r.session.charge_paths.load_matrix()
        self.assertEqual(len(data["profiles"]),18)
        for item in data["profiles"]:
            d=clipped(5)
            for row in d["events"][:2]:
                row["objects"]=[item["request_word"]]
            status=d["events"][-1]
            for key in ("protocol","mv","ma"):
                status[key]=item[key]
            if item["protocol"]=="pd_fixed":
                status["source_ready_rx_eop_ns"]=None
            out=r.review(links(d))
            reference=r.session.charge_paths.match(item,data["source_words"],5000,True)
            self.assertEqual(out["attempts"][0]["confirmed_point"]["nominal_mw"],reference)
            self.assertEqual(out["fixed_exit_recorded"],item["protocol"]=="pd_fixed")
            self.assertEqual(out["lower_confirmed"],int(reference<65000))
            self.assertEqual(out["identical_confirmed"],int(
                reference==65000 and item["protocol"]=="pps"))
            self.no_claim(out)

    def test_three_amp_anchor_cannot_be_elevated_by_cached_65w_offer(self):
        d=clipped(5)
        original=r.session.parse_json(r.read_bytes(r.session.FIX/"synthetic.json"))
        timeline=original["capture"]["events"]
        attach=timeline[0]
        exchange=next(e for e in timeline if e["op"]=="exchange" and e["generation"]==4)
        status=next(e for e in timeline if e["op"]=="status" and e["generation"]==4)
        attach.update(cable_ma=3000,marker_5a=False)
        exchange.update(generation=1,sequence=2)
        status.update(generation=1,sequence=3)
        d["anchor"]["capture"]["events"]=[attach,exchange,status]
        d["source_ready_rx_eop_ns"]=exchange["end_ns"]+1
        for row,n in zip(d["events"],(6,6,3,4)):
            row["message_id"]=n
        self.reject(links(d),"outside_last_offer")
        for row in d["events"][:2]:
            row["objects"]=[stored("pps",20000,3000)]
        d["events"][-1]["ma"]=3000
        out=r.review(links(d))
        self.assertEqual(out["identical_confirmed"],1)
        self.assertEqual(out["anchor_contract"]["nominal_mw"],60000)
        self.no_claim(out)

    def test_nonidentical_duplicate_or_stale_id_is_never_credited(self):
        for i,change in ((1,{"objects":[stored("pps",20000,3000)]}),(1,{"attempt":2}),
                         (2,{"message_id":7}),(3,{"message_id":3}),(5,{"message_id":5}),
                         (8,{"message_id":0}),(11,{"message_id":7})):
            d=example_record()
            d["events"][i].update(change)
            self.reject(links(d),"message_id")

    def test_control_retries_do_not_refresh_any_timer(self):
        d=clipped(6)
        original=r.review(d)
        for index in (3,2):
            duplicate=deepcopy(d["events"][index])
            duplicate["at_ns"]+=1
            d["events"].insert(index+1,duplicate)
        out=r.review(links(d))
        self.assertEqual(out["adjacent_retries"],3)
        self.assertEqual(out["attempts"],original["attempts"])

    def test_supported_negative_controls_keep_only_prior_contract(self):
        for code,name in ((4,"reject"),(12,"wait"),(16,"not_supported")):
            d=clipped(8)
            d["events"][6]["type_code"]=code
            out=r.review(links(d))
            result=out["attempts"][-1]
            self.assertEqual(result["response"],name)
            self.assertFalse(result["ps_rdy"])
            self.assertEqual(result["confirmed_point"],out["anchor_contract"])
            self.assertFalse(result["lower_nominal"])
            d["events"][7]["ma"]=3000
            self.reject(d,"controller_mismatch")

    def test_control_type_and_direction_must_match(self):
        for index,changes in ((2,{"type_code":6}),(2,{"type_code":20}),(3,{"type_code":12}),
                              (3,{"power_role":"sink"}),(2,{"data_role":0}),
                              (2,{"objects":[stored("pps",20000,3250)]}),
                              (3,{"revision":0}),(3,{"attempt":2})):
            d=clipped(5)
            d["events"][index].update(changes)
            self.reject(links(d))

    def test_sequence_clock_and_identity(self):
        for key,bad in (("sequence",True),("sequence",9999),("stream",0),("stream",702),
                        ("capture_id","sim-702"),("anchor_sha256","0"*64),("attempt",True),
                        ("at_ns",False),("at_ns",0),("at_ns",r.session.DAY_NS+1)):
            d=clipped(5)
            d["events"][0][key]=bad
            self.reject(d)
        d=clipped(2)
        d["events"][1]["at_ns"]=d["events"][0]["at_ns"]
        self.reject(d,"clock")

    def test_partial_exchange_is_never_marked_success(self):
        for n,stage in ((1,"waiting_response"),(2,"waiting_response"),(3,"waiting_ready"),
                        (4,"waiting_status"),(7,"waiting_status")):
            out=r.review(clipped(n))
            self.assertIn(stage,out["blocked"])
            self.assertFalse(out["attempts"][-1]["controller_matched"])
            self.assertIsNone(out["attempts"][-1]["observed_change"])
            self.assertIsNone(out["attempts"][-1]["confirmed_point"])
            self.no_claim(out)
        self.assertEqual(r.review(clipped(4))["identical_confirmed"],0)

    def test_independent_status_must_be_bound_and_have_vbus(self):
        for key,bad in (("attempt",2),("receipt_sha256","1"*64),("mv",19000),
                        ("protocol","pd_fixed"),("ma",3250.0),("vbus_present",1),
                        ("vbus_present",False),("source_ready_rx_eop_ns",0)):
            d=clipped(5)
            d["events"][4][key]=bad
            self.reject(d)
        d=clipped(6)
        del d["events"][4]
        self.reject(links(d),"request_order")
        d=clipped(5)
        d["events"][1]["at_ns"]+=1
        self.reject(d,"status_binding")

    def test_clock_references_and_uncertainty(self):
        for ns,uncertainty,expected in ((r.SINK_MAX-1,0,"within"),(r.SINK_MAX,0,"within"),
                                        (r.SINK_MAX+1,0,"above"),(r.SINK_MAX+1,1,"uncertain_boundary"),
                                        (r.SINK_MAX+3,1,"above"),(r.SINK_MAX-2,1,"within"),
                                        (r.SINK_MAX,None,"unknown_precision")):
            out=r.review(first_interval(ns,uncertainty))
            row=out["attempts"][0]
            self.assertEqual(row["sink_quiet"]["reference"],expected)
            self.assertEqual(row["sink_quiet"]["elapsed_ns"],ns)
            self.assertEqual(row["request_to_request_ns"],ns+2_000_000)
            self.assertEqual(out["identical_within_reference"],int(expected=="within"))
            self.assertEqual(out["identical_confirmed"],1)
            self.no_claim(out)

    def test_timeout_requires_explicit_evidence_in_correct_phase(self):
        for n,reason in product((0,2,3,4,5),("response_timeout","transition_timeout")):
            d=end(clipped(n),reason)
            if (n,reason) in ((2,"response_timeout"),(3,"transition_timeout")):
                out=r.review(d)
                self.assertEqual(out["terminal_event"],reason)
                self.assertEqual(out["identical_confirmed"],0)
            else:
                self.reject(d,"timeout_phase")

    def test_hard_reset_uses_distinct_source_clock_and_cannot_infer_cause(self):
        for ns,precision,expected in (
                (r.SOURCE_MIN-1,0,"below"),(r.SOURCE_MIN,0,"within"),(r.SOURCE_MAX,0,"within"),
                (r.SOURCE_MIN,1,"uncertain_boundary"),(r.SOURCE_MAX,1,"uncertain_boundary"),
                (r.SOURCE_MAX+1,0,"above"),(13*r.SECOND,None,"unknown_precision")):
            d=clipped(0)
            d["uncertainty_ns"]=precision
            out=r.review(end(d,"hard_reset",d["source_ready_rx_eop_ns"]+ns))
            self.assertEqual(out["source_reset_interval"]["reference"],expected)
            self.assertEqual(out["source_reset_interval"]["elapsed_ns"],ns)
            self.assertNotEqual(out["sink_quiet_tail"]["elapsed_ns"],ns)
            self.no_claim(out)

    def test_missing_source_clock_unknown_initiator_or_busy_state(self):
        d=clipped(0)
        d["source_ready_rx_eop_ns"]=None
        out=r.review(end(d,"hard_reset",16*r.SECOND))
        self.assertEqual(out["source_reset_interval"]["reference"],"missing_origin")
        for role in ("sink","unknown"):
            d=end(clipped(0),"hard_reset",16*r.SECOND,role)
            self.assertIsNone(r.review(d)["source_reset_interval"])
        for n in (1,2,3,4):
            self.assertIsNone(r.review(end(clipped(n),"hard_reset"))["source_reset_interval"])
        self.reject(end(clipped(0),"hard_reset",initiator="other"),"reset_origin")

    def test_no_traffic_is_not_evidence_of_fixed_fallback(self):
        d=end(clipped(0),"detach",30*r.SECOND)
        out=r.review(d)
        self.assertIn("long_silent_tail",out["blocked"])
        self.assertIsNone(out["source_reset_interval"])
        self.assertEqual(out["lower_confirmed"],0)
        self.assertFalse(out["fixed_exit_recorded"])
        self.assertEqual(out["identical_confirmed"],0)
        self.no_claim(out)

    def test_stops_invalidate_anchor_and_status_query_is_not_refresh(self):
        for reason in r.STOP:
            if reason in ("response_timeout","transition_timeout"):
                continue
            d=end(clipped(0),reason)
            out=r.review(d)
            self.assertEqual(out["attempts"],[])
            self.assertEqual(out["terminal_event"],reason)
            self.assertFalse(out["fixed_exit_recorded"])
            d["events"].append(clipped(1)["events"][0])
            self.reject(links(d),"after_stop")

    def test_switch_to_fixed_does_not_leave_cached_pps_usable(self):
        d=example_record()
        d["events"].pop()
        row=deepcopy(d["events"][0])
        row.update(at_ns=d["events"][-1]["at_ns"]+1,attempt=6,message_id=2)
        d["events"].append(row)
        self.reject(links(d),"request_order")

    def test_noncontinuous_observations_and_bad_precision(self):
        for key,bad in (("continuous",1),("continuous",False),("continuous",None),
                        ("uncertainty_ns",False),("uncertainty_ns",-1),
                        ("source_ready_rx_eop_ns",False),("source_ready_rx_eop_ns",r.session.DAY_NS),
                        ("events",[{}]*4097),("events",None)):
            d=clipped(0)
            d[key]=bad
            self.reject(d)

    def test_unknown_fields_and_capture_mix_rejected(self):
        d=clipped(1)
        self.reject({**d,"secret":"test"},"document")
        d["events"][0]["generation"]=8
        self.reject(d,"packet")
        d=clipped(5)
        d["events"][-1]["power_mw"]=65000
        self.reject(d,"status")
        d=clipped(5)
        d["events"][-1]["anchor_sha256"]="1a"*32
        self.reject(d,"identity")

    def test_failure_replaces_output_without_sensitive_fields(self):
        outputs=[]
        def record(folder,name,result,md):
            outputs.append((result,md))
        with patch.object(r,"publish",side_effect=record):
            good=r.run_file(None,None,True)
            self.assertEqual(good["identical_confirmed"],1)
            for bad in (b'{"secret":"do-not-echo","secret":"invalid"}',b"[]",b"\xff",b'{"x":NaN}'):
                with patch.object(r,"read_bytes",return_value=bad):
                    result=r.run_file("local",None)
                self.assertFalse(result["record_valid"])
                self.assertNotIn("attempts",result)
                self.assertNotIn("do-not-echo",json.dumps(outputs[-1]))
                self.no_claim(result)

    def test_alternative_point_classifications_and_changed_flags(self):
        old=r.point("pps",15000,3000)
        for new,same,label in ((old,False,"same_point_changed_object"),
                               (r.point("pps",20000,3250),False,"higher_pps"),
                               (r.point("pps",18000,2500),False,"new_point_same_watts"),
                               (r.point("pps",12000,3000),False,"lower_pps")):
            self.assertEqual(r.compare_point(old,new,same),label)


if __name__=="__main__":
    unittest.main()
