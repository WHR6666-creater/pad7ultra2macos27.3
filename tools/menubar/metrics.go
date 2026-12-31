// SPDX-License-Identifier: MIT
package main

import (
	"fmt"
	"math"
	"time"
)

type Ticks struct {
	User, System, Idle, Nice uint32
	Valid                    bool
}

// Darwin accumulates ticks in UInt32. A wrap close to the limit is normal.
// Reject discontinuities rather than showing a spike after reset or resume.
func utilization(a, b Ticks) Number {
	if !a.Valid || !b.Valid {
		return Number{}
	}
	counts := [...]uint32{b.User - a.User, b.System - a.System, b.Idle - a.Idle, b.Nice - a.Nice}
	var sum int64
	for _, n := range counts {
		if n > 10000000 {
			return Number{}
		}
		sum += int64(n)
	}
	if sum == 0 {
		return Number{}
	}
	return value(((sum-int64(counts[2]))*1000 + sum/2) / sum)
}

type VM struct{ Total, Active, Wired, Compressed Number }

func memory(raw []uint32, page uint32, total uint64) VM {
	var v VM
	if total > 0 && total <= math.MaxInt64 {
		v.Total = value(int64(total))
	}
	if !v.Total.OK || len(raw) < 33 || (page != 4096 && page != 16384) {
		return v
	}
	field := func(index int) Number {
		n := uint64(raw[index]) * uint64(page)
		if n > total {
			return Number{}
		}
		return value(int64(n))
	}
	v.Active = field(1)
	v.Wired = field(3)
	v.Compressed = field(32)
	return v
}

func gib(n Number) string {
	if !n.OK {
		return noData
	}
	return fmt.Sprintf("%.2f GiB", float64(n.N)/(1<<30))
}

type Snapshot struct {
	At                        time.Time
	Pack                      Battery
	Tier, Thermal, Brightness Number
	CPU                       Ticks
	Memory                    VM
	RefreshHz                 float64
	LowPower                  Number
	Build                     string
	// The session is an in-process registry lifetime token, never displayed or persisted.
	Session uint64
}

type point struct {
	at    time.Time
	micro int64
}
type Trend struct {
	last          time.Time
	session       uint64
	cpu           Ticks
	Load          Number
	dots          []point
	Mean, Peak    Number
	Window        time.Duration
	elapsed       time.Duration
	microWSeconds float64
}

func (h *Trend) clearPack() {
	h.elapsed = 0
	h.microWSeconds = 0
	h.dots = nil
	h.Mean = Number{}
	h.Peak = Number{}
	h.Window = 0
}

// A time-weighted summary of consecutive *unplugged* driver snapshots.
// Never combine charging with discharging or extrapolate a missed interval.
func (h *Trend) add(s Snapshot, rate time.Duration) {
	dt := s.At.Sub(h.last)
	if rate <= 0 || h.last.IsZero() || dt <= 0 || dt > 2*rate+2*time.Second {
		*h = Trend{}
	}
	h.Load = utilization(h.cpu, s.CPU)
	h.cpu = s.CPU
	h.last = s.At
	if h.session != s.Session {
		h.clearPack()
	}
	h.session = s.Session
	b := s.Pack
	if !b.Identified || !b.Microwatts.OK || b.External != value(0) || b.Conflict ||
		b.Microwatts.N > 0 || s.Session == 0 || s.At.IsZero() {
		h.clearPack()
		return
	}
	// Keep only a scalar energy integral for the whole uninterrupted run.
	// A read at t accounts for the previous sample over [previous, t).
	if len(h.dots) > 0 {
		h.elapsed += dt
		h.microWSeconds += float64(h.dots[len(h.dots)-1].micro) * dt.Seconds()
	}
	edge := s.At.Add(-time.Minute)
	h.dots = append(h.dots, point{s.At, -b.Microwatts.N})
	for len(h.dots) > 1 && !h.dots[1].at.After(edge) {
		h.dots = h.dots[1:]
	}
	if len(h.dots) > 120 {
		h.dots = h.dots[len(h.dots)-120:]
	}
	h.Peak, h.Mean, h.Window = Number{}, Number{}, 0
	var area float64
	for i, p := range h.dots {
		if !p.at.Before(edge) && (!h.Peak.OK || p.micro > h.Peak.N) {
			h.Peak = value(p.micro)
		}
		if i == 0 {
			continue
		}
		earlier := h.dots[i-1]
		start := earlier.at
		if start.Before(edge) {
			start = edge
		}
		width := p.at.Sub(start)
		// Left endpoint sample-and-hold. Irregularly spaced samples have different weights.
		area += float64(earlier.micro) * width.Seconds()
		h.Window += width
	}
	if h.Window >= 5*time.Second {
		h.Mean = value(int64(math.Round(area / h.Window.Seconds())))
	}
}

// Each bar represents one observed snapshot. Missing data never generates
// a zero-valued bar. The scale is local to the retained observations.
func (h Trend) bars() string {
	if len(h.dots) < 2 {
		return ""
	}
	bars := []rune("▁▂▃▄▅▆▇█")
	high := int64(1)
	start := h.last.Add(-time.Minute)
	for _, p := range h.dots {
		if !p.at.Before(start) && p.micro > high {
			high = p.micro
		}
	}
	out := make([]rune, 0, 12)
	for _, p := range h.dots {
		if !p.at.Before(start) {
			out = append(out, bars[(p.micro*7+high/2)/high])
		}
	}
	if len(out) > 18 {
		out = out[len(out)-18:]
	}
	return string(out)
}

func (h Trend) sessionStats() (duration, mean, energy string) {
	if h.elapsed < 5*time.Second {
		return noData, noData, noData
	}
	sec := int64(h.elapsed / time.Second)
	duration = fmt.Sprintf("%02d:%02d:%02d", sec/3600, sec/60%60, sec%60)
	mean = power(int64(math.Round(h.microWSeconds/h.elapsed.Seconds())), 2)
	wh := h.microWSeconds / 3.6e9
	energy = fmt.Sprintf("%.3f Wh", wh)
	if wh > 0 && wh < 0.0005 {
		energy = "<0.001 Wh"
	}
	return
}
