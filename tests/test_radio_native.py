"""Offline MT6639 ownership, record framing and anonymous HID checks."""
from copy import deepcopy
import json
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile
import unittest

from tools import radio_native as r, radio_native_sources as ref
from tools.radio_replay import replay as original


def lab():
    return r.parse_json((r.FIX/"dual-hid.json").read_bytes())


class RecordTests(unittest.TestCase):
    def setUp(self):
        self.doc=lab()

    def test_legacy_sequence_has_identical_results(self):
        old=r.parse_json(r.CORE.read_bytes())
        result=r.replay({**self.doc, **old})
        expected=original(old)
        self.assertEqual(result["rejected"],4)
        self.assertEqual([x["phase"] for x in result["trace"]],[x["phase"] for x in expected["trace"]])
        self.assertEqual([x["holds"] for x in result["trace"]],[x["shared_holds"] for x in expected["trace"]])
        self.assertEqual([x["outcome"] for x in result["trace"]],[x["verdict"] for x in expected["trace"]])

    def test_full_scenario_never_promotes_hardware(self):
        data=deepcopy(self.doc)
        result=r.replay(data)
        self.assertEqual(data,self.doc)
        self.assertEqual(len(result["trace"]),62)
        self.assertEqual(result["rejected"],18)
        self.assertEqual(result["releases"],14)
        self.assertEqual(result["hardware_commands"],0)
        self.assertFalse(result["device_verified"])
        for name in ("negotiated_o80_baud","wifi_verified","bt_keyboard_verified","bt_mouse_verified","wake_verified"):
            self.assertIsNone(result[name])
        self.assertNotIn("data_hex",json.dumps(result))
        self.assertEqual(result["trace"][-1]["phase"],"quarantined")
        self.assertEqual(result["trace"][-1]["dma"],9)
        self.assertEqual(result["trace"][-1]["holds"],2)

    def test_target_and_synthetic_scope(self):
        for key,value in (("board","O81A"),("ProductBuildVersion","26C5035r"),("ram_sku_gb",12.0)):
            with self.assertRaisesRegex(r.Denied,"target"):
                r.replay({**self.doc,"target":{**self.doc["target"],key:value}})
        for update in ({"kind":"capture"},{"schema_version":True},{"unknown":True},
                       {"target":{}},{"events":[]},{"stream":0},{"stream":True}):
            with self.assertRaises(r.Denied):
                r.replay({**self.doc,**update})
        self.doc["events"][0].pop("expect")
        with self.assertRaisesRegex(r.Denied,"unexpected"):
            r.replay(self.doc)

    def test_events_round_trip_little_endian(self):
        events=self.doc["events"]+[{"op":"fault"}]
        self.assertEqual(set(e["op"] for e in events),set(r.OPS[1:]))
        for idx,item in enumerate(events,1):
            event={k:v for k,v in item.items() if k!="expect"}
            raw=r.encode(event,0x04030201,idx)
            self.assertEqual(len(raw),40)
            self.assertEqual(raw[:4],b"JHR1")
            self.assertEqual(raw[8:12],bytes((1,2,3,4)))
            self.assertEqual(r.decode(raw),(event,0x04030201,idx))
        ticket=0x0123456789abcdef
        frame=r.encode({"op":"timeout","ticket":ticket},r.MAX32,r.MAX32)
        self.assertEqual(frame[16:24],bytes.fromhex("efcdab8967452301"))

    def test_truncation_excess_and_reserved_operands(self):
        raw=r.encode({"op":"start","client":"wifi"},1,1)
        for n in range(len(raw)):
            with self.assertRaisesRegex(r.Denied,"size_or_magic"):
                r.decode(raw[:n])
        with self.assertRaisesRegex(r.Denied,"size_or_magic"):
            r.decode(raw+b"\0")
        for offset in (0,1,2,3,4,5,6,7,16,24,31,32,39):
            broken=bytearray(raw)
            broken[offset]=255
            with self.subTest(offset=offset),self.assertRaises(r.Denied):
                r.decode(bytes(broken))

    def test_bad_data_cannot_coerce_to_flags(self):
        for event in ({"op":"start","client":1},{"op":"ready","client":"bt","ticket":True},
                      {"op":"start","client":"bt","note":"unknown"},
                      {"op":"complete","client":"wifi","ticket":1,"synchronized":1},
                      {"op":"timeout","ticket":-1},{"op":"timeout","ticket":2**64},
                      {"op":"hid_report","client":"bt","ticket":2,"device":"mouse","session":1,
                       "data_hex":"00ff000"},
                      {"op":"hid_attach","client":"wifi","ticket":1,"device":"keyboard"}):
            with self.subTest(event=event), self.assertRaises(r.Denied):
                r.encode(event,1,1)

    def test_uart_candidate_matrix_requires_two_sources(self):
        for host in (*r.BAUD,0,115200):
            for peer in (*r.BAUD,0,115200):
                pair=deepcopy(self.doc["uart"])
                pair["host"]["baud"]=host
                pair["peer"]["baud"]=peer
                self.assertEqual(r.uart_issues(801,pair)==0,host==peer and host in r.BAUD)
        pair=deepcopy(self.doc["uart"])
        pair["host"].update(stream=802,stage="declared",hardware_flow=False,baud=12000000)
        self.assertEqual(r.uart_issues(801,pair),15)
        for value in (True,3.0,"3000000",-1,r.MAX32+1):
            pair["host"]["baud"]=value
            with self.assertRaisesRegex(r.Denied,"uart.record"):
                r.uart_issues(801,pair)

    def test_source_parser_treats_reservations_as_dynamic(self):
        records=[("wifi_mcu_emi",12,"no-map"),("wifi_mem",27,"no-map"),("wifi_page_pool_mem",84,"reusable")]
        text="\n".join(f"{name}: region {{\n alloc-ranges = <0x0 0x0 0x1 0x0>;\n size = <0x0 {n<<20:#x}>;\n {flag};\n}};"
                       for name,n,flag in records)
        data=ref.reservations(text)
        self.assertEqual([data[k]["bytes"] for k,_,_ in records],[12<<20,27<<20,84<<20])
        self.assertTrue(all(row["assigned_pa"] is None for row in data.values()))
        for changed in (text.replace("reusable","no-map"),text.replace("0x1 0x0","0x2 0x0"),text+"\n"+text):
            with self.assertRaises(r.Denied):
                ref.reservations(changed)

    def test_locked_source_and_hash_boundaries(self):
        lock=[{"slug":name,"resolved_sha":pin,
               "files":{path:"a"*64 for src,path,_ in ref.SELECT.values() if src==name}}
              for name,pin in ref.PINS.items()]
        self.assertEqual(len(ref.selected(lock)),9)
        with self.assertRaisesRegex(r.Denied,"source.digest"):
            ref.review(lock,lambda *_: b"unrelated")
        with self.assertRaisesRegex(r.Denied,"source.pin"):
            ref.selected(lock+lock[:1])
        lock[0]["resolved_sha"]="f"*40
        with self.assertRaisesRegex(r.Denied,"source.pin"):
            ref.selected(lock)

    def test_cli_invalidates_old_report(self):
        build=r.ROOT/"build/radio-native"
        build.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=build) as folder:
            out=Path(folder)
            source=out/"test.json"
            source.write_bytes((r.FIX/"dual-hid.json").read_bytes())
            args=[sys.executable,"-B",str(r.ROOT/"tools/radio_native.py"),"--input",str(source),"--out",str(out)]
            subprocess.run(args,check=True,capture_output=True)
            js,md=out/"summary.json",out/"summary.md"
            snapshot=(js.read_bytes(),md.read_bytes())
            r.run_file(source,out)
            self.assertEqual(snapshot,(js.read_bytes(),md.read_bytes()))
            source.write_bytes(b'{"unknown":"do-not-log","unknown":false}')
            bad=subprocess.run(args,capture_output=True)
            self.assertEqual(bad.returncode,2)
            result=json.loads(js.read_bytes())
            self.assertFalse(result["device_verified"])
            self.assertNotIn("trace",result)
            self.assertNotIn(b"do-not-log",bad.stdout+bad.stderr+md.read_bytes()+js.read_bytes())


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.doc=lab()
        self.fresh()

    def fresh(self):
        self.radio=r.Oracle(self.doc["config"],self.doc["stream"],self.doc["uart"])

    def step(self,op,client=None,ticket=None,expect="ok",**kw):
        item={"op":op,**kw}
        if client is not None:
            item["client"]=client
        if ticket is not None:
            item["ticket"]=ticket
        payload=r.encode(item,self.radio.stream,self.radio.position+1)
        before=self.radio.snapshot()
        verdict,result=r.attempt(self.radio,payload)
        self.assertEqual(verdict,expect)
        if expect!="ok":
            self.assertEqual(before,self.radio.snapshot())
            self.assertIsNone(result)
        return result

    def start(self,name):
        t=self.step("start",name)["ticket"]
        self.step("ready",name,t)
        return t

    def dual(self):
        self.assertEqual(self.start("wifi"),1)
        self.assertEqual(self.start("bt"),2)

    def attach(self,name):
        return self.step("hid_attach","bt",2,device=name)["ticket"]

    def packet(self,device,session,payload,expect="ok"):
        return self.step("hid_report","bt",2,expect,device=device,session=session,data_hex=payload)

    def held(self):
        self.dual()
        self.attach("keyboard")
        self.attach("mouse")
        self.packet("keyboard",1,"11003a4500000000")
        self.packet("mouse",2,"1f807fff")

    def test_duplicate_and_wrong_stream_do_not_mutate(self):
        payload=r.encode({"op":"start","client":"wifi"},801,1)
        self.assertEqual(self.radio.feed(payload)["ticket"],1)
        before=self.radio.snapshot()
        for bad in (payload,payload[:-1],r.encode({"op":"fault"},802,2),r.encode({"op":"fault"},801,3)):
            self.assertNotEqual(r.attempt(self.radio,bad)[0],"ok")
            self.assertEqual(before,self.radio.snapshot())

    def test_shared_rail_and_bt_pending_interlock(self):
        self.step("start","bt",expect="bt.standalone_unproven")
        self.step("start","wifi")
        self.step("start","bt",expect="start.busy")
        self.step("ready","wifi",1)
        self.step("start","bt")
        self.step("hid_attach","bt",2,"power.transition",device="mouse")
        self.step("ready","bt",2)
        for client,t in (("wifi",1),("bt",2)):
            self.step("reset",client,t,"reset.peer_active")
        self.step("stop","wifi",1,"power.peer_active")
        self.step("stop","bt",2)
        self.assertEqual(self.radio.snapshot()["shared_holds"],1)
        self.step("stop","wifi",1)
        self.assertEqual(self.radio.snapshot()["phase"],"off")

    def test_uart_cannot_be_inferred_from_board_or_proof_bit(self):
        for key,bad in (("baud",4000000),("stream",900),("stage","boot"),("hardware_flow",False)):
            with self.subTest(key=key):
                self.doc=lab()
                self.doc["uart"]["peer"][key]=bad
                self.fresh()
                self.start("wifi")
                self.step("start","bt",expect="evidence.missing")
        self.doc=lab()
        self.doc["config"]["proofs"].remove("uart_mode")
        self.fresh()
        self.start("wifi")
        self.step("start","bt",expect="evidence.missing")

    def test_lease_alias_and_end_overflow(self):
        for fields in ({"bank":"Bank2"},{"owner":"bt"},{"lease":"shared"},{"size":0},
                       {"pa":65535},{"bus":1048577},{"pa":r.MAX64-8191},{"bus":2**32-8191}):
            self.doc=lab()
            self.doc["config"]["dma"]["payload"].update(fields)
            with self.assertRaises(r.Denied):
                self.fresh()
        self.doc=lab()
        self.doc["config"]["dma"]["payload"].update(pa=r.MAX64-8192,bus=2**32-8192)
        self.fresh()
        self.assertEqual(self.radio.radio.capacity,8192)

    def test_independent_hid_while_dma_blocking_transfer(self):
        self.dual()
        self.attach("mouse")
        self.step("submit","wifi",1,"dma.not_published",length=1,published=False)
        self.step("submit","wifi",1,"dma.length",length=8193,published=True)
        tx=self.step("submit","wifi",1,length=8192,published=True)["ticket"]
        self.step("quiesce",expect="dma.busy")
        self.step("complete","wifi",tx,"dma.not_synchronized",synchronized=False)
        mouse=self.packet("mouse",1,"01807fff")
        self.assertEqual([mouse[k] for k in ("buttons_down","dx","dy","wheel")],[1,-128,127,-1])
        self.assertEqual(self.radio.snapshot()["dma"],tx)
        self.step("complete","wifi",tx,synchronized=True)
        self.step("complete","wifi",tx,"stale.ticket",synchronized=True)

    def test_timeout_latches_holds_dma_and_flushes_controls(self):
        self.held()
        token=self.step("submit","wifi",1,length=1,published=True)["ticket"]
        self.step("timeout",ticket=2,expect="stale.ticket")
        released=self.step("timeout",ticket=token)
        self.assertEqual((released["keys_up"],released["modifiers_up"],released["buttons_up"]),(2049,17,31))
        state=self.radio.snapshot()
        self.assertEqual((state["shared_holds"],state["dma"],state["phase"]),(2,token,"quarantined"))
        self.step("complete","wifi",token,"fault.latched",synchronized=True)
        self.packet("mouse",2,"00000000","fault.latched")

    def test_keyboard_rollover_duplicate_and_non_test_usage(self):
        self.held()
        for bad in ("00003a3a00000000","0000040000000000","00103a0000000000","0000010000000000",
                    "0000460000000000"):
            self.packet("keyboard",1,bad,"hid.packet")
        self.packet("mouse",2,"20000000","hid.packet")
        stable=self.packet("keyboard",1,"1100453a00000000")
        self.assertFalse(any(stable.values()))
        changed=self.packet("keyboard",1,"01003b4500000000")
        self.assertEqual((changed["keys_down"],changed["keys_up"],changed["modifiers_up"]),(2,1,16))

    def test_independent_disconnect_and_generation(self):
        self.held()
        self.step("hid_attach","bt",2,"hid.duplicate",device="keyboard")
        dropped=self.step("hid_detach","bt",2,session=1,device="keyboard")
        self.assertEqual((dropped["keys_up"],dropped["modifiers_up"],dropped["buttons_up"]),(2049,17,0))
        self.assertEqual(self.radio.snapshot()["buttons"],31)
        self.assertEqual(self.attach("keyboard"),3)
        self.packet("keyboard",1,"0000000000000000","hid.stale")
        self.packet("keyboard",3,"00003a0000000000")
        resolved=self.step("stop","bt",2)
        self.assertEqual((resolved["buttons_up"],resolved["keys_up"]),(31,1))
        self.assertEqual(self.start("bt"),3)
        self.step("hid_attach","bt",2,"stale.ticket",device="keyboard")

    def test_sleep_wake_race_and_no_implicit_hid_resume(self):
        for wake_first in (True,False):
            self.fresh()
            self.held()
            self.step("arm","wifi",1)
            self.step("quiesce",expect="wake.incomplete")
            self.step("arm","bt",2)
            delta=self.step("quiesce")
            self.assertEqual(delta["buttons_up"],31)
            self.assertEqual(delta["keys_up"],2049)
            token=delta["ticket"]
            self.packet("mouse",2,"00000000","power.transition")
            self.step("sleep",ticket=token,idle=False,firmware_owns=True,expect="sleep.unconfirmed")
            if not wake_first:
                self.step("sleep",ticket=token,idle=True,firmware_owns=True)
                self.step("submit","wifi",1,"power.transition",length=1,published=True)
            self.step("wake","bt",token)
            if wake_first:
                self.step("sleep",ticket=token,idle=True,firmware_owns=True,expect="sleep.raced")
            self.step("resume",ticket=token,host_owns=True,links_ok=False,expect="resume.unconfirmed")
            self.step("resume",ticket=token,host_owns=True,links_ok=True)
            self.assertEqual(self.radio.snapshot()["armed"],[])
            self.packet("mouse",2,"00000000","hid.stale")
            self.assertEqual(self.attach("mouse"),3)

    def test_random_mouse_and_keyboard_independent_delta_oracle(self):
        self.dual()
        self.attach("keyboard")
        self.attach("mouse")
        keys=set()
        buttons=set()
        rng=random.Random(6639)
        for _ in range(350):
            if rng.getrandbits(1):
                new=set(rng.sample(range(12),rng.randrange(7)))
                data=bytes([0,0]+[k+58 for k in new]).ljust(8,b"\0")
                receipt=self.packet("keyboard",1,data.hex())
                self.assertEqual(receipt["keys_down"],sum(2**k for k in new-keys))
                self.assertEqual(receipt["keys_up"],sum(2**k for k in keys-new))
                keys=new
            else:
                new=set(rng.sample(range(5),rng.randrange(6)))
                delta=[rng.randint(-128,127) for _ in range(3)]
                data=struct.pack("<Bbbb",sum(2**b for b in new),*delta)
                receipt=self.packet("mouse",2,data.hex())
                self.assertEqual(receipt["buttons_down"],sum(2**b for b in new-buttons))
                self.assertEqual(receipt["buttons_up"],sum(2**b for b in buttons-new))
                self.assertEqual([receipt[k] for k in ("dx","dy","wheel")],delta)
                buttons=new


if __name__=="__main__":
    unittest.main()
