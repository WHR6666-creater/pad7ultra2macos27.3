// SPDX-License-Identifier: MIT
//go:build darwin && arm64

package main

import (
	"syscall"
	"time"

	"github.com/ebitengine/purego/objc"
)

type native struct {
	bridge
	process objc.ID
}

func (n *native) open() error {
	const fw = "/System/Library/Frameworks/"
	if err := bindLibrary(fw+"AppKit.framework/AppKit", nil); err != nil {
		return err
	}

	n.connect(bindLibrary)
	return nil
}
func (n *native) start() {
	n.process = cls("NSProcessInfo").Send(sel("processInfo"))
	n.total = uint64(n.process.Send(sel("physicalMemory")))
	n.build, _ = syscall.Sysctl("kern.osversion")
}

func (n *native) sample() Snapshot {
	s := Snapshot{At: time.Now(), Build: n.build}
	n.read(&s)
	if responds(n.process, "thermalState") {
		s.Thermal = value(int64(n.process.Send(sel("thermalState")))).within(0, 3)
	}
	if responds(n.process, "isLowPowerModeEnabled") {
		s.LowPower = value(0)
		if objc.Send[bool](n.process, sel("isLowPowerModeEnabled")) {
			s.LowPower = value(1)
		}
	}

	return s
}
