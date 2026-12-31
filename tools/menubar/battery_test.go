// SPDX-License-Identifier: MIT
package main

import (
	"math"
	"strings"
	"testing"
)

// Synthetic fixtures only. No registry dump, serial or live power data.
type dict map[string]any

func (d dict) text(k string) string { x, _ := d[k].(string); return x }
func (d dict) num(k string) Number  { x, ok := d[k].(int); return Number{int64(x), ok} }
func (d dict) flag(k string) Number {
	x, ok := d[k].(bool)
	if !ok {
		return Number{}
	}
	if x {
		return value(1)
	}
	return value(0)
}
func (d dict) group(k string) properties {
	x, ok := d[k].(dict)
	if !ok {
		return nil
	}
	return x
}

func batteryFixture() dict {
	return dict{
		"Manufacturer": "Xiaomi", "Model": "O80_12000mAh", "BatteryInstalled": true,
		"CurrentCapacity": 76, "MaxCapacity": 100, "Voltage": 7700, "Amperage": -600,
		"InstantAmperage": 4294966696, "Temperature": 3140, "CycleCount": 21,
		"ExternalConnected": false, "IsCharging": false,
		"BatteryHealth": "Good", "AdapterDetails": dict{"Watts": 100},
	}
}
func panelFixture() dict {
	return dict{"jinghu-perf-diag": "j=1 w=2 s=0 tpc=22 ms=1/2/3 tch=0/f0 fb=w3/11us t=1",
		"IODisplayParameters": dict{"brightness": dict{"value": 4096, "max": 8191, "min": 0}}}
}
func TestO80IdentityAndSigns(t *testing.T) {
	d := batteryFixture()
	b := packFrom(d)
	if b.Microwatts != value(-4620000) || b.MA != value(-600) || b.CentiC != value(3140) ||
		b.Percent != value(76) || b.Cycles != value(21) || b.Conflict || b.title(false) != "O1 ↓ 4.6 W   31.4°" {
		t.Fatal(b)
	}
	if b.title(true) != "O1 ↓ 4.6 W" || b.temp() != "31.4 °C" || b.direction() != "电池放电" {
		t.Fatal(b)
	}
	for k, v := range (dict{"Manufacturer": "Generic", "Model": "Apple", "BatteryInstalled": false}) {
		p := batteryFixture()
		p[k] = v
		if packFrom(p).Identified {
			t.Fatalf("wrong identity: %s", k)
		}
	}
	for _, k := range []string{"Model", "Manufacturer", "BatteryInstalled"} {
		p := batteryFixture()
		delete(p, k)
		if packFrom(p).Identified {
			t.Fatal(k)
		}
	}
	if packFrom(nil).Identified {
		t.Fatal("nil source")
	}
	for _, n := range []int64{0, -1, -32768, 32767, math.MinInt32, math.MaxInt32, math.MaxUint32} {
		if signed32(value(n)) != value(int64(int32(n))) {
			t.Fatal(n)
		}
	}
	for _, n := range []int64{math.MinInt64, math.MinInt32 - 1, math.MaxUint32 + 1, math.MaxInt64} {
		if signed32(value(n)).OK {
			t.Fatal(n)
		}
	}
	d["Temperature"] = 4294967046
	if packFrom(d).temp() != "-2.5 °C" {
		t.Fatal("negative temperature")
	}
}

func TestExhaustiveGaugeCurrents(t *testing.T) {
	for x := int64(-32768); x <= 32767; x++ {
		r := RawBattery{Maker: "Xiaomi", Model: "O80_12000mAh", Installed: value(1), External: value(1),
			Voltage: value(7586), Amps: value(x), Instant: value(int64(uint32(x)))}
		b := normalize(r)
		if b.Microwatts != value(7586*x) || b.Conflict {
			t.Fatalf("%d: %+v", x, b)
		}
	}
}

func TestMissingAndInconsistent(t *testing.T) {
	for k, v := range (dict{
		"Voltage": 9201, "Amperage": 9999, "InstantAmperage": -32769,
		"ExternalConnected": false, "IsCharging": true,
	}) {
		d := batteryFixture()
		d[k] = v
		if k == "ExternalConnected" {
			d["Amperage"] = 1
			d["InstantAmperage"] = 1
		}
		b := packFrom(d)
		if b.Microwatts.OK || b.title(false) != "O1  — W" {
			t.Fatal(k, b)
		}
	}
	d := batteryFixture()
	delete(d, "Amperage")
	if packFrom(d).MA != value(-600) {
		t.Fatal("instant only")
	}
	delete(d, "InstantAmperage")
	if b := packFrom(d); b.Microwatts.OK || b.direction() != "等待读数" {
		t.Fatal(b)
	}
	d["Amperage"] = 0
	if b := packFrom(d); b.Microwatts != value(0) || b.direction() != "电池净功率为零" || b.title(true) != "O1 · 0.0 W" {
		t.Fatal(b)
	}
	d["Amperage"] = -1
	if packFrom(d).title(true) != "O1 ↓ <0.1 W" || power(-1000, 2) != "<0.01 W" {
		t.Fatal("rounded away")
	}
	d["Amperage"] = math.MaxUint32 + 1
	if packFrom(d).MA.OK {
		t.Fatal("high bits lost")
	}
	d["Voltage"] = 2499
	d["Temperature"] = 10001
	d["CycleCount"] = 65535
	d["MaxCapacity"] = 6000
	b := packFrom(d)
	if b.MV.OK || b.CentiC.OK || b.Cycles.OK || b.Percent.OK || b.temp() != noData {
		t.Fatal(b)
	}
	if (Battery{Conflict: true}).direction() != "读数不一致" {
		t.Fatal("conflict")
	}
}

func TestSeparateNegotiationFromBattery(t *testing.T) {
	p := batteryFixture()
	p["PdContractSent"], p["PdReqMv"], p["PdReqMa"] = 2, 20000, 3250
	if packFrom(p).RequestMV.OK {
		t.Fatal("stale request while unplugged")
	}
	p["ExternalConnected"] = true
	b := packFrom(p)
	if b.direction() != "外接时放电" || b.Microwatts != value(-4620000) || b.RequestMV != value(20000) {
		t.Fatal(b)
	}
	p["IsCharging"] = true
	p["InstantAmperage"], p["Amperage"] = 1200, 1200
	b = packFrom(p)
	if b.direction() != "电池充入" || b.title(true) != "O1 ↑ 9.2 W" || b.Microwatts != value(9240000) {
		t.Fatal(b)
	}
	p["PdContractSent"] = 1
	if packFrom(p).RequestMV.OK {
		t.Fatal("sent only")
	}
	p["PdContractSent"] = 2
	p["PdReqMa"] = 5001
	if packFrom(p).RequestMV.OK {
		t.Fatal("invalid contract")
	}
	delete(p, "Voltage")
	if packFrom(p).Microwatts.OK {
		t.Fatal("used adapter output for pack")
	}
}

func TestPanel(t *testing.T) {
	d := panelFixture()
	a, b := panelFrom(d)
	if a != value(1) || b != value(50) {
		t.Fatal(a, b)
	}
	for _, s := range []string{"", "t=1", "j=0 tc=1 tpc=2", "j=0 t=11", "j=garbage t=1", "j=18446744073709551616 t=2", "j=0 t=3", "j=0 t=-1", "j=0 t=0 t=2", "j=" + strings.Repeat("1", 250) + " t=1"} {
		if parseTier(s).OK {
			t.Fatal(s)
		}
	}
	for i, expected := range []string{"1891", "2592", "3398"} {
		name, row := reference(value(int64(i)))
		if name == noData || !strings.Contains(row, expected) || strings.Contains(row, "806") {
			t.Fatal(row)
		}
	}
	check := func(p properties) {
		t.Helper()
		if _, v := panelFrom(p); v.OK {
			t.Fatal(p)
		}
	}
	check(nil)
	check(dict{})
	check(dict{"jinghu-perf-diag": "j=0 t=0"})
	delete(d["IODisplayParameters"].(dict)["brightness"].(dict), "min")
	check(d)
	delete(d["IODisplayParameters"].(dict), "brightness")
	check(d)
}

func TestReadOneConsistentService(t *testing.T) {
	pack, panel := batteryFixture(), panelFixture()
	copies := 1
	complete := true
	r := registry{
		batteries: func(f func(properties, uint64)) bool {
			f(dict{}, 11)
			for i := 0; i < copies; i++ {
				f(pack, 42)
			}
			return complete
		},
		panels: func(f func(properties, uint64)) bool {
			for i := 0; i < copies; i++ {
				f(panel, 99)
			}
			return complete
		},
	}
	var s Snapshot
	for _, scenario := range []struct {
		n        int
		ok, want bool
	}{{1, true, true}, {0, true, false}, {2, true, false}, {1, false, false}, {1, true, true}} {
		copies, complete = scenario.n, scenario.ok
		r.collect(&s)
		if s.Pack.Identified != scenario.want || s.Tier.OK != scenario.want || (s.Session == 42) != scenario.want ||
			s.Pack.Microwatts.OK != scenario.want {
			t.Fatal(scenario, s)
		}
	}
}
