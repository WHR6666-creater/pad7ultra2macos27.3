"""Optional local render of an internally generated file with an isolated browser profile."""

import argparse, os, subprocess, tempfile, html
from pathlib import Path

if __package__:
    from . import arrival as ar
else:
    import arrival as ar


PROBE = """
{
let step=0;
const check = ok => { window.parent.document.documentElement.dataset.step=String(++step); if (!ok) throw Error("local preview check"); };
const state = () => el("state").dataset.state;
function set(key,value) {
  el(key).value=value;
  el(key).dispatchEvent(new Event(key==="hyperos_build" ? "input" : "change"));
}
check(state()==="incomplete");
set("product","other");
check(state()==="different-product");
set("product","Xiaomi Pad 7 Ultra");
set("physical_ram_gb","16");
check(state()==="different-product");
set("physical_ram_gb","12");
set("storage_gb","512");
set("expansion","on");
check(state()==="incomplete");
set("hyperos_build","wrong");
check(state()==="invalid" && !el("summary").textContent.includes("wrong"));
set("hyperos_build","OS1.0.0.0.EXAMPLE");
check(state()==="matching-labels" && readFields().physical_ram_gb===12);
set("adapter","HW-200500C02");
set("cable","usb-a-to-c");
check(el("cableNote").textContent.includes("A 口"));
set("storage_gb","256");
check(state()==="different-product");
el("clear").click();
check(state()==="incomplete" && el("count").textContent==="0 / 4");
const root=document.documentElement;
window.parent.document.documentElement.dataset.size=[root.scrollWidth,innerWidth,root.scrollHeight,innerHeight].join("x");
check(root.scrollWidth<=innerWidth && root.scrollHeight<=innerHeight);
window.parent.document.documentElement.dataset.testResult="passed-at-"+innerWidth;
}
"""


def sha(data):
    return ar.base64.b64encode(ar.hashlib.sha256(data.encode("utf8")).digest()).decode("ascii")


MEMORY_PROBE = """
{
let step=0;
const check = ok=>{window.parent.document.documentElement.dataset.step=String(++step); if(!ok) throw Error("offline page test");};
check(el("amount").textContent==="9.308 GiB");
check(el("decimal").textContent.includes("9.994 GB"));
const meter = document.querySelector(".meter").getBoundingClientRect();
Array.from(document.querySelectorAll(".ticks span")).slice(1,5).forEach((elem,i)=>{
   const box=elem.getBoundingClientRect();
   check(Math.abs(box.left+box.width/2-meter.left-(i+1)*meter.width/5)<1);
});
for (const mode of [4,16]) {
  el("page"+mode).click();
  check(el("page"+mode).getAttribute("aria-pressed")==="true");
  for (let mask=0;mask<16;mask++) {
    for (let cap=1;cap<=4;cap++) {
      checkboxes.forEach((node,i)=>{node.checked=!!(mask&(1<<i));node.dispatchEvent(new Event("change"));});
      el("slots").value=String(cap);
      el("slots").dispatchEvent(new Event("change"));
      const s=[236,312.5,679.9375,303].filter((q,i)=>mask&(1<<i)).sort((a,b)=>b-a).slice(0,cap);
      const expect=(mode===4?8388599808:8388591616)+s.reduce((z,x)=>z+x*1048576,0);
      check(el("bytes").textContent===expect.toLocaleString("en-US")+" 字节");
      check(el("decimal").textContent.includes((expect/1e9).toFixed(3)+" GB"));
      check(el("amount").textContent===(expect/1073741824).toFixed(3)+" GiB");
      check(checkboxes.filter(n=>n.parentElement.dataset.included==="yes").length===s.length);
    }
  }
}
el("only").click();
check(el("low").textContent==="0 MiB");
el("reset").click();
check(el("bytes").textContent==="9,994,420,224 字节");
const root=document.documentElement;
window.parent.document.documentElement.dataset.size=[root.scrollWidth,innerWidth,root.scrollHeight,innerHeight].join("x");
check(root.scrollWidth<=innerWidth && root.scrollHeight<=innerHeight);
window.parent.document.documentElement.dataset.testResult="passed-at-"+innerWidth;
}
"""


def run(memory=False):
    if memory:
        if __package__:
            from . import memory_lab as content
        else:
            import memory_lab as content
    else:
        content = ar
    HOME = ar.ROOT / "build" / ("budget-preview" if memory else "arrival-preview")
    sizes_to_check = (
        ((1220, 1110), (824, 1300), (390, 1900))
        if memory
        else ((1220, 1140), (824, 1380), (390, 2420))
    )
    data = (content.OUT / "index.html").read_bytes()
    ar.need(data == content.html(), "page_drift")
    HOME.mkdir(exist_ok=True, parents=True)
    txt = data.decode("utf8")
    original = txt.split("<script>")[1].split("</script>")[0]
    ar.need(sha(original) in txt, "original_csp")
    test_block = original + "\n" + (MEMORY_PROBE if memory else PROBE)
    preview = txt.replace(sha(original), sha(test_block)).replace(
        "<script>" + original, "<script>" + test_block
    )
    page = HOME / "probe.html"
    page.write_bytes(preview.encode("utf8"))
    candidates = [
        Path(os.environ["ProgramFiles"]) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ["ProgramFiles(x86)"]) / "Microsoft/Edge/Application/msedge.exe",
    ]
    chrome = next(path for path in candidates if path.is_file())
    sizes = []
    with tempfile.TemporaryDirectory(dir=HOME, prefix="empty-") as tmp:

        def chromium(flags, path):
            args = [
                str(chrome),
                "--headless",
                "--disable-background-networking",
                "--disable-component-update",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-sync",
                "--disable-extensions",
                "--disable-gpu",
                "--hide-scrollbars",
                "--force-device-scale-factor=1",
                "--no-proxy-server",
                "--host-resolver-rules=MAP * ~NOTFOUND",
                "--user-data-dir=" + tmp,
                "--disable-breakpad",
                "--disable-crash-reporter",
                "--window-size=" + str(width + 22) + "," + str(height + 154),
            ]
            p = subprocess.run(
                [*args, *flags, path.as_uri()],
                capture_output=True,
                cwd=HOME,
                timeout=30,
                env=dict(os.environ, TEMP=tmp, TMP=tmp),
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            ar.need(p.returncode == 0, "local_render")
            return p.stdout.decode("utf8", "replace")

        for width, height in sizes_to_check:
            # A child viewport gives an exact CSS width on hosts where Chrome
            # imposes a larger minimum size on its headless outer window.
            def frame(body, name):
                html_file = HOME / (name + ".html")
                document = '<meta charset="utf-8"><style>body{margin:0}iframe{border:0;display:block}</style>'
                document += f'<iframe width="{width}" height="{height}" srcdoc="{html.escape(body,quote=True)}"></iframe>'
                html_file.write_bytes(document.encode("utf8"))
                return html_file

            sample = frame(preview, "width-probe")
            dom = chromium(["--dump-dom"], sample)
            match = ar.re.search(r'data-test-result="passed-at-([0-9]+)"', dom)
            if not match:
                print(dom[:260], dom[dom.find('id="state"') : dom.find('id="state"') + 110])
            print(dom[:128])
            capture = HOME / f"width-{width}.png"
            chromium(["--screenshot=" + str(capture)], frame(txt, "width-view"))
            ar.need(capture.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", "screenshot")
            ar.need(match and int(match[1]) == width, "state_or_size_" + str(width))
            sizes.append(int(match[1]))
    report = dict(
        device_verified=False,
        scope="memory budget, isolated" if memory else "local checklist, transient empty profile",
        status="host-verified",
        page_sha256=ar.r.digest(data),
        widths=sizes,
        cases_per_width=128 if memory else 8,
        reset=True,
    )
    ar.r.publish(HOME, "preview", report, "# 离线页面检查\n")
    print(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--memory", action="store_true")
    run(parser.parse_args().memory)
