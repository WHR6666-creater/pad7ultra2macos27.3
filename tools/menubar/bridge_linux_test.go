// SPDX-License-Identifier: MIT
//go:build linux && meterfixture

package main

import (
	"errors"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

// Exercise the same loaders, binding signatures, iteration, typed reads
// and ownership rules as the app, with a synthetic Linux library.
func TestBridgeFixture(t *testing.T) {
	lib := filepath.Join(t.TempDir(), "fixture.so")
	flags := []string{"-std=c11", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared", "-o", lib, "testdata/bridge.c"}
	if log, err := exec.Command("cc", flags...).CombinedOutput(); err != nil {
		t.Fatalf("%v: %s", err, log)
	}
	var control func(int32)
	var refs, ports func() int32
	if err := bindLibrary(lib, map[string]any{"fixtureScenario": &control, "fixtureRefs": &refs, "fixturePorts": &ports}); err != nil {
		t.Fatal(err)
	}
	if bindLibrary(lib, map[string]any{"missingMeterSymbol": &control}) == nil {
		t.Fatal("missing symbol")
	}
	checkOwned := func() {
		t.Helper()
		if refs() != 0 || ports() != 0 {
			t.Fatalf("leaked objects %d, ports %d", refs(), ports())
		}
	}
	setup := func(missing string) *bridge {
		b := &bridge{total: 13 << 30}
		b.connect(func(path string, symbols map[string]any) error {
			if missing != "" && strings.Contains(path, missing) {
				return errors.New("optional API unavailable")
			}
			if err := bindLibrary(lib, symbols); err != nil {
				t.Fatal(err)
			}
			return nil
		})
		return b
	}
	if bindLibrary(lib+".absent", nil) == nil {
		t.Fatal("accepted missing library")
	}
	b := setup("")
	d := cfProperties{b, 1}
	if d.group("unknown") != nil {
		t.Fatal("allocated non-allowlisted key")
	}
	reader := b.readString
	b.readString = func(_ uintptr, p *byte, _ int64, _ uint32) bool { *p = 0xff; return true }
	if d.text("Model") != "" {
		t.Fatal("invalid UTF-8")
	}
	b.readString = reader
	var s Snapshot
	for i := 0; i < 200; i++ {
		b.read(&s)
		if s.Pack.Microwatts != value(-4620000) || s.Pack.Percent != value(76) || s.Pack.CentiC != value(3140) ||
			s.Tier != value(2) || s.Brightness != value(50) || s.Session != 0x123456789abcdef0 ||
			s.RefreshHz != 119.88 || s.CPU != (Ticks{14, 8, 77, 1, true}) ||
			s.Memory.Active != value(1<<30) || s.Memory.Compressed != value(1<<28) {
			t.Fatalf("native call shape: %+v", s)
		}
		if refs() != 21 || ports() != 0 {
			t.Fatalf("cache or port leak %d %d", refs(), ports())
		}
	}
	for i, label := range []string{"invalid-iterator", "missing-token", "float-voltage", "bad-dict", "short-stats",
		"unbounded-iterator", "missing-properties", "match-failure", "not-boolean", "too-long", "no-mode"} {
		t.Run(label, func(t *testing.T) {
			control(int32(i + 1))
			b.read(&s)
			switch i + 1 {
			case 2:
				if s.Session != 0 || !s.Pack.Identified {
					t.Fatal(s)
				}
			case 3:
				if !s.Pack.Identified || s.Pack.Microwatts.OK {
					t.Fatal(s)
				}
			case 5:
				if s.CPU.Valid || s.Memory.Active.OK || !s.Pack.Identified {
					t.Fatal(s)
				}
			case 11:
				if s.RefreshHz != 0 || !s.Pack.Identified {
					t.Fatal(s)
				}
			default:
				if s.Pack.Identified || s.Session != 0 {
					t.Fatal(s)
				}
			}
			if ports() != 0 || refs() != 21 {
				t.Fatalf("release imbalance %d %d", ports(), refs())
			}
		})
	}
	b.close()
	checkOwned()
	control(0)
	for _, missing := range []string{"CoreFoundation", "IOKit", "CoreGraphics", "libSystem"} {
		t.Run(missing, func(t *testing.T) {
			b := setup(missing)
			b.read(&s)
			if s.Pack.Identified != (missing != "CoreFoundation" && missing != "IOKit") ||
				(s.RefreshHz != 0) != (missing != "CoreFoundation" && missing != "CoreGraphics") ||
				s.CPU.Valid != (missing != "libSystem") {
				t.Fatal(s)
			}
			b.close()
			checkOwned()
		})
	}
}
