// SPDX-License-Identifier: MIT
package main

// A single copied registry dictionary per service and poll. The platform
// bridge owns its lifetime. Only this allowlist is interpreted.
type properties interface {
	text(key string) string
	num(key string) Number
	flag(key string) Number
	group(key string) properties
}

func packFrom(p properties) Battery {
	if p == nil {
		return Battery{}
	}
	r := RawBattery{Maker: p.text("Manufacturer"), Model: p.text("Model"), Installed: p.flag("BatteryInstalled")}
	if !r.isO80() {
		return Battery{}
	}
	r.External = p.flag("ExternalConnected")
	r.Charging = p.flag("IsCharging")
	r.Capacity = p.num("CurrentCapacity")
	r.Maximum = p.num("MaxCapacity")
	r.Voltage = p.num("Voltage")
	r.Amps = p.num("Amperage")
	r.Instant = p.num("InstantAmperage")
	r.Temperature = p.num("Temperature")
	r.Cycles = p.num("CycleCount")
	r.PDState = p.num("PdContractSent")
	r.PDMV = p.num("PdReqMv")
	r.PDMA = p.num("PdReqMa")
	return normalize(r)
}

func panelFrom(p properties) (Number, Number) {
	if p == nil {
		return Number{}, Number{}
	}
	tier := parseTier(p.text("jinghu-perf-diag"))
	// A generic monitor or a different board may also publish "brightness".
	if !tier.OK {
		return Number{}, Number{}
	}
	params := p.group("IODisplayParameters")
	if params == nil {
		return tier, Number{}
	}
	br := params.group("brightness")
	if br == nil {
		return tier, Number{}
	}
	current, maximum := br.num("value"), br.num("max").within(1, 65535)
	if !maximum.OK || br.num("min") != value(0) || !current.within(0, maximum.N).OK {
		return tier, Number{}
	}
	// Relative position in the driver's DBV range, not luminance in nits.
	return tier, value((current.N*100 + maximum.N/2) / maximum.N)
}

type registry struct {
	// Callbacks complete synchronously. A partial enumeration is unusable.
	batteries, panels func(visit func(properties, uint64)) bool
}

func (r registry) collect(s *Snapshot) {
	s.Pack, s.Session, s.Tier, s.Brightness = Battery{}, 0, Number{}, Number{}
	found := 0
	ok := r.batteries(func(d properties, id uint64) {
		if b := packFrom(d); b.Identified {
			found++
			s.Pack, s.Session = b, id
		}
	})
	if !ok || found != 1 {
		s.Pack, s.Session = Battery{}, 0
	}
	found = 0
	ok = r.panels(func(d properties, _ uint64) {
		if t, b := panelFrom(d); t.OK {
			found++
			s.Tier, s.Brightness = t, b
		}
	})
	if !ok || found != 1 {
		s.Tier, s.Brightness = Number{}, Number{}
	}
}
