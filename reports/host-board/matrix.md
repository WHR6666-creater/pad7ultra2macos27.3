# 双编译器整板回放

在两份分别由 MSVC 与 Clang 构建的 Windows x64 动态库中，对各自的全部 46 个公共接口进行调用。每套累计 127,767 次，逐模块对照独立参考，调用分布和检查结果一致。次数是主机调用数，不能当作独立单元测试数或实机验证数。

包含启动及低地址内存、CPU 与日志、存储、显示与输入、G925 接口模拟、无线、音频和充电。没有执行目标机器码、连接硬件或触发系统功能。

| C 接口 | 每套调用次数 |
|---|---:|
| jh_boot_review | 16 |
| jh_charge_event | 2,023 |
| jh_contract_check | 185 |
| jh_cpu_affinity | 7 |
| jh_cpu_boot_check | 1,929 |
| jh_cpu_counter_to_mach | 8,210 |
| jh_cpu_delay_to_counter | 8,209 |
| jh_digitizer_decode | 4,157 |
| jh_digitizer_descriptor | 14 |
| jh_digitizer_feature | 14 |
| jh_digitizer_pad | 75 |
| jh_digitizer_touch | 396 |
| jh_dynamic_validate | 15 |
| jh_fixed5_overlap | 5 |
| jh_gop_validate | 504 |
| jh_hid_encode | 2,030 |
| jh_hob_review | 2,115 |
| jh_log_read | 256 |
| jh_outside_account | 1,144 |
| jh_pcm_replay | 35 |
| jh_pd_capture | 3,242 |
| jh_pd_session_step | 120 |
| jh_plan | 2 |
| jh_platform_check | 2 |
| jh_pogo_drop | 11 |
| jh_pogo_frame | 36 |
| jh_power_decode | 4,096 |
| jh_pps_check | 4,096 |
| jh_radio_decode | 22,446 |
| jh_radio_init | 448 |
| jh_radio_step | 4,523 |
| jh_radio_uart_issues | 401 |
| jh_raw_decode | 800 |
| jh_raw_filter | 160 |
| jh_scan_series | 1,224 |
| jh_span_bound | 46 |
| jh_table_review | 924 |
| jh_thp_frame | 2,038 |
| jh_thp_init | 14 |
| jh_ufs_complete | 1,084 |
| jh_ufs_handoff_check | 324 |
| jh_ufs_next | 817 |
| jh_ufs_open | 867 |
| jhmb_alias_contract | 5,184 |
| jhmb_finish | 210 |
| jhmb_step | 43,313 |

[核对记录](matrix.json)
