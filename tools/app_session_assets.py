"""Check only the three fixed, public samples. No office or PDF reader is launched."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
import re
import stat
from xml.etree import ElementTree as ET
from zipfile import ZipFile

if __package__:
    from . import os_records, app_session_documents as documents
    from .handoff_record_inputs import _local_root
else:
    import os_records
    import app_session_documents as documents
    from handoff_record_inputs import _local_root

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT/"fixtures/app-session"
ASSETS = {"word": "lake.docx", "pdf": "lake.pdf", "workspace": "workspace/notes.txt"}
HASH = {
    "word": "df58bbe77a02f86efafab36637596724104d5f550639ba85b521b91fd30d71da",
    "pdf": "f81da98e190fead201765a6547403eb7b1d0f0a9fbdd848c933550ef90478c62",
    "workspace": "87662767cad04e49bb38dcc1bef25d44e2c5abcf025e6b608f82bcc4598efd5a",
}


def need(ok, code):
    if not ok:
        raise ValueError(code)


def read_local(root, name):
    # No pathname is taken from the JSON file. Reject links and alternate data streams.
    need(name in (*ASSETS.values(), "app-session.json"), "file.name")
    path = _local_root(root)/name
    _local_root(path.parent)
    info = path.lstat()
    need(stat.S_ISREG(info.st_mode) and not getattr(info, "st_file_attributes", 0)
         & stat.FILE_ATTRIBUTE_REPARSE_POINT and 0 < info.st_size <= os_records.MAX_BYTES, "file.kind")
    return os_records.read_bytes(path)


def word_text(raw):
    need(os_records.digest(raw) == HASH["word"], "sample.word")
    with ZipFile(BytesIO(raw)) as package:
        need(not any(name.endswith(".bin") or "vba" in name.lower() for name in package.namelist()),
             "sample.macro")
        for name in package.namelist():
            if name.endswith(".rels"):
                need(all(r.get("TargetMode") != "External" for r in ET.fromstring(package.read(name))),
                     "sample.external")
        root = ET.fromstring(package.read("word/document.xml"))
        styles = ET.fromstring(package.read("word/styles.xml"))
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    need(any(font.get(w+"eastAsia") == "PingFang SC" for font in styles.iter(w+"rFonts")), "sample.font")
    need(len(list(root.iter(w+"tbl"))) == len(list(root.iter(w+"drawing"))) == 3, "sample.chart")
    lines = []
    starts = []
    for p in root.iter(w+"p"):
        if any(b.get(w+"val") not in {"0", "false"} for b in p.iter(w+"pageBreakBefore")):
            starts.append(len(lines))
        line = "".join(t.text or "" for t in p.iter(w+"t"))
        if line:
            lines.append(line)
    need(len(starts) == 2 and all(lines[n] == documents.rows(i)[0] for i, n in enumerate([0, *starts])),
         "sample.breaks")
    need(lines.count("_"*50) == 3 and all(title in lines for title, *_ in documents.PAGES), "sample.text")
    return lines


def audit(folder=FIXTURES):
    raw = {key: read_local(folder, name) for key, name in ASSETS.items()}
    workspace = _local_root(folder)/"workspace"
    need({entry.name for entry in workspace.iterdir()} == {"notes.txt"}, "sample.workspace_extra")
    hashes = {key: os_records.digest(data) for key, data in raw.items()}
    need(hashes == HASH, "sample.mismatch")
    lines = word_text(raw["word"])
    lines[lines.index("_"*50)] = documents.EDIT
    pdf = raw["pdf"]
    need(pdf.startswith(b"%PDF-") and len(re.findall(rb"/Type\s*/Page\b", pdf)) == 3 and
         pdf.count(b"/Subtype /Image") == 3 and b"/ToUnicode" in pdf and b"/FontFile2" in pdf and
         not re.search(rb"/(?:JS|JavaScript|OpenAction|Launch|EmbeddedFile|AcroForm|URI)\b", pdf),
         "sample.pdf")
    need(raw["workspace"].decode("utf-8").splitlines() == [
        documents.TITLE, "清晨 4、7、5", "午后 8、5、3", "傍晚 3、6、9"], "sample.workspace")
    return {"assets_sha256": hashes, "word_page_starts": 3, "pdf_pages": 3,
            "pdf_images": 3, "embedded_cjk": True,
            "edited_text_sha256": os_records.digest("\n".join(lines).encode("utf-8")),
            "edit_sha256": os_records.digest(documents.EDIT.encode("utf-8"))}
