// SPDX-License-Identifier: MIT
package main

import (
	"math"
	"strings"
	"testing"
	"time"
)

func synth(sec, mw int) Snapshot {
	b := packFrom(batteryFixture())
	b.Microwatts = value(-1000 * int64(mw))
	return Snapshot{At: time.Date(2026, 12, 31, 10, 0, sec, 0, time.UTC), Pack: b, Session: 72,
		CPU:     Ticks{uint32(sec * 3), uint32(sec), uint32(sec * 6), 0, true},
		Thermal: value(0), Tier: value(1), RefreshHz: 120, LowPower: value(0),
		Brightness: value(50), Memory: VM{Total: value(13 << 30)}, Build: targetBuild}
}

func TestTimeWeightedWindow(t *testing.T) {
	var h Trend
	add := func(s int, p int) { h.add(synth(s, p), 10*time.Second) }
	add(0, 4000)
	if h.Window != 0 || h.Mean.OK || h.Load.OK || h.bars() != "" {
		t.Fatal(h)
	}
	add(5, 10000)
	add(20, 2000)
	if h.Mean != value(8500000) || h.Window != 20*time.Second || h.Load != value(400) ||
		h.Peak != value(10000000) || h.bars() != "▄█▂" {
		t.Fatal(h, h.bars())
	}
	add(40, 2000)
	add(60, 2000)
	add(70, 3000)
	// 10s at 10 W + 50s at 2 W. The sample before the boundary
	// contributes elapsed time but does not appear among recent samples.
	if h.Mean != value(3333333) || h.Window != time.Minute || h.Peak != value(3000000) ||
		len([]rune(h.bars())) != 4 {
		t.Fatal(h)
	}
	for i := 75; i < 30000; i += 5 {
		add(i, 5000)
	}
	if h.Window != time.Minute || h.Mean != value(5000000) || len(h.dots) > 13 {
		t.Fatal(h)
	}
}
func TestHistoryResets(t *testing.T) {
	for label, change := range map[string]func(*Snapshot){
		"attach":           func(s *Snapshot) { s.Pack.External = value(1) },
		"no-source":        func(s *Snapshot) { s.Pack.Identified = false },
		"missing-external": func(s *Snapshot) { s.Pack.External = Number{} },
		"missing-power":    func(s *Snapshot) { s.Pack.Microwatts = Number{} },
		"inconsistent":     func(s *Snapshot) { s.Pack.Conflict = true },
		"charging":         func(s *Snapshot) { s.Pack.Microwatts = value(2000000) },
		"no-lifetime":      func(s *Snapshot) { s.Session = 0 },
		"replaced":         func(s *Snapshot) { s.Session++ },
		"backwards":        func(s *Snapshot) { s.At = s.At.Add(-20 * time.Second) },
		"late":             func(s *Snapshot) { s.At = s.At.Add(time.Minute) },
		"no-clock":         func(s *Snapshot) { s.At = time.Time{} },
	} {
		t.Run(label, func(t *testing.T) {
			var h Trend
			for _, d := range []int{0, 5, 10} {
				h.add(synth(d, 5000), 5*time.Second)
			}
			if !h.Mean.OK {
				t.Fatal(h)
			}
			in := synth(15, 8000)
			change(&in)
			h.add(in, 5*time.Second)
			if h.Mean.OK || h.Window > 0 || h.bars() != "" {
				t.Fatal(h)
			}
		})
	}
}
func TestCPUAndVM(t *testing.T) {
	v := func(u, s, i, n uint32) Ticks { return Ticks{u, s, i, n, true} }
	if utilization(v(0, 0, 0, 0), v(5, 1, 3, 1)) != value(700) ||
		utilization(v(math.MaxUint32-1, 0, 0, 0), v(1, 0, 3, 0)) != value(500) ||
		utilization(v(1, 1, 1, 1), v(1, 1, 1, 1)).OK ||
		utilization(v(100, 0, 0, 0), v(50, 3, 100, 0)).OK {
		t.Fatal("tick continuity")
	}
	raw := make([]uint32, 38)
	raw[1], raw[3], raw[32] = 65536, 32768, 16384
	for _, page := range []uint32{4096, 16384} {
		x := memory(raw, page, 12<<30)
		if x.Active != value(65536*int64(page)) || x.Wired != value(32768*int64(page)) ||
			x.Compressed != value(16384*int64(page)) || gib(x.Total) != "12.00 GiB" {
			t.Fatal(x)
		}
	}
	if memory(raw, 8192, 16<<30).Wired.OK || memory(raw[:32], 4096, 12<<30).Active.OK ||
		memory(raw, 4096, math.MaxUint64).Total.OK || memory(raw, 4096, 256).Active.OK ||
		gib(Number{}) != noData {
		t.Fatal("invalid VM")
	}
}
func TestMenu(t *testing.T) {
	m := meter{}
	if m.interval() != 10*time.Second || m.render().title != "O1  — W" || m.render().lines["net"] != "未识别到 O80 电池" {
		t.Fatal("initial")
	}
	for _, sec := range []int{5, 10, 30} {
		m.seconds = sec
		if m.interval() != time.Duration(sec)*time.Second {
			t.Fatal(sec)
		}
	}
	m.seconds = 10
	read := 0
	sample := func() Snapshot { read++; return synth(read*10, 4620) }
	m.tick(sample)
	m.tick(sample)
	v := m.render()
	for k, expected := range map[string]string{
		"net": "电池放电    4.62 W", "mean": "10 秒均值   4.62 W", "cpu": "CPU 负载    40.0%",
		"tier": "调度    均衡 · T1", "display": "主屏模式    120 Hz", "memory": "可见内存    13.00 GiB",
		"thermal": "系统热状态    正常", "pd": "PD 请求    —",
	} {
		if v.lines[k] != expected {
			t.Errorf("%s: %q", k, v.lines[k])
		}
	}
	if !strings.Contains(v.tip, "10:00:20") || strings.Contains(v.tip, "Good") || strings.Contains(v.tip, "100 W") {
		t.Fatal(v.tip)
	}
	m.compact = true
	if m.render().title != "O1 ↓ 4.6 W" {
		t.Fatal("compact")
	}
	for _, flag := range []*bool{&m.paused, &m.screenAsleep, &m.systemAsleep} {
		*flag = true
		m.reset()
		m.tick(sample)
		if m.active() || read != 2 || m.history.Mean.OK || m.render().title != "O1  暂停" {
			t.Fatal(m)
		}
		*flag = false
	}
	m.tick(sample)
	if read != 3 || m.history.Mean.OK || m.history.Load.OK {
		t.Fatal(m)
	}
	m.snap.Pack.External = value(1)
	m.snap.Pack.RequestMV = value(20000)
	m.snap.Pack.RequestMA = value(3250)
	v = m.render()
	if v.lines["pd"] != "PD 请求    20000 mV  /  3250 mA" || v.lines["mean"] != "外接时暂停统计" {
		t.Fatal(v)
	}
}
func TestUnknownFields(t *testing.T) {
	for _, f := range []float64{0, -1, math.NaN(), math.Inf(1), 1440} {
		if hz(f) != noData {
			t.Fatal(f)
		}
	}
	if hz(59.94) != "59.94 Hz" || cleanBuild("26C62\n") != noData || cleanBuild("") != noData ||
		!strings.Contains(cleanBuild("26C5035r"), "非目标版本") || cleanBuild("26C62") != "26C62" {
		t.Fatal("format")
	}
	if label(value(2), "关闭", "开启") != noData || unit(Number{}, "%d W") != noData {
		t.Fatal("invalid info")
	}
}

func FuzzO80Snapshot(f *testing.F) {
	f.Add(int64(7700), int64(-600), int64(4294966696), "j=1 t=1")
	f.Add(int64(-1), int64(math.MinInt64), int64(math.MaxInt64), "t=2")
	f.Fuzz(func(t *testing.T, mv, ma, instant int64, diag string) {
		r := RawBattery{Maker: "Xiaomi", Model: "O80_12000mAh", Installed: value(1), External: value(1),
			Voltage: value(mv), Amps: value(ma), Instant: value(instant)}
		b := normalize(r)
		if b.Microwatts.OK && (b.Conflict || !b.MA.OK || !b.MV.OK || b.Microwatts.N > 9200*32767 ||
			b.Microwatts.N < -9200*32768 || b.Microwatts.N != b.MV.N*b.MA.N) {
			t.Fatal(b)
		}
		tier := parseTier(diag)
		if tier.OK && (tier.N < 0 || tier.N > 2) {
			t.Fatal(tier)
		}
	})
}

func TestBoundHistoryAndRejectUnknown(t *testing.T) {
	if normalize(RawBattery{}).Identified {
		t.Fatal("unidentified pack")
	}
	var m meter
	for i := 0; i < 1000; i++ {
		s := synth(0, 2000)
		s.At = s.At.Add(time.Duration(i) * time.Millisecond)
		m.tick(func() Snapshot { return s })
	}
	if len(m.history.dots) != 120 || len([]rune(m.history.bars())) != 18 ||
		m.render().lines["mean"] != "等待下一次读数" {
		t.Fatal("unbounded or premature average")
	}
}

func TestSessionEnergy(t *testing.T) {
	var m meter
	tick := func(sec, rate int) { m.tick(func() Snapshot { return synth(sec, rate) }) }
	tick(0, 4620)
	for sec := 10; sec <= 3600; sec += 10 {
		tick(sec, 4620)
	}
	v := m.render()
	if v.lines["elapsed"] != "连续放电    01:00:00" || v.lines["energy"] != "估算耗电    4.620 Wh" ||
		v.lines["avg"] != "本段均值    4.62 W" {
		t.Fatal(v.lines)
	}
	m.reset()
	tick(0, 1)
	tick(5, 1)
	if m.render().lines["energy"] != "估算耗电    <0.001 Wh" {
		t.Fatal("tiny load")
	}
	m.reset()
	tick(0, 4000)
	tick(5, 10000)
	tick(20, 2000)
	if m.render().lines["avg"] != "本段均值    8.50 W" {
		t.Fatal("weighted session")
	}
	external := synth(30, 2000)
	external.Pack.External = value(1)
	m.tick(func() Snapshot { return external })
	if m.history.elapsed != 0 || m.history.microWSeconds != 0 || m.render().lines["avg"] != "本段均值    —" {
		t.Fatal("mixed sources")
	}
}
