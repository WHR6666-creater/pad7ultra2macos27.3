// SPDX-License-Identifier: MIT
package main

import (
	"bytes"
	"unicode/utf8"
)

// Unix ports and io_objects are uint32 even in a 64-bit process. CF
// objects are opaque references. The registry is always read-only.
type bridge struct {
	matching, matchingName               func(string) uintptr
	services                             func(uint32, uintptr, *uint32) int32
	next                                 func(uint32) uint32
	valid                                func(uint32) uint32
	releaseIO                            func(uint32) int32
	copyProps                            func(uint32, *uintptr, uintptr, uint32) int32
	entryID                              func(uint32, *uint64) int32
	releaseCF                            func(uintptr)
	typeID                               func(uintptr) uintptr
	dictType, strType, numType, boolType func() uintptr
	lookup                               func(uintptr, uintptr) uintptr
	newString                            func(uintptr, string, uint32) uintptr
	readString                           func(uintptr, *byte, int64, uint32) bool
	isFloat                              func(uintptr) bool
	readNumber                           func(uintptr, int64, *int64) bool
	readBool                             func(uintptr) bool
	mainDisplay                          func() uint32
	copyMode                             func(uint32) uintptr
	rate                                 func(uintptr) float64
	hostSelf                             func() uint32
	hostStats, hostStats64               func(uint32, int32, *uint32, *uint32) int32
	pageSize                             func() int32
	host, page                           uint32
	total                                uint64
	build                                string
	powerOK, displayOK, hostOK           bool
	sources                              registry
	keys                                 map[string]uintptr
}

// Fail independently. A board without battery/display telemetry can
// still show Darwin's CPU, memory and thermal information.
func (n *bridge) connect(bind func(string, map[string]any) error) {
	const fw = "/System/Library/Frameworks/"
	cfOK := bind(fw+"CoreFoundation.framework/CoreFoundation", map[string]any{
		"CFRelease": &n.releaseCF, "CFGetTypeID": &n.typeID,
		"CFDictionaryGetTypeID": &n.dictType, "CFStringGetTypeID": &n.strType,
		"CFNumberGetTypeID": &n.numType, "CFBooleanGetTypeID": &n.boolType,
		"CFDictionaryGetValue": &n.lookup, "CFStringCreateWithCString": &n.newString,
		"CFStringGetCString": &n.readString, "CFNumberGetValue": &n.readNumber,
		"CFNumberIsFloatType": &n.isFloat, "CFBooleanGetValue": &n.readBool,
	}) == nil
	n.powerOK = cfOK && bind(fw+"IOKit.framework/IOKit", map[string]any{
		"IOServiceMatching": &n.matching, "IOServiceNameMatching": &n.matchingName,
		"IOServiceGetMatchingServices": &n.services, "IOIteratorNext": &n.next,
		"IOIteratorIsValid": &n.valid, "IOObjectRelease": &n.releaseIO,
		"IORegistryEntryCreateCFProperties": &n.copyProps, "IORegistryEntryGetRegistryEntryID": &n.entryID,
	}) == nil
	n.displayOK = cfOK && bind(fw+"CoreGraphics.framework/CoreGraphics", map[string]any{
		"CGMainDisplayID": &n.mainDisplay, "CGDisplayCopyDisplayMode": &n.copyMode,
		"CGDisplayModeGetRefreshRate": &n.rate,
	}) == nil
	n.hostOK = bind("/usr/lib/libSystem.B.dylib", map[string]any{
		"mach_host_self": &n.hostSelf, "host_statistics": &n.hostStats,
		"host_statistics64": &n.hostStats64, "getpagesize": &n.pageSize,
	}) == nil
	n.keys = make(map[string]uintptr)
	n.sources = registry{
		batteries: func(fn func(properties, uint64)) bool {
			return n.powerOK && n.visit(n.matching("IOPMPowerSource"), true, fn)
		},
		panels: func(fn func(properties, uint64)) bool {
			return n.powerOK && n.visit(n.matchingName("backlight"), false, fn)
		},
	}

	if n.hostOK {
		n.host = n.hostSelf()
		n.page = uint32(n.pageSize())
	}
}
func (n *bridge) close() {
	for _, k := range n.keys {
		if k != 0 {
			n.releaseCF(k)
		}
	}
	n.keys = nil
}

// The matching dictionary is consumed by IOServiceGetMatchingServices,
// including on failure. The copied dictionary owns all borrowed values.
func (n *bridge) visit(query uintptr, token bool, fn func(properties, uint64)) bool {
	var it uint32
	if query == 0 || n.services(0, query, &it) != 0 || it == 0 {
		return false
	}
	defer n.releaseIO(it)
	for i := 0; i <= 32; i++ {
		service := n.next(it)
		if service == 0 {
			return n.valid(it) != 0
		}
		var dict uintptr
		var id uint64
		if token && n.entryID(service, &id) != 0 {
			id = 0
		}
		result := n.copyProps(service, &dict, 0, 0)
		n.releaseIO(service)
		if result != 0 || dict == 0 {
			return false
		}
		if n.typeID(dict) != n.dictType() {
			n.releaseCF(dict)
			return false
		}
		fn(cfProperties{n, dict}, id)
		n.releaseCF(dict)
	}
	return false
}

const cfUTF8 = 0x08000100

type cfProperties struct {
	n *bridge
	d uintptr
}

func (p cfProperties) get(k string, kind uintptr) uintptr {
	n := p.n
	key := n.keys[k]
	if key == 0 {
		key = n.newString(0, k, cfUTF8)
		n.keys[k] = key
	}
	if key == 0 {
		return 0
	}
	v := n.lookup(p.d, key)
	if v == 0 || n.typeID(v) != kind {
		return 0
	}
	return v
}
func (p cfProperties) text(k string) string {
	v := p.get(k, p.n.strType())
	var buf [256]byte
	if v == 0 || !p.n.readString(v, &buf[0], int64(len(buf)), cfUTF8) {
		return ""
	}
	end := bytes.IndexByte(buf[:], 0)
	if end < 0 || !utf8.Valid(buf[:end]) {
		return ""
	}
	return string(buf[:end])
}
func (p cfProperties) num(k string) Number {
	v := p.get(k, p.n.numType())
	var result int64
	const cfNumberSInt64 = 4
	if v == 0 || p.n.isFloat(v) || !p.n.readNumber(v, cfNumberSInt64, &result) {
		return Number{}
	}
	return value(result)
}
func (p cfProperties) flag(k string) Number {
	v := p.get(k, p.n.boolType())
	if v == 0 {
		return Number{}
	}
	if p.n.readBool(v) {
		return value(1)
	}
	return value(0)
}
func (p cfProperties) group(k string) properties {
	if v := p.get(k, p.n.dictType()); v != 0 {
		return cfProperties{p.n, v}
	}
	return nil
}

func (n *bridge) read(s *Snapshot) {
	s.RefreshHz = 0
	s.CPU = Ticks{}
	n.sources.collect(s)
	if n.displayOK {
		if mode := n.copyMode(n.mainDisplay()); mode != 0 {
			s.RefreshHz = n.rate(mode)
			n.releaseCF(mode)
		}

	}
	var cpu [4]uint32
	count := uint32(len(cpu))
	const hostCPULoadInfo = 3
	if n.hostOK && n.host != 0 && n.hostStats(n.host, hostCPULoadInfo, &cpu[0], &count) == 0 && count == 4 {
		s.CPU = Ticks{cpu[0], cpu[1], cpu[2], cpu[3], true}
	}
	var vm [128]uint32
	count = uint32(len(vm))
	const hostVMInfo64 = 4
	if !n.hostOK || n.host == 0 || n.hostStats64(n.host, hostVMInfo64, &vm[0], &count) != 0 || count > uint32(len(vm)) {
		count = 0
	}
	s.Memory = memory(vm[:count], n.page, n.total)

}
