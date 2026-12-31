// SPDX-License-Identifier: MIT
// O80 read-only telemetry model. The inputs are values, never registry handles.
package main

import (
	"fmt"
	"math"
	"strconv"
	"strings"
)

const (
	targetBuild = "26C62"
	appVersion  = "0.1.0"
	noData      = "—"
)

// Missing measurements must remain distinct from a reported zero.
type Number struct {
	N  int64
	OK bool
}

func value(n int64) Number { return Number{n, true} }

func (x Number) within(low, high int64) Number {
	if !x.OK || x.N < low || x.N > high {
		return Number{}
	}
	return x
}

// Both setAmperage() in XNU and the O80 InstantAmperage property use 32-bit
// OSNumbers. Different bridges can return the unsigned bit pattern or a
// sign-extended integer. Do not truncate data outside those two forms.
func signed32(x Number) Number {
	if !x.OK || x.N < math.MinInt32 || x.N > math.MaxUint32 {
		return Number{}
	}
	return value(int64(int32(x.N)))
}

type RawBattery struct {
	Maker, Model                                                   string
	Installed, External, Charging                                  Number
	Capacity, Maximum, Voltage, Amps, Instant, Temperature, Cycles Number
	PDState, PDMV, PDMA                                            Number
}

func (r RawBattery) isO80() bool {
	return r.Maker == "Xiaomi" && r.Model == "O80_12000mAh" && r.Installed == value(1)
}

type Battery struct {
	Identified                                                      bool
	Percent, MV, MA, CentiC, Cycles, External, Charging, Microwatts Number
	RequestMV, RequestMA                                            Number
	Conflict                                                        bool
}

// The upstream publisher can substitute estimated adapter values and a
// constant health string. Neither is accepted as a measurement here.
func normalize(r RawBattery) Battery {
	if !r.isO80() {
		return Battery{}
	}
	b := Battery{Identified: true, External: r.External.within(0, 1), Charging: r.Charging.within(0, 1)}
	if r.Maximum == value(100) {
		b.Percent = r.Capacity.within(0, 100)
	}
	b.MV = r.Voltage.within(2500, 9200)
	b.CentiC = signed32(r.Temperature).within(-4000, 10000)
	b.Cycles = r.Cycles.within(0, 65534)
	regular, instant := signed32(r.Amps), signed32(r.Instant)
	if r.Amps.OK && r.Instant.OK && (!regular.OK || !instant.OK || regular.N != instant.N) {
		b.Conflict = true
	} else if r.Instant.OK {
		b.MA = instant.within(-32768, 32767)
	} else {
		b.MA = regular.within(-32768, 32767)
	}
	if b.External == value(0) && (b.Charging == value(1) || (b.MA.OK && b.MA.N > 0)) {
		b.Conflict = true
	}
	if !b.Conflict && b.MV.OK && b.MA.OK {
		b.Microwatts = value(b.MV.N * b.MA.N)
	}
	if b.External == value(1) && r.PDState == value(2) {
		mv, ma := r.PDMV.within(3000, 48000), r.PDMA.within(1, 5000)
		if mv.OK && ma.OK {
			b.RequestMV, b.RequestMA = mv, ma
		}
	}
	return b
}

func (b Battery) direction() string {
	if b.Conflict {
		return "读数不一致"
	}
	if !b.Microwatts.OK {
		return "等待读数"
	}
	switch {
	case b.Microwatts.N < 0 && b.External == value(1):
		return "外接时放电"
	case b.Microwatts.N < 0:
		return "电池放电"
	case b.Microwatts.N > 0:
		return "电池充入"
	default:
		return "电池净功率为零"
	}
}

func power(micro int64, digits int) string {
	watts := math.Abs(float64(micro)) / 1e6
	if watts != 0 && watts < math.Pow10(-digits)*0.5 {
		return fmt.Sprintf("<%.*f W", digits, math.Pow10(-digits))
	}
	return fmt.Sprintf("%.*f W", digits, watts)
}

func (b Battery) temp() string {
	if !b.CentiC.OK {
		return noData
	}
	return fmt.Sprintf("%.1f °C", float64(b.CentiC.N)/100)
}

func (b Battery) title(compact bool) string {
	if !b.Microwatts.OK {
		return "O1  — W"
	}
	arrow := "·"
	if b.Microwatts.N < 0 {
		arrow = "↓"
	} else if b.Microwatts.N > 0 {
		arrow = "↑"
	}
	title := "O1 " + arrow + " " + power(b.Microwatts.N, 1)
	if !compact && b.CentiC.OK {
		title += fmt.Sprintf("   %.1f°", float64(b.CentiC.N)/100)
	}
	return title
}

// A tier is a driver's request. It is not a live frequency counter. In
// particular two tier-1 GPU request paths in the driver use different
// values. No GPU clock is extrapolated from the tier.
func parseTier(diag string) Number {
	if len(diag) == 0 || len(diag) > 255 || !strings.HasPrefix(diag, "j=") {
		return Number{}
	}
	fields := strings.Fields(diag)
	if _, err := strconv.ParseUint(fields[0][2:], 10, 64); err != nil {
		return Number{}
	}
	var tier Number
	for _, field := range fields[1:] {
		if !strings.HasPrefix(field, "t=") {
			continue
		}
		if tier.OK || len(field) != 3 || field[2] < '0' || field[2] > '2' {
			return Number{}
		}
		tier = value(int64(field[2] - '0'))
	}
	return tier
}

func reference(tier Number) (string, string) {
	if !tier.within(0, 2).OK {
		return noData, noData
	}
	names := [...]string{"节能 · T0", "均衡 · T1", "高性能 · T2"}
	targets := [...]string{"1037 / 1200 / 1344 / 1891", "1411 / 1536 / 2083 / 2592", "1795 / 1891 / 3043 / 3398"}
	return names[tier.N], targets[tier.N] + " MHz"
}
