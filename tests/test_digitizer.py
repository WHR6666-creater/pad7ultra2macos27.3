"""Only in-process data. No compiler, reference checkout or physical input."""
from collections import Counter
from copy import deepcopy
import itertools
import random
import unittest

from tools import digitizer as d
from tools import digitizer_descriptor as h


class DescriptorTests(unittest.TestCase):
    def test_exact_abstract_layout_and_feature(self):
        for kind,report,feature,n,fields in ((1,29,b"\x02\x0a",283,27),(2,26,b"\x04\x03",248,23)):
            raw=h.descriptor(kind)
            parsed=h.parse(raw)
            self.assertEqual(len(raw),n)
            self.assertEqual(parsed.input_bytes,report)
            self.assertEqual(parsed.feature_bytes,2)
            self.assertEqual(len(parsed.inputs),fields)
            self.assertEqual(parsed.inputs[-1].width+parsed.inputs[-1].offset,report*8)
            self.assertEqual(parsed.decode(feature,True),[{"maximum":h.LIMITS[kind]}])
            self.assertEqual(parsed.encode([{"maximum":h.LIMITS[kind]}],True),feature)
            self.assertEqual(parsed, h.expected(kind))

    def test_tick_has_100us_units_not_inherited_by_contacts(self):
        for kind in (1,2):
            fields=h.parse(h.descriptor(kind)).inputs
            self.assertEqual([(f.name,f.offset,f.width,f.unit,f.exponent) for f in fields if f.unit],
                             [("tick",16,16,0x1001,-4)])
            self.assertTrue(all(f.exponent==0 for f in fields if f.name!="tick"))

    def test_all_truncated_descriptors(self):
        for kind in (1,2):
            blob=h.descriptor(kind)
            for n in range(len(blob)):
                with self.assertRaises(ValueError):
                    h.parse(blob[:n])
            for suffix in (b"\xc0", b"\x85\x01", blob, b"\xfe\x01"):
                with self.assertRaises(ValueError):
                    h.parse(blob+suffix)

    def test_physical_or_vendor_extension_not_implicitly_accepted(self):
        for blob in (None,[],b"",bytes(1025),b"\xfe",b"\xc0",b"\xb4",b"\x06\x00\xff",
                     b"\x05\x0d\x09\x04\xa1\x01\xc0",b"\x01",b"\xf5\x00",b"\x00"):
            with self.assertRaises(ValueError):
                h.parse(blob)
        for kind in (0,True,1.0,3,"screen",None):
            with self.assertRaises(ValueError):
                h.descriptor(kind)

    def test_semantic_changes_rejected(self):
        screen=h.descriptor(1)
        for old,new in ((b"\x09\x04",b"\x09\x05"),(b"\x85\x01",b"\x85\x00"),
                        (b"\x85\x02",b"\x85\x01"),(b"\x75\x05",b"\x75\x04"),
                        (b"\x55\x0c",b"\x55\x04"),(b"\x09\x51",b"\x09\x56"),
                        (b"\x09\x22",b"\x09\x20"),(b"\x09\x31",b"\x09\x30"),
                        (b"\x81\x02",b"\x81\x06"),(b"\x95\x01",b"\x95\x02"),
                        (b"\x15\x00",b"\x15\x01"),(b"\x55\x00",b"\x55\x0f")):
            self.assertIn(old,screen)
            with self.assertRaises(ValueError):
                h.parse(screen.replace(old,new,1))

    def test_legal_change_of_short_item_width(self):
        # Prove that the parser resolves item meaning instead of matching bytes.
        raw=h.descriptor(1)
        longer=raw.replace(b"\x05\x0d",b"\x06\x0d\x00")
        self.assertNotEqual(raw,longer)
        self.assertEqual(h.parse(raw),h.parse(longer))

    def test_feature_ids_and_bounds(self):
        for kind in (1,2):
            hformat=h.parse(h.descriptor(kind))
            for rid in (0,1,2,3,4,255):
                for maximum in (0,1,2,3,10,20,255):
                    if (rid,maximum)==(h.FEATURE[kind],h.LIMITS[kind]):
                        continue
                    with self.assertRaises(ValueError):
                        hformat.decode(bytes([rid,maximum]),True)
            for row in ({},{"maximum":True},{"maximum":0},{"maximum":10,"private":0}):
                with self.assertRaises(ValueError):
                    hformat.encode([row],True)


class ScreenTests(unittest.TestCase):
    def setUp(self):
        self.layout=h.parse(h.descriptor(1))
        self.old={k:(100*k,65535-100*k,0) for k in range(1,11)}
        self.new={k:(65535-k,k,0) for k in range(11,21)}

    def test_packed_manual_bit_vector(self):
        encoded=d.encode(self.layout,{},{20:(0xabcd,0x4567,0)},0x1234)
        self.assertEqual(encoded,[bytes.fromhex("01 01 34 12 29 cd ab 67 45")+bytes(20)])
        self.assertEqual(d.decode(self.layout,encoded)["points"],[(20,1,0xabcd,0x4567,0)])

    def test_cover_all_counts_on_either_side_of_fragment_boundary(self):
        for n in range(11):
            now={i:self.old[i] for i in range(1,n+1)}
            down=d.encode(self.layout,{},now,65535)
            up=d.encode(self.layout,now,{},0)
            for rows in (down,up):
                self.assertEqual([p[1] for p in rows],[n,0] if n>5 else [n])
                self.assertTrue(all(len(p)==29 for p in rows))
            self.assertEqual(d.decode(self.layout,down,{})["active"],n)
            end=d.decode(self.layout,up,now)
            self.assertEqual((end["active"],end["count"],end["scan_tick"]),(0,n,0))
            self.assertEqual(end["points"],[(k,0,*now[k]) for k in now])

    def test_full_turnover_and_partial_survivor(self):
        for n in range(11):
            settled={**dict(list(self.old.items())[:n]),**dict(list(self.new.items())[:10-n])}
            packets=d.encode(self.layout,self.old,settled,245)
            self.assertEqual([p[1] for p in packets],[10,0] if n==10 else [10,0,10,0])
            decoded=d.decode(self.layout,packets,self.old,settled)
            self.assertEqual((decoded["count"],decoded["active"]),(20-n,10))
            self.assertEqual(len({p[0] for p in decoded["points"]}),20-n)
            self.assertEqual(decoded["groups"],1 if n==10 else 2)

    def test_count_is_reported_records_and_release_last_position(self):
        old={1:(10,20,0),2:(30,40,0)}
        current={1:(0,1,0),3:(100,0,0)}
        packet=d.encode(self.layout,old,current,16)
        self.assertEqual(packet[0][1],3)
        self.assertEqual(d.decode(self.layout,packet,old)["points"],
                         [(2,0,30,40,0),(1,1,0,1,0),(3,1,100,0,0)])
        with self.assertRaisesRegex(ValueError,"transition"):
            d.decode(self.layout,packet,{2:(31,40,0)})

    def test_reject_missing_wrong_duplicate_reversed_fragment(self):
        a,b=d.encode(self.layout,{},self.old,538)
        changed_time=b[:2]+bytes(2)+b[4:]
        for packet in ([],[a],[b],[b,a],[a,a],[a,b,b],[a,changed_time],
                       [a,b[:1]+bytes([1])+b[2:]],[a,b[:4]+a[4:]],[a[:-1],b],
                       [a,b+bytes(1)],[a,bytes(29)],[a,b]*3):
            with self.assertRaises(ValueError):
                d.decode(self.layout,packet)

    def test_whole_missing_second_group_requires_external_snapshot(self):
        packets=d.encode(self.layout,self.old,self.new,50)
        first_only=packets[:2]
        # A complete all-UP group is legal by itself. No transport is present.
        self.assertEqual(d.decode(self.layout,first_only,self.old)["active"],0)
        with self.assertRaisesRegex(ValueError,"source_snapshot"):
            d.decode(self.layout,first_only,self.old,self.new)

    def test_persistent_finger_must_match_both_groups(self):
        latest={**dict(list(self.old.items())[:1]),**dict(list(self.new.items())[:9])}
        packets=d.encode(self.layout,self.old,latest,20)
        changed=bytearray(packets[2])
        changed[5]^=1
        packets[2]=bytes(changed)
        with self.assertRaisesRegex(ValueError,"transition"):
            d.decode(self.layout,packets,self.old)

    def test_unused_slots_reserved_id_and_lift_validation(self):
        packet=d.encode(self.layout,{},{1:(1,2,0)},1)[0]
        for index,value in ((0,2),(1,0),(1,11),(4,0),(4,1),(4,43),(4,65),(4,129),(9,1),(28,1)):
            bad=bytearray(packet)
            bad[index]=value
            with self.assertRaises(ValueError):
                d.decode(self.layout,[bytes(bad)])
        with self.assertRaisesRegex(ValueError,"transition"):
            d.decode(self.layout,d.encode(self.layout,{}, {},0),self.old)

    def test_ids_and_coordinates_reject_wrap_and_bool(self):
        for key,point in ((0,(0,0,0)),(21,(0,0,0)),(True,(0,0,0)),(1,(-1,0,0)),(2,(65536,0,0)),
                          (3,(0,65536,0)),(4,(0,0,1)),(5,(True,1,0)),(6,(0,0))):
            with self.assertRaises(ValueError):
                d.encode(self.layout,{},{key:point},0)
        for tick in (-1,65536,False,0.0):
            with self.assertRaises(ValueError):
                d.encode(self.layout,{},{},tick)
        with self.assertRaises(ValueError):
            d.encode(self.layout,{},{**self.old,**self.new},0)
        with self.assertRaises(ValueError):
            d.encode(self.layout,{},{},0,1)

    def test_rotation_corners_and_normalization(self):
        for angle in (0,90,180,270):
            for row,col in itertools.product((0,50),(0,75)):
                tracker=d.thp.Tracker(d.thp.Tuning(angle,100,1,1,150))
                report=tracker.frame(1,[[row,col,250]])
                active=d.screen_state({},report)
                x,y=col//75*65535,row//50*65535
                for _ in range(angle//90):
                    x,y=65535-y,x
                self.assertEqual(active,{1:(x,y,0)})
                decoded=d.decode(self.layout,d.encode(self.layout,{},active,255),{})
                self.assertEqual(decoded["points"],[(1,1,x,y,0)])

    def test_missing_phases_and_forged_coordinates(self):
        tracker=d.thp.Tracker(d.thp.Tuning(0,100,1,1,150))
        down=tracker.frame(1,[[0,0,250]])
        old=d.screen_state({},down)
        held=tracker.frame(2,[[0,0,250]])
        moved=tracker.frame(3,[[0,1,250]])
        new=d.screen_state(old,moved)
        up=tracker.frame(4,[])
        self.assertEqual(d.screen_state(new,up),{})
        for before,report,item in (({},down,{"phase":"hold"}),(old,held,{"phase":"move"}),
                                   (old,held,{"phase":"down"}),(old,moved,{"phase":"hold"}),
                                   (old,moved,{"x_absolute":False}),(new,up,{"touching":True})):
            bad=deepcopy(report)
            bad["events"][0].update(item)
            with self.assertRaises(ValueError):
                d.screen_state(before,bad)
        with self.assertRaises(ValueError):
            d.screen_state(new,{**up,"events":[]})
        with self.assertRaises(ValueError):
            d.screen_state({}, {**down,"events":down["events"]*2})


class PadTests(unittest.TestCase):
    def setUp(self):
        self.layout=h.parse(h.descriptor(2))

    def test_two_unaligned_12_bit_axes(self):
        packet=d.encode(self.layout,{},{255:(0xe63,0x87f,0xacf1)},65535,3)[0]
        self.assertEqual(packet,bytes.fromhex("03 01 ff ff 03 01 ff 63 fe 87 f1 ac")+bytes(14))
        self.assertEqual(d.decode(self.layout,[packet])["points"],[(255,1,3683,2175,44273)])

    def test_origin_id_zero_lift_distinguished_by_count(self):
        old={0:(0,0,0)}
        up=d.encode(self.layout,old,{},100)
        empty=d.encode(self.layout,{},{},100)
        self.assertEqual(up[0][2:],empty[0][2:])
        self.assertEqual((up[0][1],empty[0][1]),(1,0))
        self.assertEqual(d.decode(self.layout,up,old)["points"],[(0,0,0,0,0)])

    def test_pressure_clears_on_up_and_not_on_hold(self):
        old={7:(1,2,400),8:(3,4,500)}
        now={8:(3,4,500)}
        packets=d.encode(self.layout,old,now,400,1)
        decoded=d.decode(self.layout,packets,old)
        self.assertEqual(decoded["points"],[(7,0,1,2,0),(8,1,3,4,500)])
        bad=bytearray(packets[0])
        bad[10]=1
        with self.assertRaises(ValueError):
            d.decode(self.layout,[bytes(bad)])

    def test_pad_all_slots_and_buttons(self):
        old={i:(i,i,100+i) for i in range(3)}
        now={255-i:(i,i,i) for i in range(3)}
        for buttons in range(4):
            packets=d.encode(self.layout,old,now,65535,buttons)
            self.assertEqual([row[1] for row in packets],[3,3])
            result=d.decode(self.layout,packets,old)
            self.assertEqual((result["count"],result["active"],result["buttons"]),(6,3,buttons))
            changed=bytearray(packets[1])
            changed[4]^=1
            with self.assertRaises(ValueError):
                d.decode(self.layout,[packets[0],bytes(changed)])

    def test_pad_empty_with_buttons_and_reject_invalid_flags(self):
        self.assertEqual(d.decode(self.layout,d.encode(self.layout,{},{},12,2))["buttons"],2)
        for raw in ((0,0,0,65536),(0,3684,0,0),(0,0,2176,0),(256,0,0,0),(True,1,2,3)):
            with self.assertRaises(ValueError):
                d.pad_state(d.pogo.State(linked=1,fingers=(raw,)))
        for state in (d.pogo.State(linked=0,pad_buttons=1),d.pogo.State(linked=1,covered=1,pad_buttons=1),
                      d.pogo.State(linked=2),d.pogo.State(linked=True),d.pogo.State(pad_buttons=4),
                      d.pogo.State(linked=1,fingers=((0,1,2,3),(0,1,2,3)))):
            with self.assertRaises(ValueError):
                d.pad_state(state)

    def test_existing_rx68_drop_signal_lifts_last_point(self):
        states=list(d.cover_states())
        self.assertEqual(states[3][1],"transport_error")
        before=d.pad_state(states[2][0])
        after=d.pad_state(states[3][0])
        self.assertEqual((before,after),({3:(640,920,24)},{}))
        transition=d.decode(self.layout,d.encode(self.layout,before,after,42),before)
        self.assertEqual(transition["points"],[(3,0,640,920,0)])
        self.assertEqual(transition["buttons"],0)

    def test_decoder_detects_range_and_constant_violations(self):
        data=d.encode(self.layout,{},{1:(0,0,0)},0)[0]
        for field,bad in ((4,4),(5,3),(9,136),(1,4),(25,1)):
            modified=bytearray(data)
            modified[field]=bad
            with self.assertRaises(ValueError):
                d.decode(self.layout,[bytes(modified)])
        x=bytearray(data)
        x[7:9]=bytes.fromhex("640e")
        with self.assertRaises(ValueError):
            d.decode(self.layout,[bytes(x)])


class ReplayTests(unittest.TestCase):
    def test_replay_never_promotes_to_real_input(self):
        out=d.suite()
        self.assertEqual(out["kind"],"synthetic")
        self.assertFalse(any(out[k] for k in ("darwin_hid_live","driver_registered","device_io",
                                              "device_verified","gesture_verified","system_input_events")))
        self.assertIsNone(out["actual_scan_rate_hz"])
        self.assertIsNone(out["physical_dimensions_mm"])
        for which,peak,events in (("touchscreen",10,20),("touchpad",3,6)):
            counter=out[which]["counts"]
            self.assertEqual((counter["peak_active"],counter["peak_records"]),(peak,events))
            self.assertEqual(counter["released"],counter["new"])
            self.assertGreater(counter["two_groups"],0)

    def test_deterministic_multi_frame_replay(self):
        rng=random.Random(713)
        for kind in (1,2):
            layout=h.parse(h.descriptor(kind))
            prior={}
            lifetime=Counter()
            for n in range(300):
                size=rng.randrange(h.LIMITS[kind]+1)
                if kind==1:
                    now={k:(rng.randrange(65536),rng.randrange(65536),0)
                         for k in rng.sample(range(1,21),size)}
                else:
                    now={k:(rng.randrange(3684),rng.randrange(2176),rng.randrange(65536))
                         for k in rng.sample(range(256),size)}
                if n==299:
                    now={}
                packets=d.encode(layout,prior,now,n)
                out=d.decode(layout,packets,prior,now)
                self.assertEqual(len(packets),sum(max(1,(len(g)+h.PACKED[kind]-1)//h.PACKED[kind]) for g in d.groups(kind,prior,now)))
                for key,tip,x,y,pressure in out["points"]:
                    if tip:
                        self.assertEqual(now[key],(x,y,pressure))
                        lifetime[key]+=int(key not in prior)
                    else:
                        self.assertEqual(prior[key][:2],(x,y))
                        lifetime[key]-=1
                self.assertEqual({k for k,v in lifetime.items() if v},set(now))
                prior=now
            self.assertFalse(any(lifetime.values()))

    def test_profiles_cannot_be_interchanged(self):
        screen,pad=[h.parse(h.descriptor(k)) for k in (1,2)]
        for source,target in ((screen,pad),(pad,screen)):
            with self.assertRaises(ValueError):
                d.decode(target,d.encode(source,{},{},0))


if __name__=="__main__":
    unittest.main()
