"""Offline comparisons only. No upstream files, compiler or firmware required."""
from copy import deepcopy
from functools import lru_cache
import random
import unittest

from tools import goodix_delta as g, goodix_delta_sources as refs, goodix_delta_native as native


def doc():
    return g.parse_json(g.read_bytes(g.FIX/"points.json"))


def fingers(*rows):
    return g.synthetic_frame({"type":"fingers","rows":list(rows)})


def pen(kind="pen",force=1000):
    return g.synthetic_frame({"type":kind,"point":[100,500,force,-32768,32767,3]})


@lru_cache
def comparison():
    return g.review(doc())


class GeometryTests(unittest.TestCase):
    def test_four_orientations_and_axis_extent(self):
        rows=comparison()["geometry"]
        self.assertEqual([(r["local_cw"],r["portrait_cw"]) for r in rows],
                         [(0,270),(90,0),(180,90),(270,180)])
        self.assertEqual(sum(r["axis_checks"] for r in rows),213440)
        self.assertEqual(sum(r["grid_points"] for r in rows),15504)
        self.assertTrue(all(r["exact_grid_points"]==2584 and r["max_model_delta_px"]==1 for r in rows))

    def test_native_corners(self):
        data={(0,0):(0,2135),(21359,0):(0,0),(0,31999):(3199,2135),(21359,31999):(3199,0)}
        for (x,y),expected in data.items():
            self.assertEqual(g.point(x,y,0,"tenths"),expected)
            self.assertEqual(g.portrait(x,y,270),expected)
        self.assertNotEqual(g.point(0,0,0,"tenths"),g.portrait(0,0,0))

    def test_full_plane_random_rotation_against_portrait(self):
        rng=random.Random(7997)
        for _ in range(4500):
            x,y=rng.randrange(21360),rng.randrange(32000)
            angle=rng.choice((0,90,180,270))
            self.assertEqual(g.point(x,y,angle,"tenths"),g.portrait(x,y,(angle-90)%360))

    def test_units_do_not_follow_from_bounds(self):
        self.assertEqual(g.point(1200,2400,0,"pixels"),(2400,935))
        self.assertEqual(g.point(1200,2400,0,"tenths"),(240,2015))
        for x,y,angle,units in ((0,0,0,"unknown"),(2136,0,0,"pixels"),(0,3200,0,"pixels"),
                                (21360,0,0,"tenths"),(0,32000,0,"tenths"),(1,0,90.0,"tenths"),
                                (False,0,0,"tenths"),(0,0,45,"tenths")):
            with self.assertRaises(g.Invalid):
                g.point(x,y,angle,units)

    def test_scaling_consistency_at_integer_subpixels(self):
        for x,y in ((0,0),(1,123),(1001,2321),(2135,3199)):
            for angle in (0,90,180,270):
                self.assertEqual(g.point(x,y,angle,"pixels"),g.point(x*10+9,y*10+9,angle,"tenths"))


class SnapshotTests(unittest.TestCase):
    def test_anonymous_snapshot_has_no_live_state(self):
        data=doc()
        before=deepcopy(data)
        result=comparison()
        self.assertEqual(result["frames"],g.replay(data))
        self.assertEqual(data,before)
        for key in ("active_mode","active_config_id","actual_coordinate_units","actual_rotation"):
            self.assertIsNone(result[key])
        self.assertFalse(result["device_verified"])
        self.assertFalse(result["darwin_hid_live"])
        self.assertEqual(result["hardware_commands"],0)
        self.assertFalse(result["configuration_writes"])

    def test_slots_reorder_and_pen_switch(self):
        frames=g.replay(doc())
        self.assertEqual(frames[1]["slot_changes"]["down"],[0,9])
        self.assertEqual(frames[2]["slot_changes"]["held"],[0,9])
        self.assertEqual(frames[3]["slot_changes"]["up"],[0])
        self.assertEqual(frames[4]["slot_changes"]["up"],[9])
        self.assertEqual(frames[4]["kind"],"hover")
        self.assertEqual(frames[5]["kind"],"pen")
        self.assertTrue(frames[6]["slot_changes"]["pen_end"])
        self.assertFalse(any(row["pen_dispatched"] for row in frames))
        self.assertEqual(frames[1]["contacts"][0]["absolute"],[65535,65535])
        self.assertEqual(frames[1]["contacts"][1]["absolute"],[0,0])
        self.assertEqual(frames[7]["contacts"][-1]["synthetic_hid_id"],10)
        self.assertEqual(frames[8]["slot_changes"]["up"],list(range(10)))

    def test_micode_switch_consumes_first_frame_and_signed_tilt(self):
        result=g.replay(doc())
        state=result[4]["micode_coordinate_model"]
        self.assertEqual((state["active"],state["previous_release"],state["suppressed_new_tool"]),
                         ("none","fingers","pen"))
        self.assertTrue(result[4]["pen_present"])
        self.assertIsNone(state["tilt_integer"])
        self.assertEqual(result[5]["micode_coordinate_model"]["tilt_integer"],[-2,6])
        first=g.micode_event("none",g.decode_coordinate(pen()))
        self.assertEqual(first["tilt_integer"],[-327,327])
        self.assertEqual(result[6]["micode_coordinate_model"]["previous_release"],"pen")
        self.assertIsNone(result[6]["micode_coordinate_model"]["suppressed_new_tool"])

    def test_micode_pen_to_finger_does_not_retain_ghost_slot(self):
        d=doc()
        d["frames"]=[d["frames"][5],d["frames"][3],d["frames"][3],d["frames"][0]]
        first,second,third,end=g.replay(d)
        self.assertEqual(first["micode_coordinate_model"]["active"],"pen")
        self.assertEqual(second["slot_changes"]["down"],[9])
        self.assertTrue(second["slot_changes"]["pen_end"])
        self.assertEqual(second["micode_coordinate_model"]["active"],"none")
        self.assertEqual(second["micode_coordinate_model"]["suppressed_new_tool"],"fingers")
        self.assertEqual(third["micode_coordinate_model"]["active"],"fingers")
        self.assertEqual(third["slot_changes"]["held"],[9])
        self.assertEqual(end["micode_coordinate_model"]["active"],"none")

    def test_tool_switch_all_short_sequences(self):
        from itertools import product
        choices=doc()["frames"]
        for sequence in product((0,3,4,5),repeat=4):
            d=doc()
            d["frames"]=[choices[k] for k in (*sequence,0)]
            previous=0
            for k,record in zip((*sequence,0),g.replay(d)):
                requested=0 if k==0 else (1 if k==3 else -1)
                active=0 if requested*previous<0 else requested
                model=record["micode_coordinate_model"]
                self.assertEqual(model["active"],{-1:"pen",0:"none",1:"fingers"}[active])
                self.assertEqual(bool(model["suppressed_new_tool"]),requested*previous<0)
                self.assertFalse(record["pen_dispatched"])
                previous=active

    def test_all_counts_and_truncation(self):
        for n in range(11):
            blob=fingers(*[[i,i*2000,100*i,22] for i in range(n)])
            self.assertEqual(len(blob),8 if n==0 else 10+n*8)
            self.assertEqual(len(g.decode_coordinate(blob)["fingers"]),n)
            for cut in range(len(blob)):
                with self.assertRaisesRegex(g.Invalid,"short"):
                    g.decode_coordinate(blob[:cut])
            with self.assertRaisesRegex(g.Invalid,"length"):
                g.decode_coordinate(blob+b"\0")

    def test_slot_range_duplicate_and_zero_origin(self):
        self.assertEqual(g.decode_coordinate(fingers([0,0,0,0]))["fingers"],{0:(0,0,0)})
        with self.assertRaisesRegex(g.Invalid,"slot"):
            g.decode_coordinate(fingers([1,10,10,10],[1,20,20,21]))
        raw=fingers([1,40,50,1])
        malformed=raw[:8]+g.sealed_test_data(bytes((0xf2,))+raw[9:-2])
        with self.assertRaisesRegex(g.Invalid,"slot"):
            g.decode_coordinate(malformed)
        with self.assertRaisesRegex(g.Invalid,"count"):
            g.decode_coordinate(g.sealed_test_data(bytes([128,0,11,0,0,0])))

    def test_extra_local_restrictions_are_explicit(self):
        raw=fingers([1,40,50,256])
        self.assertEqual(g.decode_coordinate(raw,False)["fingers"][1][-1],256)
        with self.assertRaisesRegex(g.Invalid,"coordinate"):
            g.decode_coordinate(raw)
        alt=raw[:8]+g.sealed_test_data(bytes((0x10,))+raw[9:-2])
        self.assertIn(1,g.decode_coordinate(alt,False)["fingers"])
        with self.assertRaisesRegex(g.Invalid,"unsupported"):
            g.decode_coordinate(alt)

    def test_touch_checksum_header_flags_and_bounds(self):
        raw=fingers([1,0,0,2])
        for index in range(len(raw)):
            corrupted=bytearray(raw)
            corrupted[index]^=0x40
            with self.assertRaises(g.Invalid):
                g.decode_coordinate(bytes(corrupted))
        for first in (0,0xe0,0x40,0xa0):
            report=g.sealed_test_data(bytes([first])+raw[1:6])+raw[8:]
            with self.assertRaisesRegex(g.Invalid,"unsupported"):
                g.decode_coordinate(report)
        for x,y in ((21360,0),(0,32000)):
            with self.assertRaisesRegex(g.Invalid,"coordinate"):
                g.decode_coordinate(fingers([0,x,y,1]))

    def test_pen_signed_tilt_release_and_pressure(self):
        raw=pen("hover",0)
        view=g.decode_coordinate(raw)
        self.assertEqual(view["kind"],"hover")
        self.assertEqual(view["pen"],(100,500,0,-32768,32767,3))
        self.assertIsNone(g.decode_coordinate(fingers())["pen"])
        self.assertEqual(g.decode_coordinate(pen(force=8192))["pen"][2],8192)
        with self.assertRaisesRegex(g.Invalid,"coordinate"):
            g.decode_coordinate(pen(force=8193))
        with self.assertRaisesRegex(g.Invalid,"count"):
            g.decode_coordinate(g.sealed_test_data(raw[:2]+bytes([3])+raw[3:6])+raw[8:])
        two=g.sealed_test_data(raw[:2]+bytes([2])+raw[3:6])+raw[8:]
        self.assertEqual(g.decode_coordinate(two),view)

    def test_mixed_finger_and_pen_rejected(self):
        raw=fingers([0,50,120,4],[1,45,100,23])
        mixed=raw[:8]+g.sealed_test_data(raw[8:16]+bytes([0x13])+raw[17:-2])
        with self.assertRaisesRegex(g.Invalid,"unsupported"):
            g.decode_coordinate(mixed)

    def test_no_hardware_input_and_no_stuck_contact(self):
        data=doc()
        for k,bad in (("kind","capture"),("board","O81A"),("sensor","NT36536"),("units","auto"),
                      ("build","26C5035r"),("rotation",True),("schema_version",True),
                      ("frames",data["frames"][:-1]),("address",1234)):
            with self.subTest(key=k),self.assertRaises(g.Invalid):
                g.replay({**data,k:bad})


class ContainerTests(unittest.TestCase):
    def test_linux_woa_and_header_are_different_contracts(self):
        rows=comparison()["formats"]
        self.assertEqual(rows["linux_field"]["bytes"],9100)
        self.assertTrue(rows["linux_field"]["linux_field"])
        self.assertFalse(rows["linux_field"]["thp_header"])
        self.assertTrue(rows["woa_valid"]["woa_tlv"])
        self.assertFalse(rows["woa_valid"]["linux_field"])
        self.assertTrue(rows["woa_bad_body"]["thp_header"])
        self.assertFalse(rows["woa_bad_body"]["woa_tlv"])
        self.assertTrue(rows["woa_long"]["woa_tlv"])
        self.assertFalse(rows["woa_long"]["thp_header"])

    def test_header_can_overlap_a_coordinate_prefix(self):
        raw=g.samples()["ambiguous_header"]
        self.assertEqual(g.thp_length(raw),16)
        self.assertFalse(g.decode_coordinate(raw,False)["fingers"])
        with self.assertRaisesRegex(g.Invalid,"length"):
            g.receive(raw,"coordinate")
        with self.assertRaisesRegex(g.Invalid,"unsupported"):
            g.receive(raw,"unknown")
        self.assertFalse(g.receive(raw,"thp_header")["payload_validated"])

    def test_thp_bounds_and_flags(self):
        for n in (0,15,16,17,9099,9100,9101,65535):
            data=bytearray(14)
            data[0]=128
            data[3:5]=n.to_bytes(2,"little")
            raw=g.sealed_test_data(data)
            if 16<=n<=9100:
                self.assertEqual(g.thp_length(raw),n)
            else:
                with self.assertRaisesRegex(g.Invalid,"length"):
                    g.thp_length(raw)
        for mode in (b"",bytes(16),b"\x80"+bytes(15)):
            with self.assertRaises(g.Invalid):
                g.thp_length(mode)

    def test_info_tables_are_variable_and_do_not_select_mode(self):
        for counts in ((0,0,0,0,0),(1,4,7,3,2),g.LIMITS):
            data=native.info_fixture(counts)
            self.assertEqual(len(data),181+2*sum(counts))
            shape=g.controller_shape(data)
            self.assertEqual((shape["frame_header"],shape["touch_header"],shape["point_bytes"]),(16,8,8))
            self.assertEqual((shape["max_x"],shape["max_y"]),(21360,32000))
            self.assertIsNone(shape["active_mode"])
            self.assertNotIn("touch_address",shape)

    def test_bad_info_shape_and_table_counts(self):
        for idx in range(5):
            sizes=list(g.LIMITS)
            sizes[idx]+=1
            with self.assertRaisesRegex(g.Invalid,"count"):
                g.controller_shape(native.info_fixture(sizes))
        buf=bytearray(native.info_fixture((0,)*5))
        with self.assertRaisesRegex(g.Invalid,"short"):
            g.controller_shape(bytes(buf[:-1]))
        buf[37]=0
        with self.assertRaisesRegex(g.Invalid,"checksum"):
            g.controller_shape(bytes(buf))
        with self.assertRaisesRegex(g.Invalid,"unsupported"):
            g.controller_shape(g.sealed_test_data(buf[:-2]))

    def test_unknown_info_extensions_are_not_silently_trusted(self):
        buf=bytearray(native.info_fixture((0,)*5))
        buf[:2]=(len(buf)+1).to_bytes(2,"little")
        altered=g.sealed_test_data(buf[:-2]+bytes(1))
        with self.assertRaisesRegex(g.Invalid,"length"):
            g.controller_shape(altered)
        self.assertIsNone(g.controller_shape(altered,False)["active_mode"])

    def test_compilation_inputs_separate_transport(self):
        self.assertEqual({k for k in refs.VETTED if k.endswith(".c")},
                         {"drivers/Goodix/jh_frame.c","drivers/Goodix/jh_info.c"})
        self.assertIn("LICENSE",refs.VETTED)
        with self.assertRaisesRegex(ValueError,"source_digest"):
            refs.verify_blob(b"changed",refs.VETTED["drivers/Goodix/jh_frame.c"])
        with self.assertRaisesRegex(ValueError,"source_blob"):
            refs.verify_blob(b"changed",g.digest(b"changed"),"0"*40)


if __name__=="__main__":
    unittest.main()
