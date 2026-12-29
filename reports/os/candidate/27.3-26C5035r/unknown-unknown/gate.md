# Jinghu 系统与 ABI 核对

目标为 macOS 27.3 正式版 26C62。输入为 candidate，核对结果为 **blocked**。

| 证据 | 内容 |
| --- | --- |
| profile | macos-27.3-26C5035r |
| ABI 架构 | arm64e |
| 最终解析 | 27.3 / 26C5035r / beta |
| 产物 | 待核 / 待核 / unknown |
| 清单 ABI | 缺失 |
| 产物 ABI | 缺失 |

本检查仅核对证据一致性。无法据此认定已编译、可启动或兼容实际硬件。

## 阻断项

- artifact.ProductBuildVersion.missing_or_invalid
- artifact.ProductVersion.missing_or_invalid
- artifact.manifest_mismatch
- artifact.target_not_confirmed
- manifest.abi.incomplete_or_extra
- manifest.abi.missing
- manifest.unresolved_source_blockers
- observation.missing
- resolved.target_not_confirmed
- system_version.missing
