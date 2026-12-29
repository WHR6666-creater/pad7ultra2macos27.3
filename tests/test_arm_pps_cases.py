"""Offline ARM PPS vector contract. No compiler, repository cache or board library."""
import ctypes as ct
import hashlib
import json
import struct
import unittest

from tools import arm_pps_cases as cases


class MockFunction:
    def __init__(self,library,name):
        self.library=library
        self.name=name
        self.argtypes=None
        self.restype=ct.c_int

    def __call__(self,*params):
        name,args,result,out=next(self.library.expected)
        if name!=self.name or len(params)!=len(args):
            raise AssertionError("host shape")
        for actual,source in zip(params,args):
            if type(source) is int:
                if source!=(0 if actual is None else actual):
                    raise AssertionError("host scalar")
            elif bytes(actual)!=source:
                raise AssertionError("host block")
        if out is not None:
            params[1][:]=struct.unpack("<5I",out)
        if self.library.fault=="host-write" and name==cases.PPS:
            params[1][0]^=1
        if self.library.fault=="host-output" and out is not None:
            params[1][2]^=1
        return result


class MockLibrary:
    def __init__(self,fault=None):
        self.fault=fault
        self.expected=iter(cases.vectors())
        for name in cases.SIGNATURES:
            setattr(self,name,MockFunction(self,name))


class Backend:
    def __init__(self,fault=None):
        self.fault=fault
        self.expected=iter(cases.vectors())
        self.blocks=[]

    def __call__(self,name,*args):
        reference,expected,code,out=next(self.expected)
        if name!=reference or args!=expected or len(args)>8:
            raise AssertionError("target signature")
        for item,kind in zip(args,cases.SIGNATURES[name][1]):
            if kind is cases.U:
                if type(item) is not int or not 0<=item<=0xffffffff:
                    raise AssertionError("register")
            elif type(item) in (bytes,bytearray):
                if not 0<len(item)<=32 or len(item)%4:
                    raise AssertionError("bounded memory")
                self.blocks.append(item)
            elif type(item) is not int or item!=0:
                raise AssertionError("pointer")
        if out is not None:
            if type(args[1]) is not bytearray or len(args[1])!=20:
                raise AssertionError("output size")
            args[1][:]=out
            if self.fault=="target-output":
                args[1][-1]^=1
        if self.fault=="target-register":
            return code^1
        return code if self.fault=="signed" else code & 0xffffffff


class ArmPowerCases(unittest.TestCase):
    def test_exact_original_in_memory_fixtures(self):
        # Hash of canonical integers read independently from the preexisting
        # full/reduced tables and the 18 saved rows, in fixture order.
        payload=json.dumps([cases.SOURCE,cases.REDUCED,cases.SAVED],separators=(",",":")).encode()
        self.assertEqual(hashlib.sha256(payload).hexdigest(),
                         "a28e5a4dfeb685788f1176d02c02b1e77c55083d786f5f15caa3e26a1940e004")
        self.assertEqual(len({(k,mv,ma) for k,_,mv,ma,_ in cases.SAVED}),18)
        self.assertEqual(sum(kind==1 for kind,*_ in cases.SAVED),7)
        for kind,index,mv,ma,stored in cases.SAVED:
            self.assertEqual(stored>>28,index)
            offer=cases.SOURCE[index-1]
            if kind==1:
                self.assertEqual(offer>>30,0)
                self.assertEqual((offer>>10&1023)*50,mv)
                self.assertEqual((stored>>10&1023)*10,ma)
                self.assertEqual((stored&1023)*10,ma)
            else:
                self.assertEqual(offer>>28,12)
                self.assertEqual((stored>>9&2047)*20,mv)
                self.assertEqual((stored&127)*50,ma)

    def test_bounded_arguments_and_callbacks(self):
        host=MockLibrary()
        evaluator=Backend()
        stats=cases.run(evaluator,host)
        self.assertEqual(stats["cases"],379)
        self.assertEqual(sum(stats[name] for name in cases.SIGNATURES),stats["cases"])
        self.assertEqual((stats["output_blocks"],stats["null_arguments"],stats["invalid"]),(34,7,121))
        self.assertEqual((stats["consistent_contracts"],stats["denied_contracts"]),(56,122))
        self.assertTrue(all(type(n) is int and n>0 for n in stats.values()))
        self.assertIsNone(next(evaluator.expected,None))
        self.assertIsNone(next(host.expected,None))
        self.assertEqual(len(evaluator.blocks),len(set(map(id,evaluator.blocks))))
        for name in cases.SIGNATURES:
            self.assertIsNone(getattr(host,name).argtypes)
            self.assertIs(getattr(host,name).restype,ct.c_int)

    def test_signed_and_unsigned_registers(self):
        self.assertEqual(cases.run(Backend(),MockLibrary()),cases.run(Backend("signed"),MockLibrary()))

    def test_all_result_bytes_and_inputs_checked(self):
        for fault,reason in (("target-output","target result"),("target-register","target result"),
                             ("host-output","host reference"),("host-write","modified input")):
            lib=MockLibrary(fault)
            with self.subTest(fault=fault),self.assertRaisesRegex(AssertionError,reason):
                cases.run(Backend(fault),lib)
            self.assertTrue(all(getattr(lib,name).argtypes is None for name in cases.SIGNATURES))

    def test_zeroed_unsupported_and_invalid_offer_output(self):
        outcomes=set()
        for name,(word,dst),rc,expected in cases.decode_vectors():
            self.assertEqual(name,cases.DECODE)
            outcomes.add(rc)
            if dst==0:
                self.assertEqual((rc,expected),(-1,None))
                continue
            self.assertEqual(dst,bytearray([165]*20))
            if rc!=1:
                self.assertEqual(expected,bytes(20))
            elif word==cases.LIMITED:
                self.assertEqual(struct.unpack("<5I",expected),(2,3400,21000,3250,1))
            elif word==cases.SINK5:
                self.assertEqual(struct.unpack("<5I",expected),(1,5000,5000,2000,0))
        self.assertEqual(outcomes,{-1,0,1})

    def test_saved_rows_and_policy_intersection(self):
        positives=set()
        for name,(data,n,stored,index,kind,trace),code,output in cases.contract_vectors():
            self.assertEqual(name,cases.CONTRACT)
            self.assertIsNone(output)
            if data!=0:
                self.assertGreaterEqual(len(data),4*n)
            if trace==0 or data==0:
                self.assertEqual(code,-1)
            elif not code and data==cases.words(cases.SOURCE):
                cable,marker,pdp,mv,ma=struct.unpack("<5I",trace)
                self.assertTrue(ma<=cable and (ma<=3000 or marker==1))
                self.assertLessEqual(mv*ma,pdp*1000)
                positives.add((kind,index,mv,ma,stored))
        self.assertEqual(positives,set(cases.SAVED))
        lookup={args:code for _,args,code,_ in cases.overlap_vectors()}
        base=(cases.SOURCE[0],cases.SINK5)
        self.assertEqual(lookup[base+(5500,3000)],2000)
        self.assertEqual(lookup[base+(5501,3000)],0)
        self.assertEqual(lookup[base+(5000,1)],1)
        self.assertEqual(lookup[base+(5500,3001)],0)

    def test_combined_pps_mismatch_bits(self):
        observations={args:code for _,args,code,_ in cases.point_vectors()}
        self.assertEqual(observations[cases.LIMITED,cases.words((0,0,0,21000,5000))],2|4|16|32)
        self.assertEqual(observations[cases.LIMITED,cases.words((3000,0,60000,21000,5000))],2|8|16|64)
        self.assertEqual(observations[cases.SOURCE[5],cases.words((5000,1,65000,12000,5000))],2)
        self.assertEqual(observations[cases.SOURCE[5],cases.words(cases.BASE)],0)
        self.assertEqual(observations[cases.SOURCE[4],cases.words(cases.BASE)],1)


if __name__=="__main__":
    unittest.main()
