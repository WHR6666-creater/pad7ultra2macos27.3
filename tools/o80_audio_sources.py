"""Read only pinned O80 audio text. No third-party code is compiled or run."""
from collections import Counter
from hashlib import sha1, sha256
import json
import re
import sys

if __package__:
    from . import o80_audio as audio
else:
    import o80_audio as audio
sys.path.append(str(audio.ROOT))
from tools.refresh_20261229 import manifest

ROOT, need = audio.ROOT, audio.require
MI = "MiCode/Xiaomi_Kernel_OpenSource"
LINUX = "ayyy7128/jinghu-linux"
WIN = "ayyy7128/O1-WoA-Drivers"
PINS = {MI: "0b426219a9a24b56c1593ebc84edb8a3f3b897b0",
        LINUX: "592599bcb171bcc1840cb4dfe0aa0816c29fdad2",
        WIN: "b3fec281e2fbdb24ae8d24b7b5734ba7933235fc"}
DTS = "xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_audio_overlay.dtsi"
CFG = "rootfs-overlay/etc/pipewire/pipewire.conf.d/50-jinghu-speaker.conf"
SVC = "rootfs-overlay/etc/systemd/system/jinghu-audio-init.service"
INIT = "rootfs-overlay/usr/local/bin/jinghu-audio-init.sh"
PORT = "drivers/audio/o1audio_portcls.h"
SMART = "drivers/audio/o1audio_smartpa.h"
REVIEWED = {
    (MI, DTS): "abd1f7d71e1aae1ff4d52a68aaa2f04d9face0de0dea223e73fa198433bf0b76",
    (LINUX, "README.md"): "0413333ce631aac3a8db6b87e519ef918e0b3ce63afc3ac82742f2d5dd6135eb",
    (WIN, "README.md"): "3fe488d1c31014e8ddcc6b17994b4595fa45d1f41928b11e0dbf439d42b4f74f",
    (LINUX, CFG): "6f89d803579037b689aac827497cdbaa11623fac1812871849512e0f3d751119",
    (LINUX, INIT): "67bb478e4fd6ff4a87fb8c0ed39f4f06705ef29228fe7f4d983e5220178f0ad0",
    (LINUX, SVC): "7f16444613f15850f24e11fee8a5f22033569c841b8781b0a2157d66603bef33",
    (WIN, PORT): "ef5f32e2c2c4f6cc9e3d504841308e761eb5ef76f861a02ff5692a339d4a686d",
    (WIN, SMART): "94d7b65eaff771379a5f8c67ee93ed1f1519baaecd5093392579338b5a79d5e7",
}


def texts():
    base = {r["slug"]: r for r in json.loads((ROOT/"repo-lock.json").read_text("utf8"))}
    data, evidence = {}, []
    for (slug, path), digest in REVIEWED.items():
        pin = PINS[slug]
        lock = base[slug]
        need(lock["resolved_sha"] == pin, "base_revision")
        if path not in lock["files"]:
            lock = json.loads(manifest(slug, pin).read_text("utf8"))
        need(lock["slug"] == slug and lock["resolved_sha"] == pin and
             lock["files"][path] == digest, "source_pin")
        blob = (ROOT/"refs"/slug/pin/path).read_bytes()
        oid = sha1(b"blob "+str(len(blob)).encode()+b"\0"+blob).hexdigest()
        need(sha256(blob).hexdigest() == digest, "source_digest")
        if "blob_ids" in lock:
            need(oid == lock["blob_ids"][path], "git_blob")
        data[slug, path] = blob.decode("utf-8-sig")
        evidence.append(dict(slug=slug, path=path, commit=pin, sha256=digest, git_blob=oid,
                             url=f"https://github.com/{slug}/blob/{pin}/{path}"))
    return data, evidence


def one(text, pattern):
    found = re.findall(pattern, text, re.M)
    need(len(found) == 1, "unexpected_declaration")
    return found[0]


def topology(dts):
    # Narrow parser for this pinned overlay, only root-level &label overrides.
    nodes = list(re.finditer(r"^&(\w+)\s*\{", dts, re.M))
    sections = {n[1]: (1+dts.count("\n", 0, n.start()), dts[n.end():nodes[i+1].start()
                if i+1 < len(nodes) else None]) for i, n in enumerate(nodes)}
    need(len(sections) == len(nodes), "duplicate_override")
    amplifiers = []
    for label, (line, body) in sections.items():
        if 'status = "okay"' not in body or 'compatible = "cirrus,cs35l4' not in body:
            continue
        chip = one(body, r'compatible\s*=\s*"cirrus,(cs35l4[35])";')
        prefix = one(body, r'sound-name-prefix\s*=\s*"([WT][UD][LR])";')
        channel = int(one(body, r'sound-channel\s*=\s*<(\d+)>;'))
        need(one(body, r'bind-product\s*=\s*"(\w+)";') == "jinghu", "wrong_board")
        supply = one(body, r'VA-supply\s*=\s*<&(\w+)>;')
        reset = one(body, r'reset-gpios\s*=\s*<(\&\w+\s+\d+\s+\w+)>;')
        irq = one(body, r'irq-gpio\s*=\s*<(\&\w+\s+\d+\s+\w+)>;')
        amplifiers.append(dict(label=label, line=line, prefix=prefix, chip=chip,
                               sound_channel=channel, supply=supply, reset_ref=reset, irq_ref=irq))
    need(Counter(r["chip"] for r in amplifiers) == {"cs35l43": 4, "cs35l45": 4}
         and len({r["prefix"] for r in amplifiers}) == len({r["irq_ref"] for r in amplifiers}) == 8
         and Counter(r["sound_channel"] for r in amplifiers) == {i: 2 for i in range(4)}
         and len({r["reset_ref"] for r in amplifiers}) == 1
         and {r["supply"] for r in amplifiers} == {"mldo7"}, "amplifier_evidence")
    codec_line, codec = sections["cs47l92"]
    need('bind-product = "jinghu"' in codec and "MICBIAS2 {" in codec, "codec_evidence")
    return dict(amplifier_overrides=amplifiers, sound_channel_is_unique=False,
                reset_reference_shared=True, codec_override=dict(label="cs47l92", line=codec_line,
                  status_from_overlay=None, physical_mic_layout=None))


def linux(cfg, init, service, readme, amps):
    ports = {}
    for body in re.findall(r"args\s*=\s*\{([^{}]+)\}", cfg):
        props = dict(re.findall(r'^\s*([\w.-]+)\s*=\s*"?([^"\s]+)"?', body, re.M))
        role = props["media.class"]
        profile = dict(format=props["audio.format"], rate=int(props["audio.rate"]),
                       channels=int(props["audio.channels"]), position=props["audio.position"],
                       period_frames=int(props["api.alsa.period-size"]), ring_periods=int(props["api.alsa.period-num"]))
        need(profile == audio.GEOMETRY and role not in ports, "linux_geometry")
        ports[role] = dict(profile=profile, declared_path=props["api.alsa.path"],
                           suspend_setting_seconds=int(props["session.suspend-timeout-seconds"]))
    need(set(ports) == {"Audio/Sink", "Audio/Source"} and "jinghu-audio-init.service" in readme and
         "ExecStart=/usr/local/bin/jinghu-audio-init.sh" in service, "linux_linkage")
    names = {name for group in re.findall(r"^for p in ([A-Z ]+);", init, re.M)
             for name in group.split()}
    need(names == {a["prefix"] for a in amps}, "linux_prefixes")
    need("XR_TDM7_RX Mixer XR_media1" in init and "XR_media2 Mixer XR_TDM9_TX" in init and
         "Keep ADSP powered" in init and "adsp_poweroff crash" in init and
         "CS35L43 Woofers" in init and "CS35L45 Tweeters" in init, "linux_topology")
    return dict(frontends=ports, prefixes_match_overlay=True,
                declared_playback=["XR_media1", "XR_TDM7_RX"],
                declared_capture=["XR_TDM9_TX", "XR_media2"],
                init_mentions_adsp_keep_powered=True, power_down_verified=False,
                real_standby_watts=None, mixer_success_verified=False)


def windows(port, smart, readme):
    stream = {field: int(one(smart, r"si->strm_info\."+field+r"\s*=\s*(\d+)u;"))
              for field in ("sample_rate", "channels", "bit_width")}
    need(stream == {"sample_rate": 48000, "channels": 2, "bit_width": 16}
         and "raw PCM" in smart and "dai_info.channels    = dai_channels" in smart
         and "O1_KSPROPERTY_AUDIO_VOLUMELEVEL" in port and "O1_KSPROPERTY_AUDIO_MUTE" in port,
         "windows_frontend")
    need("CS35L43 高音" in readme and "CS35L45 低音" in readme and "15 个固件" in readme and
         "CS35L45 tweeter LOCKED MUTED" in smart, "windows_policies")
    return dict(stream=stream, dai_channels_parameterized=True,
                property_names=["VOLUMELEVEL", "MUTE"], driver_executed=False,
                smartpa_header_mentions_locked_mute=True, private_calibration_required_by_readme=True,
                calibration_obtained=False)


def report():
    data, evidence = texts()
    board = topology(data[MI, DTS])
    lin = linux(data[LINUX, CFG], data[LINUX, INIT], data[LINUX, SVC],
                data[LINUX, "README.md"], board["amplifier_overrides"])
    win = windows(data[WIN, PORT], data[WIN, SMART], data[WIN, "README.md"])
    return dict(**audio.NEVER, status="source-only", sources=evidence, board=board, linux=lin, windows=win,
                conflicts=["Linux and WoA README assign opposite acoustic roles to the two chip families",
                           "WoA smartpa header mentions protected mute; actual runtime path unverified"],
                blockers=["no verified ADSP session, power transitions or routing on this target",
                          "no device-specific calibration, gain limits, or amplifier protection verification",
                          "no verified microphone path, sleep/wake state, or macOS audio service"])


if __name__ == "__main__":
    audio.publish("topology.json", dict(**audio.NEVER, status="blocked", reason="incomplete"))
    output = report()
    audio.publish("topology.json", output)
    print("O80 locked text:", len(output["sources"]), "sources,",
          len(output["board"]["amplifier_overrides"]), "amplifiers,",
          len(output["linux"]["frontends"]), "frontends, hardware route unknown")
