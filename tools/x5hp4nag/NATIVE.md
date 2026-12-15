# 无界 15X Pro 的 780M 原生驱动验证

截至 2026-12-15，X5HP4NAG、H 255、Radeon 780M（1002:1900）和 BOE0D6C 的组合仍需真机验证。这里的测试无需管理员权限，不安装驱动，不写入物理设备、EFI 或 NVRAM。Reims 使用 Windows 下的 780M 执行图形和视频任务，不能证明原生 macOS 可直接接管核显。

## 实际安装包与主线差异

核对 [v0.4.0-alpha](https://github.com/luuumi-dev/nullarc/releases/tag/v0.4.0-alpha) 归档 SHA-256 为 `dcfeaa04917719683487b24259933b6ea84513a840cc862a68cd91205af47bbb`。包内 `install.sh` 会部署开机服务，调用链为 `phxboot.sh` → `full.sh` → `bringup5.sh`。最后的脚本向 GPU 固件提交参考机器上固定的 TMR（受信任内存区）地址。仅匹配 GPU ID 无法保证显存布局相同。另有 [H 255 卡死报告](https://github.com/luuumi-dev/nullarc/issues/40)，并非本机实测。

[上游 e1bbe9d 的脚本](https://github.com/luuumi-dev/nullarc/blob/e1bbe9d0bd872786c25cec5cfe0c41432ed5e4c7/tools/phxctl/bringup5.sh) 会从设备树读取显存基址、容量和映射范围，并检查一致性。此改动需要配套的内核组件。不要把新脚本单独覆盖到旧发行包。`postinstall.py` 读取固定包中的脚本，识别该风险后在新包里生成 `GPU-HOLD.txt`，继续准备独立的有线网卡安装包。未知版本须重新核对，已有历史文件不自动删除。旧版 EFI 的 PhxBringup 加载项无法替代升级。

[安装说明](https://github.com/luuumi-dev/nullarc/blob/e1bbe9d0bd872786c25cec5cfe0c41432ed5e4c7/docs/INSTALL.md) 仅列出 Firebat U6C 真机验证，系统是 Tahoe 26.6.2。开发版需降低部分系统保护，影响受保护视频及部分应用。PhxAccel 和 nmplugin 等组件有[非商业许可限制](https://github.com/luuumi-dev/nullarc/blob/e1bbe9d0bd872786c25cec5cfe0c41432ed5e4c7/LICENSE)，商用前需核对授权。[其他高刷内屏的白屏报告](https://github.com/luuumi-dev/nullarc/issues/55) 和 [8845HS 启动问题](https://github.com/luuumi-dev/nullarc/issues/57) 是待复核风险。不能仅凭同架构推断 27 + HAO 可直接使用。

## 本机面板

`panel.py` 只读取 Windows 缓存或指定的本地 EDID，输出基本块中的详细时序。检查头部、型号、扩展块数量和校验和，允许 Windows 在已声明的块后附加全零填充。不会导出序列号或推断当前显示设备。样本有 1 个 DisplayID 扩展和 128 字节零填充。扩展内容不作为本表依据。

| 时序 | 像素时钟 | 水平总像素 | 垂直总行数 | 水平前肩 / 脉冲 | 垂直前肩 / 脉冲 | 水平 / 垂直极性 |
|---|---:|---:|---:|---|---|---|
| 本机 2560×1600 120 Hz | 554.88 MHz | 2720 | 1700 | 48 / 32 | 6 / 6 | 正 / 负 |
| 本机 2560×1600 60 Hz | 277.44 MHz | 2720 | 1700 | 48 / 32 | 6 / 6 | 正 / 负 |
| 上游模拟样例 120 Hz | 552.9216 MHz | 2720 | 1694 | 48 / 32 | 3 / 6 | 负 / 负 |

`panel_replay.py` 锁定四个上游文件，提取 `measureRefresh` 和 `getTimingInfoForDisplayMode` 两个实际方法，在独立的 CPU 模拟环境回放原样例和本机样例。MinGW 用等效的 `memset` 替代 BSD 的 `bzero`。只改测试输入与预期值。Clang++ AddressSanitizer 和 UndefinedBehaviorSanitizer 下，时序解码通过 43 例，原样例与本机样例分别通过 511 项断言。包括计数器回绕、无映射、读数变化、隔行和异常频率回退测试。寄存器与时钟均由程序合成。

```powershell
python -B tools/x5hp4nag/panel.py
python -B tools/x5hp4nag/panel_replay.py D:\path\to\nullarc
python -B -m unittest discover -s tools/x5hp4nag
```

真实固件可能以 60 Hz 或 120 Hz 点亮内屏。驱动用两秒的帧计数估算刷新率，读数无效时可能回退到 60 Hz。此轮未验证物理输出、显存分区、亮度、外接显示、面板自刷新、合盖唤醒或 27 原生驱动。不会向机器下发模拟寄存器，也不应据此强制高刷。

## 核显拓扑、显存和显示输出模拟

本机 Windows 的 PCI 标识为 `1002:1900`，修订 `BA`，子系统 `1D05:5008`。在固定的 [nullarc 拓扑表](https://github.com/luuumi-dev/nullarc/blob/e1bbe9d0bd872786c25cec5cfe0c41432ed5e4c7/src/amd/phx_topology.h) 中，这组标识走 780M 默认项，假设有 12 个 CU 和 4 个 RB。没有通过硬件测量实际启用数量。

Windows 设备资源中有一个对齐的 256 MiB 窗口以及 2 MiB 和 512 KiB 两个较小窗口。显卡属性 `AdapterRAM` 为 512 MiB，不能据此认定 macOS 的 UMA 保留量或可调整 BAR 状态。`rdna_fixture.cpp` 取 512 MiB UMA、256 MiB 映射、64 MiB 扫描输出和 64 MiB TMR 做情景测试。[上游内存规划器](https://github.com/luuumi-dev/nullarc/blob/e1bbe9d0bd872786c25cec5cfe0c41432ed5e4c7/src/amd/rdna3_rebar_uma.cpp) 在此输入下给出 192 MiB 可见池和 192 MiB 高地址池。2560×1600 三个 32 位线性图像需要约 46.9 MiB，未计其他表面、对齐、压缩元数据、游标和固件占用。模拟结果不可作为安装参数。

[独立 DCN 测试模块](https://github.com/luuumi-dev/nullarc/blob/e1bbe9d0bd872786c25cec5cfe0c41432ed5e4c7/src/amd/rdna3_dcn314_scanout.cpp) 默认 2720×1648 总时序和 537.9072 MHz。它与面板回调的 1694 行样例、本机的 1700 行均不同。该模块的类型没有同步极性字段。实测之前应保留固件点亮的模式，分别核对实际激活的输出路径、时序和显存布局。

在带 Clang++ 和消毒器运行库的环境下运行 `python -B tools/x5hp4nag/rdna_replay.py D:\path\to\nullarc`。支持通过 `--edid` 指定本地图像描述文件。脚本校验 19 个源文件，使用临时目录构建，无需驱动和设备权限。本机 ASan 和 UBSan 下通过 6 组 CPU 模拟，覆盖队列计数器回绕、完成通知、拓扑、IP 发现与显存规划、模拟寄存器总线和本机双时序。所有设备调用都在模拟对象上，不能推断物理 GPU 已启动。
