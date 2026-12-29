"""Cross-check normalized SOP roles without creating requests or using device I/O."""
from copy import deepcopy
import unittest

from tools import charge_paths as paths, pd_capture as packets
from tools import pd_session as sessions, pps_audit as power


def roles_variant(original,mask):
    """Only flip recorded data-role bits in a local copy. Keep objects untouched."""
    buf=bytearray(original)
    at=0
    index=0
    while at<len(buf):
        if mask&(1<<index):
            buf[at+2]^=0x20
        at+=buf[at]+1
        index+=1
    return bytes(buf)


class CrossAudit(unittest.TestCase):
    def test_all_recorded_roles_against_persistent_session(self):
        matrix=packets.parse_json(packets.read_bytes(packets.SOURCE))
        accepted=rejected=0
        for row in matrix["cases"]:
            data=bytes.fromhex(row["trace_hex"])
            for mask in range(16):
                variant=roles_variant(data,mask)
                if mask in (0,15):
                    evidence=packets.parse_bytes(variant,row["cable_ma"],row["marker_5a"],row["pdp_mw"])
                    self.assertEqual((evidence["protocol"],evidence["mv"],evidence["ma"]),
                                     (row["protocol"],row["mv"],row["ma"]))
                    self.assertEqual(sessions.role_ids(variant)[1],int(mask==0))
                    accepted+=1
                else:
                    with self.assertRaisesRegex(ValueError,"data_roles"):
                        packets.parse_bytes(variant,row["cable_ma"],row["marker_5a"],row["pdp_mw"])
                    with self.assertRaisesRegex(ValueError,"data_roles"):
                        sessions.role_ids(variant)
                    rejected+=1
        self.assertEqual((accepted,rejected),(36,252))

    def test_one_wrong_role_is_not_a_repeatable_charging_result(self):
        for sample in paths.synthetic_records():
            old=bytes.fromhex(sample["trace"]["sop_hex"])
            for stage in range(4):
                broken=deepcopy(sample)
                broken["trace"]["sop_hex"]=roles_variant(old,1<<stage).hex()
                with self.assertRaisesRegex(ValueError,"data_roles"):
                    power.review(broken)
                with self.assertRaisesRegex(ValueError,"data_roles"):
                    paths.summarize([broken])
            original=power.review(sample)
            self.assertTrue(original["record"]["sop_checked"])
            self.assertFalse(original["device_verified"])
            self.assertIsNone(original["verified_65w_pd"])
            self.assertIsNone(original["verified_65w_pps"])

    def test_duplicate_comparison_remains_byte_exact(self):
        raw=bytes.fromhex(paths.synthetic_records()[-1]["trace"]["sop_hex"])
        alternate=roles_variant(raw,15)
        for data in (raw,alternate):
            first_size=data[0]+1
            repeated=data[:first_size]+data
            self.assertEqual(packets.parse_bytes(repeated,5000,True,65000)["duplicates"],1)
            with self.assertRaises(ValueError):
                packets.parse_bytes(roles_variant(repeated,1),5000,True,65000)

    def test_valid_roles_cannot_override_wrong_protocol_or_excess_meter_power(self):
        fixed,pps=paths.synthetic_records()[2],paths.synthetic_records()[-1]
        altered=deepcopy(pps)
        altered["trace"]["sop_hex"]=fixed["trace"]["sop_hex"]
        with self.assertRaises(ValueError):
            power.review(altered)
        for entry in (fixed,pps):
            doc=deepcopy(entry)
            sample=doc["energy"]["runs"][0]["intervals"][0]
            sample["usb_input_mW"]=65001
            doc["trace"]["energy_sha256"]=power.energy_digest(doc["energy"])
            result=paths.summarize([doc])
            trace=result["sample_traces"][0]
            self.assertIn("usb_above_contract",trace["conflicts"])
            self.assertFalse(trace["consistent_net_charge"])
            self.assertIsNone(result["board_compatible"])
            self.assertIsNone(result["measured_65w"])


if __name__=="__main__":
    unittest.main()
