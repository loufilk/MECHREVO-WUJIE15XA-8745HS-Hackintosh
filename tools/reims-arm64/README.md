# Windows x64 上的 macOS 27.2.1 ARM64 实验

实验对象为机械革命 X5HP4NAG，Ryzen 7 H 255、32 GiB、Radeon 780M（1002:1900）。使用 Windows 11 下的 QEMU vmapple 和多线程 TCG，CPU 由软件翻译，图形通过 Reims-vGPU 转到宿主 Vulkan。无需启动 U 盘、物理盘直通、WHPX、OpenCore 或修改 Windows 启动项。软件转译较慢，建议接电并关闭占用大量内存的程序。

## 复现

使用 Windows x64 和 Python 3.11+，从本仓库根目录执行。默认数据根目录为 `D:\Reims-macOS27\work\reims`。如需更改，给**每条**命令传同一个 `--root E:\ReimsLab`。使用本地 NTFS 数据盘和较短的路径。IPSW 约 23.84 GiB，虚拟盘逻辑容量 64 GiB，首次恢复之前建议总共预留 95 GiB。不要将数据目录放入仓库。

```powershell
$tool = 'tools/reims-arm64/reims27.py'
python -B $tool prepare
python -B $tool download
python -B $tool create
python -B $tool check
python -B $tool first-boot
python -B $tool status
```

1. `prepare` 校验并解包固定版本。主机必须支持 Vulkan。`download` 从 [Apple CDN](https://updates.cdn-apple.com/2026FallFCS/c202a724-db7e-4d56-917b-110aa0226507/UniversalMac_27.2.1_26B131_Restore.ipsw) 下载 [26B131](https://ipsw.me/download/VirtualMac2,1/26B131)，支持 32 MiB 分块续传，默认最多 8 个并发请求。可用 `$env:REIMS_JOBS='4'` 降低并发。每次续传重新校验已有块，完整 SHA-256 匹配后才生成 IPSW。脚本不重新分发镜像。
2. `create` 创建名为 `arm27` 的独立虚拟机。恢复程序需要联网向 Apple 请求签名，可能因签名窗口或网络状况失败。同名机器和已有的 `vm` 目录会阻止重新创建。虚拟机使用用户态 NAT，不做 SSH 转发。声音暂时关闭，诊断日志开启。
3. `check` 在停机时检查实际生成的 QEMU 启动命令，不打印虚拟机身份。`first-boot` 会在后台创建加密数据卷，首次来宾重启时通过 `-no-reboot` 退出 QEMU。等待 `status` 显示 `stopped`，并查看 `vm\logs\serial.log` 和 `vm\logs\qemu.log`，不要在这期间强制关机或重复恢复。
4. 关机后才运行下方的 `finish-eacs`，并阅读它的输出。若明确要求再做一次首次启动，按提示重做 `first-boot`、等待停止并再次 `finish-eacs`。详见 [Reims 首次启动说明](https://github.com/steelbrain/reims-vgpu/blob/d06718de7bf23fa45668bd84c056a1ec6045c893/crates/reims-restore/docs/design.md#the-data-volume-by-eacs)。完成后执行 `start`，再次打开已配置的机器也只需 `start`。

```powershell
python -B $tool finish-eacs
python -B $tool start
python -B $tool status
```

优先通过 macOS 菜单关机。`python -B $tool stop` 发送正常关机请求并等待，无强制断电超时。初始设置界面可能不响应关机快捷键。重启前先确认状态。完整的磁盘、临时文件、数据、配置和日志都在数据根目录中，可能含有设备身份，切勿上传。

## 上游选择

[Windows 预构建版 d06718d](https://github.com/steelbrain/reims-vgpu/releases/tag/nightly-2026-12-12.d06718d) 和 [Ambrosia 0.1.3](https://github.com/steelbrain/ambrosia/releases/tag/v0.1.3) 按 SHA-256 固定。下列五个 PR 的合并提交均为这个 Reims 版本的祖先，本分支通过使用该发行包集成。仓库只提供本机配置和控制工具，没有重编译 Reims。

| 上游变更 | 本机处理 |
| --- | --- |
| [#203 · 174bf1a](https://github.com/steelbrain/reims-vgpu/pull/203) | 采用 Windows ARM64 多线程 TCG 和 4 个虚拟核心。该报告的 RTX 3060 成绩不能推算 780M 帧率。 |
| [#202 · 2ef1d5e](https://github.com/steelbrain/reims-vgpu/pull/202) | 在 NTFS 上恢复稀疏系统盘，用离线步骤完成 EACS。 |
| [#224 · 2bd70a0](https://github.com/steelbrain/reims-vgpu/pull/224) | 提供共享 GPU 内存池，启动前检查 RAM 后端和共享选项。实际协商需看驱动日志。 |
| [#229 · d15b44b](https://github.com/steelbrain/reims-vgpu/pull/229) | 引入 Windows 高精度计时器。 |
| [#234 · 0f00a9d](https://github.com/steelbrain/reims-vgpu/pull/234) | 复用未变化的复制结果，减少重复传输。 |

选择 8 GiB 内存为 Windows 和核显保留余量，初始分辨率设置为 1280×800、60 Hz。相对 1920×1080，每帧像素数约少 51%，刷新率设置不代表实测帧率。[Linux 780M 实验](https://github.com/steelbrain/experiment-macOS-arm64-on-linux-x86) 与 [Windows 780M 的 Tahoe 解码故障](https://github.com/Nwflower/Reims-Go/issues/149) 仅作交叉参考。[Stambha](https://github.com/garvitsurana271/stambha) 的 AMD 路径仍列为实验性，没有把它的启动组件混入本镜像。[#275](https://github.com/steelbrain/reims-vgpu/pull/275) 的暂存区分配改动晚于本构建，未计入本次验证。

## 验证

`python -B -m unittest discover -s tools/reims-arm64 -v` 使用模拟 HTTP 响应，不访问 Apple，不修改虚拟磁盘。真实验证时需要分别检查系统版本、ARM64 内核、显示输出、设置助理、用户桌面与实际 Metal 渲染。进入系统后可在来宾终端运行 `sw_vers`、`uname -m`、`system_profiler SPDisplaysDataType` 验证版本、架构与 Metal 声明。最后一项不能单独证明图形负载稳定。
