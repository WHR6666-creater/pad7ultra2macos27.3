import json,unittest
from tools import catalog as c
from tools.upstream import resolve,pins,cleanpath
class Catalog(unittest.TestCase):
    def test_catalog(self):
        counts,p0=c.catalog()
        self.assertEqual(counts["unique"],170)
        self.assertEqual(len(p0),9)
        self.assertEqual(len([p for i in p0.values() for p in pins(i)]),10)

    def test_bad_entries(self):
        for k,v in [("slug","foo/../bar"),("url","http://example.org"),("priority","Lead"),
                    ("reference_points",[{"ref":"refs/tags/../x"}]),("reference_points",[{"sha":"4"*39}]),
                    ("first_pass","skip"),("inspect",["../other"])]:
            d=json.loads(c.CAT.read_text("utf8"))
            d["repositories"][0][k]=v
            with self.subTest(k=k), self.assertRaises(ValueError): c.validate(d)

    def test_duplicate_casefold(self):
        d=json.loads(c.CAT.read_text("utf8"))
        d["repositories"][1]["slug"]=d["repositories"][0]["slug"].upper()
        with self.assertRaisesRegex(ValueError,"duplicate"): c.validate(d)

    def test_annotated_tag_and_files(self):
        ref="refs/tags/v0"
        self.assertEqual(resolve("a"*40+"\t"+ref+"\n"+"b"*40+"\t"+ref+"^{}",ref),("b"*40,"a"*40))
        with self.assertRaises(ValueError):resolve("",ref)
        for p in ["../../x.c","/tmp/test.c","foo/.git/file.c","source.img","kernel.ipsw","source.zip","payload.fd"]:
            with self.assertRaises(ValueError):cleanpath(p)
