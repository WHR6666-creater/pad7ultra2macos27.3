// SPDX-License-Identifier: MIT
//go:build darwin && arm64

// AppKit menu-bar accessory. Every Cocoa call and timer callback runs on
// the original application thread. No helper, shell, files or login item.
package main

import (
	"fmt"
	"os"
	"runtime"
	"time"

	"github.com/ebitengine/purego/objc"
)

func init() { runtime.LockOSThread() }

var selectors = map[string]objc.SEL{}

func sel(s string) objc.SEL {
	if cached := selectors[s]; cached != 0 {
		return cached
	}
	val := objc.RegisterName(s)
	selectors[s] = val
	return val
}
func cls(name string) objc.ID { return objc.ID(objc.GetClass(name)) }
func ns(text string) objc.ID  { return cls("NSString").Send(sel("stringWithUTF8String:"), text) }
func responds(id objc.ID, name string) bool {
	return id != 0 && objc.Send[bool](id, sel("respondsToSelector:"), sel(name))
}
func pool() objc.ID                      { return cls("NSAutoreleasePool").Send(sel("new")) }
func sendTitle(id objc.ID, title string) { id.Send(sel("setTitle:"), ns(title)) }

type app struct {
	meter
	io                                               native
	cocoa, bar, button, handler, menu, timer, center objc.ID
	items                                            map[string]objc.ID
	choices                                          map[int]objc.ID
	brief                                            objc.ID
	old                                              view
}

func (a *app) callback(name string, action func()) objc.MethodDef {
	thread, main, dispatch := cls("NSThread"), sel("isMainThread"), sel("performSelectorOnMainThread:withObject:waitUntilDone:")
	return objc.MethodDef{Cmd: sel(name + ":"), Fn: func(self objc.ID, cmd objc.SEL, _ objc.ID) {
		// Workspace notifications may be delivered outside the main loop.
		if !objc.Send[bool](thread, main) {
			self.Send(dispatch, cmd, objc.ID(0), false)
			return
		}
		p := pool()
		defer p.Send(sel("drain"))
		action()
	}}
}

func (a *app) install() error {
	methods := []objc.MethodDef{
		a.callback("poll", a.poll),
		a.callback("resetStatistics", a.restart),
		a.callback("pause", func() { a.paused = !a.paused; a.restart() }),
		a.callback("compact", func() { a.compact = !a.compact; a.display() }),
		a.callback("stop", func() { a.uninstall(); a.cocoa.Send(sel("terminate:"), objc.ID(0)) }),
		a.callback("willSleep", func() { a.systemAsleep = true; a.restart() }),
		a.callback("didWake", func() { a.systemAsleep = false; a.restart() }),
		a.callback("screenOff", func() { a.screenAsleep = true; a.restart() }),
		a.callback("screenOn", func() { a.screenAsleep = false; a.restart() }),
	}
	for _, seconds := range []int{5, 10, 30} {
		methods = append(methods, a.callback(fmt.Sprintf("rate%d", seconds), func() {
			if a.seconds != seconds {
				a.seconds = seconds
				a.restart()
			}
		}))
	}
	controller, err := objc.RegisterClass("JinghuMeterController", objc.GetClass("NSObject"), nil, nil, methods)
	if err != nil {
		return err
	}
	a.handler = objc.ID(controller).Send(sel("new"))
	if a.handler == 0 {
		return fmt.Errorf("cannot create AppKit target")
	}
	a.center = cls("NSWorkspace").Send(sel("sharedWorkspace")).Send(sel("notificationCenter"))
	for name, action := range map[string]string{
		"NSWorkspaceWillSleepNotification":       "willSleep:",
		"NSWorkspaceDidWakeNotification":         "didWake:",
		"NSWorkspaceScreensDidSleepNotification": "screenOff:",
		"NSWorkspaceScreensDidWakeNotification":  "screenOn:",
	} {
		a.center.Send(sel("addObserver:selector:name:object:"), a.handler, sel(action), ns(name), objc.ID(0))
	}
	return nil
}

func (a *app) cancel() {
	if a.timer != 0 {
		a.timer.Send(sel("invalidate"))
		a.timer.Send(sel("release"))
		a.timer = 0
	}
}
func (a *app) uninstall() {
	a.cancel()
	a.center.Send(sel("removeObserver:"), a.handler)
	cls("NSStatusBar").Send(sel("systemStatusBar")).Send(sel("removeStatusItem:"), a.bar)
	a.bar.Send(sel("release"))
	a.io.close()
}
func (a *app) restart() {
	a.cancel()
	a.reset()
	if !a.active() {
		a.display()
		return
	}
	seconds := a.interval().Seconds()
	a.timer = cls("NSTimer").Send(sel("scheduledTimerWithTimeInterval:target:selector:userInfo:repeats:"),
		seconds, a.handler, sel("poll:"), objc.ID(0), true)
	if a.timer == 0 {
		a.paused = true
		a.display()
		return
	}
	a.timer.Send(sel("retain"))
	a.timer.Send(sel("setTolerance:"), seconds*0.2)
	// Keep the current measurement visible while the menu is open.
	cls("NSRunLoop").Send(sel("currentRunLoop")).Send(sel("addTimer:forMode:"), a.timer, ns("NSEventTrackingRunLoopMode"))
	a.poll()
}
func (a *app) poll() {
	a.tick(a.io.sample)
	a.display()
}

func check(id objc.ID, on bool) {
	state := int64(0)
	if on {
		state = 1
	}
	id.Send(sel("setState:"), state)
}
func (a *app) display() {
	v := a.render()
	if a.old.title != v.title {
		sendTitle(a.button, v.title)
	}
	if a.old.tip != v.tip {
		a.button.Send(sel("setToolTip:"), ns(v.tip))
		a.button.Send(sel("setAccessibilityLabel:"), ns(v.tip))
	}
	for key, item := range a.items {
		text := v.lines[key]
		if previous, ok := a.old.lines[key]; ok && previous == text {
			continue
		}
		sendTitle(item, text)
		item.Send(sel("setHidden:"), text == "")
	}
	check(a.brief, a.compact)
	for seconds, item := range a.choices {
		check(item, time.Duration(seconds)*time.Second == a.interval())
	}
	a.old = v
}

// Menus own their children. Stable menu items allow text updates without
// tearing down tracking, keyboard selection or VoiceOver focus.
func menu(title string) objc.ID {
	m := cls("NSMenu").Send(sel("alloc")).Send(sel("initWithTitle:"), ns(title))
	m.Send(sel("setAutoenablesItems:"), false)
	return m
}
func split(m objc.ID) { m.Send(sel("addItem:"), cls("NSMenuItem").Send(sel("separatorItem"))) }
func (a *app) item(m objc.ID, key, text, icon, action, shortcut string) objc.ID {
	var cmd objc.SEL
	if action != "" {
		cmd = sel(action + ":")
	}
	row := m.Send(sel("addItemWithTitle:action:keyEquivalent:"), ns(text), cmd, ns(shortcut))
	if action != "" {
		row.Send(sel("setTarget:"), a.handler)
	}
	if icon != "" {
		if iconImage := cls("NSImage").Send(sel("imageWithSystemSymbolName:accessibilityDescription:"), ns(icon), objc.ID(0)); iconImage != 0 {
			row.Send(sel("setImage:"), iconImage)
		}
	}
	if key != "" {
		a.items[key] = row
	}
	return row
}
func (a *app) info(m objc.ID, text string) {
	line := a.item(m, "", text, "", "", "")
	line.Send(sel("setEnabled:"), false)
}
func (a *app) line(m objc.ID, key, icon string) {
	a.item(m, key, noData, icon, "", "")
}
func (a *app) sub(m objc.ID, key, text, icon string) objc.ID {
	row := a.item(m, key, text, icon, "", "")
	child := menu(text)
	row.Send(sel("setSubmenu:"), child)
	child.Send(sel("release"))
	return child
}
func (a *app) setupMenu() {
	a.items = make(map[string]objc.ID)
	a.choices = make(map[int]objc.ID)
	a.menu = menu("Jinghu Meter")
	m := a.menu
	a.info(m, "JINGHU  ·  电池净功率")
	a.line(m, "net", "bolt")
	a.line(m, "bars", "waveform.path.ecg")
	a.line(m, "mean", "clock")
	p := a.sub(m, "pack", "电池与供电", "battery.75")
	a.line(p, "volts", "")
	a.line(p, "amps", "")
	a.line(p, "cycles", "")
	a.line(p, "peak", "")
	split(p)
	a.line(p, "elapsed", "clock")
	a.line(p, "avg", "")
	a.line(p, "energy", "")
	a.item(p, "", "重新计时", "", "resetStatistics", "")
	split(p)
	a.line(p, "input", "powerplug")
	a.line(p, "pd", "")
	a.info(p, "请求档位不代表充电器实际输出")
	split(m)
	a.line(m, "cpu", "cpu")
	a.line(m, "thermal", "thermometer.medium")
	perf := a.sub(m, "tier", "调度与屏幕", "speedometer")
	a.info(perf, "四簇 CPU 参考目标  ·  非实时频率")
	a.line(perf, "targets", "")
	a.info(perf, "A520  /  A725L  /  A725H  /  X925")
	split(perf)
	a.line(perf, "low", "leaf")
	a.line(perf, "display", "display")
	a.line(perf, "brightness", "sun.max")
	a.info(perf, "模式刷新率不代表应用帧率")
	mem := a.sub(m, "memory", "系统可见内存", "memorychip")
	a.line(mem, "active", "")
	a.line(mem, "wired", "")
	a.line(mem, "compressed", "")
	a.info(mem, "以上按系统页计数分别换算")
	split(m)
	a.line(m, "time", "")
	settings := a.sub(m, "rate", "采样间隔", "timer")
	for _, sec := range []int{5, 10, 30} {
		a.choices[sec] = a.item(settings, "", fmt.Sprintf("%d 秒", sec), "", fmt.Sprintf("rate%d", sec), "")
	}
	split(settings)
	a.brief = a.item(settings, "", "精简菜单栏标题", "", "compact", "")
	a.line(settings, "build", "")
	a.info(settings, "Jinghu Meter  "+appVersion+"   ·   只读")
	a.item(m, "pause", "暂停采样", "", "pause", "p")
	a.item(m, "", "退出 Jinghu Meter", "", "stop", "q")
	a.bar.Send(sel("setMenu:"), m)
	m.Send(sel("release"))
}

func run() error {
	a := &app{}
	if err := a.io.open(); err != nil {
		return err
	}
	p := pool()
	defer p.Send(sel("drain"))
	a.cocoa = cls("NSApplication").Send(sel("sharedApplication"))
	if a.cocoa == 0 {
		return fmt.Errorf("cannot open AppKit session")
	}
	a.cocoa.Send(sel("setActivationPolicy:"), int64(1)) // accessory
	if err := a.install(); err != nil {
		return err
	}
	a.io.start()
	a.bar = cls("NSStatusBar").Send(sel("systemStatusBar")).Send(sel("statusItemWithLength:"), float64(-1))
	a.bar.Send(sel("retain"))
	a.button = a.bar.Send(sel("button"))
	if a.button == 0 {
		return fmt.Errorf("cannot create menu bar item")
	}
	a.setupMenu()
	a.restart()
	a.cocoa.Send(sel("run"))
	return nil
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, "Jinghu Meter:", err)
		os.Exit(1)
	}
}
