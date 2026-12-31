// SPDX-License-Identifier: MIT
package main

import (
	"fmt"
	"math"
	"strings"
	"time"
)

// Only the display rate and title style can be changed. None of the actions
// write through to a power, display or performance service.
type meter struct {
	snap                                        Snapshot
	history                                     Trend
	seconds                                     int
	compact, paused, systemAsleep, screenAsleep bool
}

func (m meter) active() bool {
	return !m.paused && !m.systemAsleep && !m.screenAsleep
}
func (m meter) interval() time.Duration {
	switch m.seconds {
	case 5, 10, 30:
		return time.Duration(m.seconds) * time.Second
	default:
		return 10 * time.Second
	}
}
func (m *meter) reset() {
	m.history = Trend{}
	m.snap = Snapshot{}
}
func (m *meter) tick(read func() Snapshot) {
	if !m.active() {
		return
	}
	m.snap = read()
	m.history.add(m.snap, m.interval())
}

func unit(v Number, format string) string {
	if !v.OK {
		return noData
	}
	return fmt.Sprintf(format, v.N)
}
func label(v Number, options ...string) string {
	if !v.within(0, int64(len(options))-1).OK {
		return noData
	}
	return options[v.N]
}

func hz(rate float64) string {
	if math.IsNaN(rate) || rate < 1 || rate > 1000 {
		return noData
	}
	return strings.TrimRight(strings.TrimRight(fmt.Sprintf("%.2f", rate), "0"), ".") + " Hz"
}

func cleanBuild(s string) string {
	if len(s) < 4 || len(s) > 16 {
		return noData
	}
	for _, c := range s {
		if !(c >= '0' && c <= '9' || c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z') {
			return noData
		}
	}
	if s != targetBuild {
		return s + "   ·   非目标版本"
	}
	return s
}

type view struct {
	title, tip string
	lines      map[string]string
}

func (m meter) render() view {
	s, h := m.snap, m.history
	b := s.Pack
	tier, targets := reference(s.Tier)
	load, mean, peak, request, watts, stamp := noData, noData, noData, noData, noData, noData
	if h.Load.OK {
		load = fmt.Sprintf("%.1f%%", float64(h.Load.N)/10)
	}
	if h.Mean.OK {
		mean = fmt.Sprintf("%.0f 秒均值   %s", math.Floor(h.Window.Seconds()), power(h.Mean.N, 2))
	}
	if h.Peak.OK {
		peak = power(h.Peak.N, 2)
	}
	if b.RequestMV.OK && b.RequestMA.OK {
		request = fmt.Sprintf("%d mV  /  %d mA", b.RequestMV.N, b.RequestMA.N)
	}
	if b.Microwatts.OK {
		watts = power(b.Microwatts.N, 2)
	}
	if !s.At.IsZero() {
		stamp = s.At.Format("15:04:05")
	}
	title := b.title(m.compact)
	state := b.direction()
	if !b.Identified {
		state = "未识别到 O80 电池"
	}
	if !m.active() {
		title = "O1  暂停"
		state = "已暂停采样"
	}
	if !h.Mean.OK {
		switch {
		case b.External == value(1):
			mean = "外接时暂停统计"
		case len(h.dots) > 0:
			mean = "等待下一次读数"
		default:
			mean = "等待连续放电读数"
		}
	}
	tip := fmt.Sprintf("Jinghu Meter  ·  %s  %s\n电量  %s     电池温度  %s\nCPU  %s     读取于  %s",
		state, watts, unit(b.Percent, "%d%%"), b.temp(), load, stamp)
	elapsed, avg, energy := h.sessionStats()
	rows := map[string]string{
		"elapsed":    "连续放电    " + elapsed,
		"avg":        "本段均值    " + avg,
		"energy":     "估算耗电    " + energy,
		"net":        state + "    " + watts,
		"mean":       mean,
		"pack":       "电池    " + unit(b.Percent, "%d%%") + "    ·    " + b.temp(),
		"bars":       h.bars(),
		"peak":       "近一分钟采样峰值    " + peak,
		"input":      "外接电源    " + label(b.External, "未连接", "已连接"),
		"volts":      "电池电压    " + unit(b.MV, "%d mV"),
		"amps":       "电池电流    " + unit(b.MA, "%+d mA"),
		"cycles":     "循环次数    " + unit(b.Cycles, "%d"),
		"pd":         "PD 请求    " + request,
		"cpu":        "CPU 负载    " + load,
		"thermal":    "系统热状态    " + label(s.Thermal, "正常", "偏热", "较高", "过热"),
		"tier":       "调度    " + tier,
		"targets":    targets,
		"low":        "系统低电量模式    " + label(s.LowPower, "关闭", "开启"),
		"display":    "主屏模式    " + hz(s.RefreshHz),
		"brightness": "背光驱动值    " + unit(s.Brightness, "%d%%"),
		"memory":     "可见内存    " + gib(s.Memory.Total),
		"active":     "活跃    " + gib(s.Memory.Active),
		"wired":      "不可换出内存    " + gib(s.Memory.Wired),
		"compressed": "压缩存储占用    " + gib(s.Memory.Compressed),
		"build":      "系统构建    " + cleanBuild(s.Build),
		"rate":       fmt.Sprintf("采样间隔    %d 秒", int(m.interval()/time.Second)),
		"pause":      "暂停采样",
		"time":       "读取于 " + stamp + "    ·    驱动快照",
	}
	if m.paused {
		rows["pause"] = "继续采样"
	}
	if !m.active() {
		rows["time"] = "暂停期间不读取传感器"
	}
	if !b.Microwatts.OK {
		rows["net"] = state
	}
	return view{title, tip, rows}
}
