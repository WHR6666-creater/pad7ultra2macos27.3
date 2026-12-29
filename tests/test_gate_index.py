"""Regression for interrupted host runs leaving a synthetic latest pointer."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from tools import os_gate as gate


class TargetIndex(unittest.TestCase):
    def test_simulation_never_replaces_release(self):
        fixtures=Path(__file__).resolve().parents[1]/"fixtures/os"
        with tempfile.TemporaryDirectory() as td, patch.object(gate,"PROJECT_REPORT",Path(td)):
            out=Path(td)
            current=out/"latest.json"
            current.write_bytes(b'{"kind":"candidate","status":"blocked"}')
            old=current.read_bytes()
            manifest=fixtures/"synthetic-manifest.json"
            abi=fixtures/"synthetic-abi.json"
            for path,status in ((fixtures/"synthetic-SystemVersion.plist","matched"),
                                (out/"missing.plist","blocked")):
                x=gate.run(manifest,path,abi,out)
                self.assertEqual(x["status"],status)
                index=json.loads((out/"latest-synthetic.json").read_text("utf8"))
                self.assertEqual(index["kind"],"synthetic")
                self.assertFalse(index["device_verified"])
                self.assertEqual(index["status"],status)
                self.assertTrue((out/index["report"]).is_file())
                self.assertEqual(current.read_bytes(),old)
