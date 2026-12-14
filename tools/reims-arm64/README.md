# Windows x64 上的 macOS 27.2.1 ARM64 实验

实验对象为机械革命 X5HP4NAG，Ryzen 7 H 255、32 GiB、Radeon 780M（1002:1900）。使用 Windows 11 下的 QEMU vmapple 和多线程 TCG，CPU 由软件翻译，图形通过 Reims-vGPU 转到宿主 Vulkan。无需启动 U 盘、物理盘直通、WHPX、OpenCore 或修改 Windows 启动项。软件转译较慢，建议接电并关闭占用大量内存的程序。

## X5HP4NAG 测试记录 · 2026-12-14

**已进入 macOS 27.2.1（26B131）arm64 访达桌面。** 4 vCPU、8 GiB、1280×800。独立程序报告默认设备 AMD Radeon 780M Graphics，系统信息报告 Metal 3、6 GB 显存。显存数值为虚拟设备声明。测试使用宿主电池，实际功耗和首次登录后的后台任务随时间变化。未验证音频、睡眠或长时办公稳定性。

| 桌面与 Metal 基线 | 本机结果 |
| --- | --- |
| 首次访达新窗口 | ⌘N 后 31.81 秒观察到窗口，关闭约 4.75 秒 |
| 再开三次 | 21.29、20.54、21.06 秒，中位数 21.06 秒。关闭中位数 2.31 秒 |
| 主目录、动画偏好、降低透明度试验 | 再开三次 26.31、27.06、28.06 秒，未证实改善，已撤回。电池频率、后台负载及挂载卷也有变化，无法据此判定某个选项使系统变慢 |
| 计算 | 262144 个整数 × 14 次，CPU 全量比对 0 错误。预热后提交到完成中位数 2.761 ms，P95 3.581 ms |
| 800×500 三角形 | 预热后 180 帧，11.826 秒，串行吞吐 15.22 帧/秒。每帧墙钟耗时中位数 60.693 ms，P95 104.646 ms，最大 163.074 ms |
| 呈现与宿主 | 观测到 121 个递增呈现时间戳，间隔中位数 67.756 ms，可能漏采。检测到三角形期间 QEMU 3D 引擎 17 样本平均 1.80%，峰值 2.31%，此前终端静止时 14 个样本平均 0.30% |

以上数据使用原版 1 GiB TCG 缓存。Metal 计算、绘图退出码均为 0。首轮脚本的日期命令路径已改正为 `/bin/date`，原始计时使用单调时钟和独立宿主采样。三角形呈色正常，另有设置助理 Liquid Glass 预览局部绿色的反馈，尚未定位原因。此测试无法证明桌面、视频或所有着色器都能正确渲染。可选的 [Rust 启动控制器与缓存对照](engine/README.md) 尚未在 macOS 桌面复测。

| 阶段 | 本机结果 |
| --- | --- |
| 创建虚拟盘并恢复系统 | 约 7 分 52 秒，不含下载 |
| 首次初始化数据卷 | 约 9 分 39 秒，一轮完成，离线 finish-eacs 确认下一次进入设置助理 |
| Reims 自带窗口 | 启动屏错行，约 35 分钟仍未确认桌面合成画面，随后来宾正常关机。窗口曾被最小化，无法从结果单独认定根因。 |
| 同一块盘再次冷启动，固定 1280×800 | 第 61 秒仍是进度条，第 178 到 198 秒之间首次提交 IOSurface，第 445 秒已见欢迎画面，第 593 秒确认语言选择页。重新启动与显示方式都发生了改变，不能分离二者的影响。 |
| 运行中连接 | 3 次独立启动 Python 进程，读取并在 Tk 中解码一帧，分别用 1.335、1.301、1.201 秒 |
| 暂停并恢复执行 | QMP 暂停 7 秒后恢复执行并读出一帧，两次进程调用合计约 1.89 秒。第二次暂停约 75 秒后，通过 open 的自动恢复路径读帧约 1.69 秒。两次均未弹出查看窗口，长时间暂停、主机待机后的恢复未测。 |

冷启动还达不到 60 秒。H 255 和 ARM64 客体指令集不同，Reims 用软件转译 CPU，780M 负责图形。实际从启动到第一张 IOSurface 期间，1 GiB 的翻译缓存没有整池清空，直到第 311 到 354 秒之间才观察到第一次清空。增大缓存无法消除前段冷启动开销。另有 HEVC Main 4:4:4 图块硬解不支持的警告，[该路径会回落软件解码](https://github.com/steelbrain/reims-vgpu/blob/d06718de7bf23fa45668bd84c056a1ec6045c893/crates/reims-vgpu-video/src/paravirt/decoder.rs)。没有看到 DeviceLost 或 Reims 致命错误。

## 已有虚拟机的日常使用

```powershell
$tool = 'tools/reims-arm64/reims27.py'
python -B $tool open
```

- 推荐 `open`。停机时以固定分辨率启动，运行中直接连接，若通过 `park` 暂停过则先恢复。独立的 Tk 查看器只访问该实验目录里的 QMP 套接字。Windows 上优先使用临时 PPM 文件，无法设置临时属性时改用 PNG。交互时目标周期 50 ms，空闲且画面不变时自动降频。QMP 仍捕获完整帧，查看器跳过相同帧，只给 Tk 提交首尾变化行之间的数据。基础按键映射使用美式布局，Alt 映射为 Command。关闭窗口仅断开查看器。可用 `view` 使用上游终端查看器，按 Ctrl+] 断开。
- 短时离开可先关闭查看器，再使用 `python -B $tool park` 暂停执行。它保留约 9–10 GiB 进程工作集，不产生可在 Windows 重启后使用的存档。仅在来宾空闲时使用，避免打断应用写入、安装或更新。再次 `open` 即可恢复，`wake` 只恢复执行。仅恢复由当前工具暂停的同一进程，I/O 错误等状态不能自动恢复。以 `status` 的 `qemu` 字段判断暂停状态，`state` 反映进程还在运行。
- 长时间不用或准备重启 Windows 时，使用 `python -B $tool stop`，等待正常关机后再退出。暂停和关机之间优先选择正常关机以释放内存。可用 `probe` 测量已运行机器的画面读取和解码，无需操作来宾。上述秒数不包括屏幕实际刷新或输入响应。

## 复现

使用 Windows x64 和带 Tk 的 Python 3.11+，从本仓库根目录执行。默认数据根目录为 `D:\Reims-macOS27\work\reims`。如需更改，给**每条**命令传同一个 `--root E:\ReimsLab`。使用本地 NTFS 数据盘和较短的路径。IPSW 约 23.84 GiB，虚拟盘逻辑容量 64 GiB，首次恢复之前建议总共预留 95 GiB。不要将数据目录放入仓库。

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
4. 关机后才运行下方的 `finish-eacs`，并阅读它的输出。若明确要求再做一次首次启动，按提示重做 `first-boot`、等待停止并再次 `finish-eacs`。详见 [Reims 首次启动说明](https://github.com/steelbrain/reims-vgpu/blob/d06718de7bf23fa45668bd84c056a1ec6045c893/crates/reims-restore/docs/design.md#the-data-volume-by-eacs)。完成后执行 `open`。如只需启动后台进程则用 `start-headless`，`start` 保留上游原生窗口方式供对照。

```powershell
python -B $tool finish-eacs
python -B $tool open
python -B $tool status
```

优先通过 macOS 菜单关机。`python -B $tool stop` 发送正常关机请求并等待，无强制断电超时。初始设置界面可能不响应关机快捷键。重启前先确认状态。完整的磁盘、临时文件、数据、配置和日志都在数据根目录中，可能含有设备身份，切勿上传。

### 新建虚拟机的一次性自动初始化

参考 [Reims-Go 的 ARM 首次启动流程](https://github.com/Nwflower/reims-go/releases)，提供可选的 `python -B $tool bootstrap`。在 `create` 和 `check` 后、从未启动过的新机器上运行，可替代上文从 `first-boot` 到启动已初始化虚拟机的手工流程。它会等待同一个无窗口进程退出，确认停机后执行 `finish-eacs`，成功才启动后台虚拟机，此后用 `open` 查看。若出现暂停、PID 变化、恢复异常或需要另一次 EACS，自动流程会中止。中断等待不会强制结束虚拟机，之后请用 `status` 确认状态，按上文手工步骤继续。此入口由模拟测试覆盖，本机实际使用了分步命令。

## 本地诊断

### 780M 与设置助理

Reims 日志中 Vulkan 和运行时设备均为 Radeon 780M。Windows 通过该虚拟机进程对应的 3D 引擎计数器，每 750 ms 采样。设置助理静止时 12 个样本均为 0%。反复将指针移入、移出返回按钮时，15 个样本均值为 3.83%，峰值为 10.51%。单独测 6 次悬停，QMP 发送指针事件后首次观测到按钮变化的时间为 153、118、158、118、114、117 ms。该检测每约 35 ms 取一帧，只反映按钮变色，不包含 Windows 查看器等待及显示器刷新。此处只验证了来宾界面会使用宿主 GPU。

### 查看器

在这台机器的静态 1280×800 金门大桥壁纸上交替读帧，预热后各测 14 次，QMP 读取加隐藏 Tk 解码的中位数从 PNG 的 357.10 ms 降至 PPM 的 38.33 ms。设置助理白底页面同一指标从 120.85 ms 降至 40.94 ms。PPM 每帧约 2.93 MiB，临时文件可能在内存压力下落盘。此项不含显示器刷新，也不能代表来宾应用帧率。用 `python -B tools/reims-arm64/measure.py compare` 可复测。另见 [Metal 计算、绘图与访达测量流程](metal/README.md)。

PowerShell 7.2+ 中可运行 `& .\tools\reims-arm64\Get-ReimsStatus.ps1` 查询 QEMU 状态、运行秒数、来宾系统盘的读写总量、翻译缓存使用量、共享内存池和首帧提交情况。首次启动时串口可能长期停留在 `entering the kernel`，可以对比几次磁盘读写量，也可加 `-Capture` 将当前来宾显示器画面保存到数据根目录的 `frame.png`。该操作会覆盖上一次截图。截图可能含个人信息，请勿公开。可传入 `-Root E:\ReimsLab` 指定相同的自定义目录。脚本只读本虚拟机自带的本地 QMP 套接字，无需开启监听端口。

## 上游选择

[Windows 预构建版 d06718d](https://github.com/steelbrain/reims-vgpu/releases/tag/nightly-2026-12-12.d06718d) 和 [Ambrosia 0.1.3](https://github.com/steelbrain/ambrosia/releases/tag/v0.1.3) 按 SHA-256 固定。下列五个 PR 的合并提交均为这个 Reims 版本的祖先。可选控制器重新编译了 reims-ctl，沿用原版 QEMU、固件和图形库。

| 上游变更 | 本机处理 |
| --- | --- |
| [#203 · 174bf1a](https://github.com/steelbrain/reims-vgpu/pull/203) | 采用 Windows ARM64 多线程 TCG 和 4 个虚拟核心。该报告的 RTX 3060 成绩不能推算 780M 帧率。 |
| [#202 · 2ef1d5e](https://github.com/steelbrain/reims-vgpu/pull/202) | 在 NTFS 上恢复稀疏系统盘，用离线步骤完成 EACS。 |
| [#224 · 2bd70a0](https://github.com/steelbrain/reims-vgpu/pull/224) | 提供共享 GPU 内存池，启动前检查 RAM 后端和共享选项。实际协商需看驱动日志。 |
| [#229 · d15b44b](https://github.com/steelbrain/reims-vgpu/pull/229) | 引入 Windows 高精度计时器。 |
| [#234 · 0f00a9d](https://github.com/steelbrain/reims-vgpu/pull/234) | 复用未变化的复制结果，减少重复传输。 |

选择 8 GiB 内存为 Windows 和核显保留余量。初始窗口配置为 1280×800 个桌面逻辑点，刷新率为 60 Hz。无窗口启动时实际画面为 1280×800，本机有窗口启动时 QMP 读到的帧为 1600×1000。后者的每帧像素数比 1920×1080 少约 23%，60 Hz 是显示模式参数，实际帧率未测。按 **Ctrl + Alt + Win** 可将键盘控制权交还宿主。

[Linux 780M 实验](https://github.com/steelbrain/experiment-macOS-arm64-on-linux-x86) 与 [Windows 780M 的 Tahoe 解码故障](https://github.com/Nwflower/Reims-Go/issues/149) 仅作交叉参考。[Stambha](https://github.com/garvitsurana271/stambha) 的 AMD 路径仍列为实验性，没有把它的启动组件混入本镜像。[#275](https://github.com/steelbrain/reims-vgpu/pull/275) 的暂存区分配改动晚于本构建，未计入本次验证。

## 验证

`python -B -m unittest discover -s tools/reims-arm64 -v` 使用模拟 HTTP 响应，不访问 Apple，不修改虚拟磁盘。真实验证时需要分别检查系统版本、ARM64 内核、显示输出、设置助理、用户桌面与实际 Metal 渲染。进入系统后可在来宾终端运行 `sw_vers`、`uname -m`、`system_profiler SPDisplaysDataType` 验证版本、架构与 Metal 声明。最后一项不能单独证明图形负载稳定。
