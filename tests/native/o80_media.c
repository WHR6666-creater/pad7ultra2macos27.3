/* SPDX-License-Identifier: MIT */
#include "O80Startup.h"
#include "O80Panel.h"
#include "O80Color.h"
#include "O80Light.h"
#include "O80Speakers.h"
#include "O80Quiet.h"
#if !defined(O80_LINUX_ENTRY)
#include <stdio.h>
#endif

#define CHECK(x) do { if (!(x)) return __LINE__; } while (0)

static int console_checks(void)
{
    static const char ids[] = "test,virt\0XiaoMi,Xring_o1-o80-pad\0XiaoMi,Franklin1-o80-pad\0xring,o1";
    static const char near[] = "XiaoMi,Xring_o1-o80-pad2";
    static const char mix[] = "XiaoMi,Xring_o1-o80-pad\0Xiaomi,other-pad";
    static const char twice[] = "XiaoMi,Franklin1-o80-pad\0XiaoMi,Franklin1-o80-pad";
    struct o80_console video = {3200, 2136, 32, 12800, 0, 0, 0, 1, 1};
    struct o80_console_info result;
    CHECK(o80_console_probe(ids, sizeof(ids), &video, &result) == O80_CONSOLE_MATCH);
    CHECK(result.width == 3200u && result.identity_mask == 3u && result.height == 2136u);
    CHECK(o80_console_probe(near, sizeof(near), &video, &result) == O80_OTHER_BOARD);
    CHECK(o80_console_probe(mix, sizeof(mix), &video, &result) == O80_OTHER_BOARD);
    CHECK(o80_console_probe(twice, sizeof(twice), &video, &result) == O80_OTHER_BOARD);
    CHECK(o80_console_probe(ids, sizeof(ids)-1u, &video, &result) == O80_OTHER_BOARD);
    CHECK(o80_console_probe(ids, UINT32_MAX, &video, &result) == O80_OTHER_BOARD);
    CHECK(o80_console_probe(ids, sizeof(ids), NULL, &result) == O80_NO_CONSOLE);
    CHECK(!result.width && !result.pitch && !result.identity_mask);
    video.length = 12800u * 2136u;
    video.offset = 4;
    CHECK(o80_console_probe(ids, sizeof(ids), &video, &result) == O80_BAD_LAYOUT);
    video.length += 4;
    CHECK(o80_console_probe(ids, sizeof(ids), &video, &result) == O80_CONSOLE_MATCH);
    video.offset = UINT64_MAX-3u;
    CHECK(o80_console_probe(ids, sizeof(ids), &video, &result) == O80_BAD_LAYOUT);
    video.offset = 0;
    video.width = 3199;
    CHECK(o80_console_probe(ids, sizeof(ids), &video, &result) == O80_NON_NATIVE);
    return 0;
}

static O80PanelSample panel(uint32_t build)
{
    O80PanelSample v = {0};
    v.session = v.seq = v.now_us = 1;
    v.active = 1;
    v.build_id = build;
    v.checked = O80_PANEL_READY;
    v.allowed = 7;
    v.ceiling_dbv = 8191;
    v.ceiling_hz = 120;
    v.source = O80_SOURCE_SCAN;
    v.acq_hz = v.left_hz = v.right_hz = 60;
    v.left_dbv = v.right_dbv = 614;
    v.scene = O80_SCENE_INTERACTIVE;
    return v;
}

static void confirm(O80PanelSample *v, const O80PanelPlan *a)
{
    ++v->seq;
    v->now_us += 20000;
    v->left_ack = v->right_ack = a->id;
    v->left_hz = v->right_hz = v->acq_hz = a->hz;
    v->left_dbv = v->right_dbv = a->dbv;
}

static int panel_checks(void)
{
    const uint32_t ids[] = {0, 16, 17, 64, 65, 80, 128, 129, 192};
    unsigned found = 0;
    for (unsigned id = 0; id < 256; ++id) found += !!o80_panel_variant(id);
    CHECK(found == 9u);
    for (unsigned i = 0; i < 9; ++i) {
        O80PanelSample v = panel(ids[i]);
        O80PanelState s = {0};
        O80PanelPlan a;
        CHECK(o80_panel_variant(ids[i]) == 1u + i/3u);
        v.target_dbv = 900;
        CHECK(o80_panel_step(&s, &v, &a) && a.action == O80_TRANSITION &&
              a.hz == 120u && a.dbv == 614u && a.relatch_brightness);
        O80PanelPlan first = a;
        ++v.seq; v.now_us += 8000;
        CHECK(o80_panel_step(&s, &v, &a) && a.action == O80_WAIT && !a.id);
        confirm(&v, &first);
        CHECK(o80_panel_step(&s, &v, &a) && !a.refresh_changed && a.dbv == 900u);
        confirm(&v, &a);
        v.scene = O80_SCENE_STILL;
        CHECK(o80_panel_step(&s, &v, &a) && a.action == O80_HOLD);
        ++v.seq; v.now_us += 1499999u;
        CHECK(o80_panel_step(&s, &v, &a) && a.action == O80_HOLD);
        ++v.seq; ++v.now_us;
        CHECK(o80_panel_step(&s, &v, &a) && a.dbv == 900u && a.hz == 60u &&
              a.expected_te_hz == (i < 6u ? 60u : 120u));
        confirm(&v, &a);
        v.scene = O80_SCENE_VIDEO; v.fps_milli = 45000;
        CHECK(o80_panel_step(&s, &v, &a) && a.action == O80_HOLD);
        ++v.seq; v.now_us += 500000;
        CHECK(o80_panel_step(&s, &v, &a) && a.hz == 90u);
        confirm(&v, &a); v.saver = 1; v.ceiling_dbv = 500;
        CHECK(o80_panel_step(&s, &v, &a) && a.hz == 60u && a.dbv == 500u);
        confirm(&v, &a); v.active = 0;
        CHECK(o80_panel_step(&s, &v, &a) && a.action == O80_QUIET);
        v.active = 1; v.seq++; v.now_us++;
        CHECK(!o80_panel_step(&s, &v, &a));
        v = panel(ids[i]); v.session = 2;
        CHECK(o80_panel_step(&s, &v, &a));
    }
    for (unsigned i = 0; i < 17u; ++i) {
        O80PanelSample v = panel(0xc0);
        O80PanelState s = {0};
        O80PanelPlan a;
        CHECK(o80_panel_step(&s, &v, &a));
        confirm(&v, &a);
        switch (i) {
        case 0: v.left_ack = 0; break;
        case 1: v.seq--; break;
        case 2: v.now_us += 250001u; break;
        case 3: v.right_dbv++; break;
        case 4: v.acq_hz = 60; break;
        case 5: v.source = O80_SOURCE_TE; break;
        case 6: v.source = O80_SOURCE_TOUCH; break;
        case 7: v.build_id = 0x81; break;
        case 8: v.allowed = 0; break;
        case 9: v.target_dbv = 8192; break;
        case 10: v.checked = 0; break;
        case 11: v.ceiling_dbv = 0; break;
        case 12: v.left_ack = v.right_ack = 17; break;
        case 13: v.left_dbv = v.right_dbv = 500; break;
        case 14: v.ceiling_hz = 90; v.left_ack = v.right_ack = 0;
                 v.acq_hz = v.left_hz = v.right_hz = 60; break;
        case 15: v.left_hz = 90; break;
        default: v.session = 0; break;
        }
        CHECK(!o80_panel_step(&s, &v, &a) && s.inhibited && !a.hz && !a.id);
    }
    for (uint32_t hz = 60; hz <= 120; hz += 30) {
        uint32_t count = 0;
        for (uint64_t scan = 0; scan < 10u*hz; ++scan) {
            uint32_t show; uint64_t frame;
            CHECK(o80_frame_at_scan(scan, hz, 24, 1, &frame, &show));
            CHECK(frame == scan*24u/hz);
            count += show;
        }
        CHECK(count == 240u);
    }
    uint32_t show; uint64_t frame;
    CHECK(!o80_frame_at_scan(UINT64_MAX, 60, 120, 1, &frame, &show) && !show && !frame);
    CHECK(!o80_frame_at_scan(1, 120, 0, 1, &frame, &show));
    return 0;
}

static int light_checks(void)
{
    uint32_t m = 1;
    CHECK(!o80_millilux(0x7fc00001, &m) && m == 0);
    CHECK(!o80_millilux(0xff800000, &m));
    CHECK(o80_millilux(0, &m) && !m);
    CHECK(o80_millilux(0x47c35000, &m) && m == 100000000u);
    CHECK(!o80_millilux(0x47c35001, &m));
    O80LightCurve c = {1, 0x80, 1, {0, 1000, 5000, 10000, 50000, 1000000},
                                      {15, 50, 150, 300, 800, 2000}};
    O80LightSample p = {1, 1, 1, 0x80, 0x3f800000, 50, 8191, 1, 1, 1, 0};
    O80LightState s = {0};
    O80LightPlan o;
    for (int i = 0; i < 4; ++i) {
        p.sensor_bits = i == 1 ? 0x447a0000 : 0x3f800000;
        CHECK(o80_light_step(&s, &p, &c, &o) && !o.propose_dbv);
        p.captured_us = (p.now_us += 100000);
    }
    CHECK(o.filtered_mlux == 1000u);
    p.sensor_bits = 0x447a0000;
    for (int i = 0; i < 5; ++i) {
        CHECK(o80_light_step(&s, &p, &c, &o));
        CHECK(o.propose_dbv == (i == 4 ? 242u : 0u));
        p.captured_us = (p.now_us += 100000);
    }
    p.current_dbv = 242;
    p.maximum_dbv = 95;
    CHECK(o80_light_step(&s, &p, &c, &o) && o.propose_dbv == 95u);
    p.now_us += 600000;
    CHECK(!o80_light_step(&s, &p, &c, &o) && !o.propose_dbv);
    p.captured_us = ++p.now_us;
    CHECK(!o80_light_step(&s, &p, NULL, &o));
    p.captured_us = ++p.now_us;
    c.mlux[1] = 0;
    CHECK(!o80_light_step(&s, &p, &c, &o));
    p.captured_us = ++p.now_us; p.automatic = 0; p.user_dbv = 80;
    CHECK(o80_light_step(&s, &p, NULL, &o) && o.propose_dbv == 80u);
    p.active = 0; ++p.now_us;
    CHECK(o80_light_step(&s, &p, NULL, &o) && !o.propose_dbv);
    p.active = 1; ++p.now_us;
    CHECK(!o80_light_step(&s, &p, NULL, &o));
    return 0;
}

static int color_checks(void)
{
    static uint32_t samples[1024], row[1024], split[1024], sums[1024];
    O80Color p = {0, 0x80, O80_XRGB10, O80_XRGB8, 0, 0, 1};
    for (unsigned i = 0; i < 1024; ++i) {
        samples[i] = i * 0x100401u;
        sums[i] = 0;
    }
    for (p.y = 0; p.y < 4; ++p.y) {
        for (unsigned x = 0; x < 4; ++x) {
            p.x = x;
            CHECK(o80_convert_row(&p, NULL, samples, 1024, row, 1024));
            CHECK(o80_convert_row(&p, NULL, samples, 333, split, 333));
            p.x += 333;
            CHECK(o80_convert_row(&p, NULL, samples+333, 691, split+333, 691));
            for (unsigned i = 0; i < 1024; ++i) {
                CHECK(row[i] == split[i]);
                CHECK(row[i] == (0xff000000u | ((row[i]&255u)*0x10101u)));
                sums[i] += row[i]&255u;
            }
            CHECK(row[0] == 0xff000000u && row[1023] == UINT32_MAX);
        }
    }
    for (unsigned i = 0; i < 1024; ++i) {
        int diff = (int)(sums[i]*1023u) - (int)(i*255u*16u);
        CHECK(diff >= -511 && diff <= 511);
    }
    p.source = O80_XBGR8;
    samples[0] = 0x00563412;
    CHECK(o80_convert_row(&p, NULL, samples, 1, samples, 1) && samples[0] == 0xff123456u);
    CHECK(!o80_convert_row(&p, NULL, samples, 4, samples+1, 5));
    O80ColorCurve c = {0};
    c.revision = p.revision = c.measured = 1;
    c.build_id = p.build_id;
    for (unsigned i = 0; i < 17; ++i)
        for (int k = 0; k < 3; ++k)
            c.channel[k][i] = (uint16_t)(i == 16u ? 1023u : i*64u);
    p.source = O80_XRGB8;
    CHECK(o80_convert_row(&p, &c, samples, 1, row, 1) && row[0] == 0xff123456u);
    c.channel[0][10] = 0;
    CHECK(!o80_convert_row(&p, &c, samples, 1, row, 1) && row[0] == 0xff123456u);
    CHECK(!o80_convert_row(&p, NULL, samples, 1, row, 1));
    c.channel[0][10] = 640; c.build_id++;
    CHECK(!o80_convert_row(&p, &c, samples, 1, row, 1));
    return 0;
}

static O80SpeakerState audio;
static O80SpeakerInput input;
static O80SpeakerBlock block;
static int16_t pcm[2*O80_PRIME];

static void audio_setup(uint64_t session)
{
    input = (O80SpeakerInput){0};
    input.session = session;
    input.rate = 48000;
    input.channels = 2;
    input.bits = 16;
    input.ready = O80_AUDIO_READY;
    input.volume = O80_GAIN_ONE;
    input.active = 1;
    for (uint32_t i = 0; i < 8; ++i) {
        O80AmpCheck *a = &input.amps[i];
        o80_speaker_path((i+3u)%8u, &a->path);
        a->session = session;
        a->profile = a->path.name + 1u;
        a->calibration = a->path.calibration + 1u;
        a->verified = O80_PA_BASIC | (a->path.family == O80_PA45 ? O80_PA_L45_DELTA : 0u);
        a->gain_limit = O80_GAIN_ONE;
    }
}

static void audio_tick(void)
{
    ++input.cycle;
    input.at_us += 10000;
    for (uint32_t i = 0; i < 8; ++i) input.amps[i].cycle = input.cycle;
}

static int silent(void)
{
    if (block.mask || block.gain || block.processing) return 0;
    for (uint32_t i = 0; i < 480; ++i)
        for (uint32_t j = 0; j < 4; ++j) if (block.slots[i][j]) return 0;
    return 1;
}

static int audio_checks(void)
{
    static const uint32_t expected_slots[8] = {3,1,3,1,0,2,0,2};
    static const uint32_t cal[8] = {0,1,4,5,2,3,6,7};
    static const uint32_t addr[8] = {64,65,48,49,66,67,50,51};
    O80AmpPath a;
    for (uint32_t i = 0; i < 8; ++i) {
        CHECK(o80_speaker_path(i, &a) && a.name == i && a.channel == i%4u &&
              a.calibration == cal[i] && a.bus == i/4u && a.slot == expected_slots[i] &&
              a.address == addr[i] && a.family == (i%4u<2u ? 43u : 45u));
    }
    CHECK(!o80_speaker_path(8, &a));
    for (uint32_t i = 0; i < O80_PRIME; ++i) {
        pcm[i*2u] = -32768;
        pcm[i*2u+1u] = 32767;
    }
    audio_setup(1);
    audio_tick();
    CHECK(o80_speaker_cycle(&audio, &input, pcm, 1920, &block) &&
          block.state == O80_PA_BUFFER && silent());
    for (uint32_t i = 0; i < 100; ++i) {
        audio_tick();
        size_t samples = i%2u ? 0u : 1920u;
        CHECK(o80_speaker_cycle(&audio, &input, samples ? pcm : NULL, samples, &block));
        CHECK(block.mask == 255 && block.processing && block.state == O80_PA_LIVE);
        CHECK(block.accepted_frames == samples/2u);
        for (int j = 0; j < O80_BLOCK; ++j) {
            int q = i ? O80_GAIN_ONE : (j+1)*O80_GAIN_ONE/O80_BLOCK;
            CHECK(block.slots[j][0] == -q && block.slots[j][3] == -q &&
                  block.slots[j][1] == q*32767/O80_GAIN_ONE &&
                  block.slots[j][1] == block.slots[j][2]);
        }
    }
    input.amps[2].gain_limit = 1024;
    audio_tick();
    CHECK(o80_speaker_cycle(&audio, &input, NULL, 0, &block));
    CHECK(block.gain == 1024u && block.slots[0][0] == -1024);
    audio_tick();
    CHECK(o80_speaker_cycle(&audio, &input, NULL, 0, &block));
    audio_tick();
    CHECK(o80_speaker_cycle(&audio, &input, NULL, 0, &block) && block.state == O80_PA_XRUN && silent());
    audio_tick();
    CHECK(o80_speaker_cycle(&audio, &input, pcm, 3840, &block) && block.processing);
    input.muted = 1; audio_tick();
    CHECK(o80_speaker_cycle(&audio, &input, pcm, 960, &block) && silent() && !audio.queued);
    input.muted = 0; audio_tick();
    CHECK(o80_speaker_cycle(&audio, &input, NULL, 0, &block) && silent());
    input.active = 0; audio_tick();
    CHECK(o80_speaker_cycle(&audio, &input, NULL, 0, &block) && silent() && audio.stopped);
    input.active = 1; audio_tick();
    CHECK(!o80_speaker_cycle(&audio, &input, pcm, 3840, &block) && silent());
    for (uint32_t i = 0; i < 8; ++i) {
        for (uint32_t j = 0; j < 20; ++j) {
            audio_setup(2u+i*20u+j);
            audio_tick();
            CHECK(o80_speaker_cycle(&audio, &input, pcm, 3840, &block) && block.processing);
            audio_tick();
            O80AmpCheck *v = &input.amps[i];
            switch (j) {
            case 0: v->session++; break;
            case 1: v->cycle--; break;
            case 2: v->path.address++; break;
            case 3: v->path.channel ^= 1u; break;
            case 4: v->path.bus ^= 1u; break;
            case 5: v->path.slot ^= 1u; break;
            case 6: v->path.family++; break;
            case 7: v->profile = 0; break;
            case 8: v->calibration++; break;
            case 9: v->fault = 1; break;
            case 10: v->gain_limit++; break;
            case 11: *v = input.amps[(i+1)%8]; break;
            default: v->verified ^= 1u << (j-12u); break;
            }
            CHECK(!o80_speaker_cycle(&audio, &input, pcm, 960, &block) && silent());
            CHECK(audio.stopped && !audio.queued && !audio.primed && block.state == O80_PA_FAULT);
            for (uint32_t k = 0; k < O80_RING*2u; ++k) CHECK(!audio.ring[k]);
        }
    }
    audio_setup(200); audio_tick(); input.amps[0].verified = O80_PA_BASIC;
    CHECK(!o80_speaker_cycle(&audio, &input, pcm, 3840, &block) && silent());
    audio_setup(201); audio_tick();
    CHECK(!o80_speaker_cycle(&audio, &input, pcm, 3841, &block) && silent());
    audio_setup(202); audio_tick();
    CHECK(!o80_speaker_cycle(&audio, &input, NULL, 960, &block) && silent());
    audio_setup(203); audio_tick();
    CHECK(o80_speaker_cycle(&audio, &input, pcm, 3840, &block));
    audio_tick(); input.at_us += 10001;
    CHECK(o80_speaker_cycle(&audio, &input, pcm, 960, &block) && block.state == O80_PA_XRUN && silent());
    return 0;
}

static int quiet_checks(void)
{
    for (uint32_t i = 0; i < 32u; ++i) {
        O80Quiesce s = {0};
        O80PowerAction out;
        O80PowerEvent e = {1,1,1,1,50000,O80_PM_REQUEST,0,31,7,0,1,1,1,1,1,1};
        CHECK(o80_quiesce_step(&s, &e, &out) && out.phase == O80_PM_DRAIN && !out.can_request);
        e.seq++; e.now_us++; e.confirmed = i; e.busy = 31u ^ i; e.event = O80_PM_CONFIRM;
        CHECK(o80_quiesce_step(&s, &e, &out) && !out.can_request && out.missing == e.busy);
        e.seq++; e.now_us++; e.event = O80_PM_COMMIT;
        if (i != 31u) {
            CHECK(!o80_quiesce_step(&s, &e, &out) && !out.can_request && out.keep_muted);
            continue;
        }
        O80PowerEvent bad = e;
        for (int j = 0; j < 10; ++j) {
            O80Quiesce copy = s;
            bad = e;
            switch (j) {
            case 0: bad.token++; break;
            case 1: bad.seq--; break;
            case 2: bad.now_us = e.deadline_us; break;
            case 3: bad.audio_silent = 0; break;
            case 4: bad.amp_protected = 0; break;
            case 5: bad.both_links = 0; break;
            case 6: bad.storage_idle = 0; break;
            case 7: bad.scan_fenced = 0; break;
            case 8: bad.oem_allowed = 0; break;
            default: bad.wake_mask = 0; break;
            }
            CHECK(!o80_quiesce_step(&copy, &bad, &out) && !out.can_request && out.clear_caches);
        }
        CHECK(o80_quiesce_step(&s, &e, &out) && out.can_request && out.keep_muted);
        e.event = O80_PM_RESUME; e.reason = O80_WAKE_LID; e.confirmed = 0;
        e.seq++; e.now_us += 6000000; e.deadline_us += 6000000;
        CHECK(o80_quiesce_step(&s, &e, &out) && out.keep_muted && out.clear_caches && !out.can_request);
        e.event = O80_PM_CONFIRM; e.confirmed = 31; e.reason = 0;
        e.seq++; e.now_us++;
        CHECK(o80_quiesce_step(&s, &e, &out) && !out.can_request && out.resume_panel && !out.keep_muted);
    }
    return 0;
}

int o80_media_tests(void)
{
    int n = console_checks();
    if (!n) n = panel_checks();
    if (!n) n = light_checks();
    if (!n) n = color_checks();
    if (!n) n = audio_checks();
    if (!n) n = quiet_checks();
    return n;
}

#if !defined(O80_LINUX_ENTRY)
int main(void)
{
    int n = o80_media_tests();
    if (n) fprintf(stderr, "media failed at line %d\n", n);
    else puts("PASS media: console, panel, light, color, eight protected paths, sleep");
    return n != 0;
}
#endif
