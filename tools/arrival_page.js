"use strict";
const spec = @@SPEC@@;
const el = id => document.getElementById(id);
const versionOK = new RegExp("^(?:" + spec.pattern + ")$");
const ids = Object.keys(spec.allowed);
const inputs = ids.concat("hyperos_build");
function readFields() {
  const obj = {schema: spec.schema, kind: "manual"};
  for (const key of ids) {
    const text = el(key).value;
    if (text === "") obj[key] = null;
    else {
      obj[key] = spec.allowed[key].find(v => String(v) === text);
      if (obj[key] === undefined) return null;
    }
  }
  const value = el("hyperos_build").value;
  if (value.length && (!versionOK.test(value) || /[\r\n]/.test(value))) return null;
  obj.hyperos_build = value || null;
  return obj;
}
function refresh() {
  const doc = readFields();
  const core = Object.keys(spec.wanted);
  const fields = core.concat("hyperos_build");
  const count = fields.filter(k => el(k).value !== "").length;
  const diff = core.some(k => el(k).value !== "" && el(k).value !== String(spec.wanted[k]));
  const status = !doc ? "invalid" : diff ? "different-product" :
    count === fields.length ? "matching-labels" : "incomplete";
  const messages = {
    "invalid": ["请检查版本格式", "仅填写系统版本号，无法确认时留空。请勿输入序列号或账号。"],
    "different-product": ["有规格不一致", "这份工程仅面向小米 Pad 7 Ultra 12 GB + 512 GB。请复核产品名与标称容量。"],
    "matching-labels": ["产品规格相符", "版本号格式已核对。仍需查证 O80 板号与实际固件，不能据此启动系统。"],
    "incomplete": ["等待核对", "不确定的项目可以留空。请保持设备原样，无需接入电脑。"]
  };
  el("state").dataset.state = status;
  el("stage").textContent = messages[status][0];
  el("why").textContent = messages[status][1];
  el("count").textContent = count + " / 4";
  el("progress").value = count;
  el("hyperos_build").setAttribute("aria-invalid", String(!doc));
  el("extra").textContent = el("expansion").value === "on" ?
    "只记录左侧的实体容量。例如 12 + 4 GB 按 12 GB 填。" : "内存扩展和剩余存储容量都不计入规格。";
  el("cableNote").textContent = el("cable").value === "usb-a-to-c" ?
    "请单独记录 A 口和线材，不能据此推断 USB-C PD 或 PPS。" :
    "接口外形和铭牌功率无法证明已经协商出实际档位。";
  el("summary").textContent = doc && count ? JSON.stringify(doc, null, 2) :
    "这里只预览核对项。缺失字段保留为空，不会自动保存。";
}
for (const key of inputs) el(key).addEventListener(key === "hyperos_build" ? "input" : "change", refresh);
function clearFields() {
  for (const key of inputs) el(key).value = "";
  refresh();
}
el("clear").addEventListener("click", clearFields);
window.addEventListener("pageshow", clearFields);
clearFields();
