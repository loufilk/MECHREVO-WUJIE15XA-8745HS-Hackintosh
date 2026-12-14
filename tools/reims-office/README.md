# 无界 15X 的 Tahoe 26 办公实验

目标机为 Ryzen 7 H 255、Radeon 780M（1002:1900）、32 GiB、Windows 11。先看打开窗口的等待、网页滚动、视频帧延迟，再判断能否日用。这里的 x86-64 来宾使用 WHPX，旧 ARM64 来宾使用 TCG。两者都是 Reims 的独立虚拟机。

## 运行边界

- 需要已授权的环境和自行取得的系统。[Tahoe 26 的许可协议](https://www.apple.com/legal/sla/docs/macOSTahoe.pdf)限于 Apple 品牌硬件。这台 PC 不符合其标准硬件条件。本仓库不分发 macOS、账号、固件、编译产物或用户磁盘。
- 控制器只负责已有实验机。目录布局沿用 [ARM 实验室](../reims-arm64)，工具链固定为 [Reims d06718d](https://github.com/steelbrain/reims-vgpu/tree/d06718de7bf23fa45668bd84c056a1ec6045c893)。默认工作区是 D 盘的 Reims-macOS27 下的 work。reims 和 office 分别有自己的 conf、data、tmp。已有的 office26 在 office/office26 中。
- 只在系统安装完毕、卸载安装介质并正常关机后启动日用模式。原版 [磁盘代码](https://github.com/steelbrain/reims-vgpu/blob/d06718de7bf23fa45668bd84c056a1ec6045c893/crates/reims-ctl/src/qemu.rs) 会在挂载安装盘时忽略刷写。启动前检查控制器和 QEMU 的摘要、虚拟机归属、磁盘、WHPX 命令、端口转发、宿主内存和剩余空间。只有通过此入口启动才做这些检查，它不能拦截绕开入口的并发启动。
- 不为性能而降低系统安全策略。不需要向局域网开放 QMP 或 SSH。不直通摄像头，视频合成测试不请求麦克风或摄像头权限。关闭查看器只断开显示，正常关机在来宾里操作，或使用 stop。该命令没有断电超时。

在仓库根目录执行下列命令。open 冷启动时使用宿主原生渲染窗口，已在无窗口模式运行时连接本地查看器。headless 冷启动便于测量，view 连接已有无窗口来宾。原生窗口和 QMP 查看器的显示延迟应分开记录。

```powershell
$tool = 'tools/reims-office'
python -B "$tool/office26.py" status
python -B "$tool/office26.py" check
python -B "$tool/office26.py" open
```

为使来宾只播放声音，虚拟机配置的双向音频应保持关闭。控制器在启动参数中单独添加 DirectSound 输出、单流 virtio-sound 和 HDA 输出，不添加输入设备。可在冷启动时加 `--silent` 省去这些设备。此处使用的 [Reims 声音实现](https://github.com/steelbrain/reims-vgpu/blob/d06718de7bf23fa45668bd84c056a1ec6045c893/docs/qemu.md#windows-hosts-sound)和配置只针对已固定的发行版。

登录后 `system_profiler SPAudioDataType` 显示唯一设备为 Apple Virtual Sound Device，默认双声道输出，48000 Hz。为了复核信号，使用 x64 MSVC 开发者环境，在 D 盘临时目录执行 `cl /O2 /EHsc /utf-8 <源码目录>\audio_peak.cpp ole32.lib`，再将 status 返回的 QEMU 进程号传给 `audio_peak.exe`。12 秒内在空闲测试机中执行 `afplay -v 0.06 /System/Library/Sounds/Glass.aiff`。本机 766 次电平轮询中有 60 次超过 0.0001，峰值 0.041376。只检查该进程的播放电平，不采集音频。未评估外放听感、长时间音画同步及通话输入。

## 冷启动

本机正常关机后，计时从调用 headless 前开始。系统盘保留刷写，安装镜像未接入，WHPX 未回落到 TCG，开启仅播放的音频。Windows 本身未重启，文件缓存可能仍然有效。前一次关机后系统盘通过 qemu-img check。没有启用自动登录，也没有把登录凭据放进仓库。

| 轮次 | 首见登录界面 | 提交密码 | 访达菜单栏和程序坞均匹配 |
| --- | ---: | ---: | ---: |
| 1，分段观察 | 32.85 秒 | 手动确认后输入 | 未连续测量 |
| 2，过早输入未成功，人工重试 | 27.51 秒 | 首次 31.65 秒 | 90.64 秒，含排查时间 |
| 3，等待登录框稳定 | 26.93 秒 | 36.02 秒 | 46.48 秒 |
| 4，重复同样流程 | 26.57 秒 | 35.62 秒 | 48.47 秒 |

首轮用 PNG 大小变化定位并目视复核。之后约每 0.47 秒采样 QMP 的 1280×800 PPM。登录框和 ABC 输入指示与专用实验账户的本地参考区域比对。后两轮连续匹配十次后才输入密码，包含输入时间。桌面比对左上菜单和下方程序坞。最后一轮匹配后立刻发 Command+N，第 51.75 秒访达中央区域超过一半采样点变化，随后复核确实为新窗口。登录后立刻首次开窗比空闲时慢。上述时间不能保证交互窗口每次都能在一分钟内就绪。

## 处理器与桌面基准

Windows x64、Python 3.13、Zig 0.15.2、Rust 1.98.1 的 rust-lld。按本机布局执行，下列脚本只生成测试程序和探针。pyfatfs 1.1.0 用于打包测试介质。为避免覆盖旧结果，build_media 要求新的文件名。

```powershell
$work = 'D:\Reims-macOS27\work'
$tool = 'tools/reims-office'
$env:TEMP = $env:TMP = "$work\office\tmp"
& "$tool/build.ps1" -Work $work
python -B "$tool/cpuprobe.py" --base "$work\office" whpx arm-tcg x86-tcg x86-tcg arm-tcg whpx
python -B "$tool/build_media.py" "$work\office\bench.img"
python -B -m unittest discover -s $tool
```

单核探针用 128 MiB RAM，无磁盘和网络。x86 由只读 BIOS 进入 64 位长模式，ARM64 从 virt 内存启动。每次清零 64 KiB 循环缓冲区，执行 5,000 万次乘加、旋转和异或。宿主测量输出标记之间的时间，包含调度和约 1 ms 的轮询间隔。每组首轮单列，其后四次统计。每次必须得到 3180511018。可独立用 JavaScript 检查结果。

```js
const a = new Uint32Array(16384);
let v = 123;
for (let i=50000000; i>0; i--) {
  v = Math.imul(v,1664525) + a[i&16383];
  v = ((v<<7) | (v>>>25)) ^ i;
  a[i&16383] = v;
}
console.log(v>>>0);
```

本机按上述正反顺序运行。每条路径共 8 个热样本。测试时还在安装系统，结果适合决定下一步验证顺序。

| 计算路径 | 热样本中位数 |
| --- | ---: |
| x86-64 WHPX | 66.03 ms |
| ARM64 TCG | 126.93 ms |
| x86-64 TCG | 132.15 ms |

在隔离来宾中挂载名为 OFFICETE 的测试介质，终端执行 `/bin/zsh /Volumes/OFFICETE/Run.command`。结果写入同卷 RESULT.TXT，推出后再从宿主读取。另用 Safari 打开 Office.html，保持页面前台。仅使用本地合成数据。

- Metal 使用[同一份计算与绘图源码](../reims-arm64/metal)。800×500 三角形逐帧等待，不能解释为可见桌面帧率。
- VideoToolbox 每个尺寸按 30 fps 计划生成 180 帧。编码 P95 计算提交到回调的时间。超时还包括生成画面和调度，用计划时间到回调超过 33.33 ms 判定。前 30 帧不计入这两项。解码阶段连续读取编码后的样本，检查尺寸，读取实际会话的硬件属性。工作负载不含会议网络、相机、音频、屏幕共享或真实应用。
- 网页测试模拟 900 行表格滚动、内容修改和消息追加，报告浏览器回调间隔，不能代表物理屏幕或独立的多应用窗口切换。

## 两套桌面在本机的实测

两台来宾都是 8 GiB、1280×800、60 Hz、无窗口模式。ARM64 的 27.2.1 用 4 个虚拟核，x86-64 的 26.7.3 用 6 个。系统版本、虚拟平台、缓存和内核数一起变化，不能把差距全部归因于某项优化。它们没有同时跑。首次测得的数据如下。

| 项目 | 27 ARM64 TCG | 26 x86-64 WHPX |
| --- | ---: | ---: |
| 访达新窗口首次显著画面变化，8 次中位数 | 26687.5 ms | 501 ms |
| 访达关窗口，同样方法 | 2902.5 ms | 140 ms |
| Metal 计算 12 次，提交至完成中位数 | 2.761 ms | 0.842 ms |
| Metal 计算共 14 次，校验错误 | 0 | 0 |
| 三角形 180 帧，串行提交至完成 | 15.22 帧/秒 | 60.02 帧/秒 |
| 三角形帧耗时 P95 | 104.646 ms | 17.285 ms |

用 `python -B tools/reims-arm64/measure.py --office26 finder` 在专用空桌面测打开窗口。确认访达有且只有测试窗口后，用 `close-finder` 代替 `finder` 测关闭。省略 `--office26` 可测 ARM 实验机。QMP 发送 Command 组合键 122 ms，中央区域红通道抽样超过 3% 的点变化大于 20 时记首次观察值。前 5 秒约每 90 ms 取样，随后约每 250 ms。这是含采样开销的响应上界。8 轮原始观察值单位为毫秒，26 的前五轮和后三轮之间另做了图形和网页测试。

| 版本 | 开窗 | 关窗 |
| --- | --- | --- |
| 27 | 31809, 21294, 20542, 21061, 30450, 26314, 27061, 28062 | 4751, 2492, 2309, 2037, 3313, 3135, 2947, 2858 |
| 26 | 1047, 686, 502, 500, 501, 499, 501, 500 | 230, 140, 140, 141, 139, 136, 137, 140 |

26 的 Metal 设备为 AMD Radeon 780M Graphics，系统报告 Metal 3。同一 Metal 代码复测吞吐 60.03 帧/秒。两次各只采到一个有效呈现时间戳，无法衡量屏幕实际呈现间隔。三轮完整的 Safari 本地滚动测试分别得到 60.0 次/秒、P95 18 ms、超过 50 ms 的间隔 0/721。页面限于 900 行合成表格和消息，不能由此推断网站、多标签页、输入法或会议的流畅度。

## Windows 视频编码实验

在 26.7.3 中，首先只设置实时模式和禁用重排。随后在同一测试程序加入三个独立路径，其他参数相同。参见 Apple 的[延迟帧数](https://developer.apple.com/documentation/videotoolbox/kvtcompressionpropertykey_maxframedelaycount)和[强制使用硬件编码器](https://developer.apple.com/documentation/videotoolbox/kvtvideoencoderspecification_requirehardwareacceleratedvideoencoder)说明。

| 来宾 H.264 路径 | 720p P95 / 超时 | 1080p P95 / 超时 |
| --- | --- | --- |
| 原始自动选择 | 375.55 ms / 150 | 380.27 ms / 150 |
| auto 再测 | 375.10 ms / 150 | 381.24 ms / 150 |
| hardware 要求硬件 | 创建失败 −12903 | 创建失败 −12903 |
| bounded 限制缓存为零帧 | 属性失败 −12900 | 属性失败 −12900 |
| drain 提交后逐帧调用 VTCompressionSessionCompleteFrames | 6.82 ms / 0 | 12.68 ms / 0 |

每个成功会话均编码 180 帧，前 30 帧预热。超时分母为 150。解码器会话均报告硬件加速，回读全部 180 帧尺寸正确。自动和逐帧模式的硬件编码属性均不可用。逐帧完成能减少本程序等待，同时阻塞调用线程，可能改变码率和画质。没有把这项行为注入聊天软件或系统。会话数据不含音频和网络。尚未实测真实会议、长期稳定性或睡眠恢复。

见 [编码补丁和逐帧复核](encoder/README.md)。默认使用原版 QEMU。补丁编译、宿主驱动能编码、来宾实际硬编及真实会议稳定是四个不同的验收阶段。
