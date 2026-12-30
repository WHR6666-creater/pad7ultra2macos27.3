import unittest,json
from tools.board import BOARD,validate
from tools.jinghu_memory import audit
class O80(unittest.TestCase):
    def setUp(self):
        self.draft=json.loads((BOARD/"board.draft.json").read_text("utf8"))
    def test_scope(self):
        self.assertTrue(validate(self.draft))
        self.assertEqual(len(self.draft["items"]),33)
    def test_other_target_never_accepted(self):
        for field,value in (("board","O81A"),("build","26C91"),("bootable",True),("device_verified",True),("ram_sku_gb",12),("storage_sku_gb",512),("ram_sku_gb",16.0)):
            with self.assertRaises(ValueError):validate({**self.draft,field:value})
    def test_guessed_mmio(self):
        self.draft["resources"]["mmio_verified"]=True
        with self.assertRaises(ValueError): validate(self.draft)
    def test_capture_source_binding_required(self):
        doc=json.loads((BOARD.parents[1]/"fixtures/o80-synthetic.json").read_text("utf8"))
        doc.update(kind="capture",capture_id="negative")
        self.assertEqual(audit(doc)["status"],"blocked")
    def test_no_source_confidence_escalation(self):
        self.draft["items"][0]["device_verified"]=True
        with self.assertRaises(ValueError):validate(self.draft)
