# 在 H 255 和 780M 上验证 Golden Gate x86-64

本项目用于本地实验。Windows 11 的 WHPX 运行 x86-64 来宾，Reims 把 Metal 工作交给 780M，HAO 负责缺失的兼容组件。Golden Gate 的版本是 27.2.1（26B131），构建依赖一部分来自 26.7.3（25G342）的 Intel 组件。选择 6 个虚拟处理器、8 GiB 内存、1280×800 单屏便于与 [26 实验](../reims-office) 比较。应用能否运行、视频通话能否使用，都需要另测。

[苹果许可](https://www.apple.com/legal/sla/)的标准硬件范围限于 Apple 品牌设备，这台 PC 不在范围内。仓库只存实验代码，不包含 macOS 镜像、用户配置、驱动二进制、设备身份、密钥、账号、日志或测试磁盘。请在有相应授权的环境中使用。

## 依赖和工作目录

- 在 D 盘的 Reims-macOS27/work/golden 中运行 Windows 工具。临时文件指向其 tmp 子目录，保留空闲磁盘和内存，不并行运行其他虚拟机。使用 Python 3.12 或更高版本。固定的 [Reims d06718d](https://github.com/steelbrain/reims-vgpu/tree/d06718de7bf23fa45668bd84c056a1ec6045c893) 和已安装的 96 GiB office26 测试盘在上级目录。原机器的 26 和 ARM 27 均保持关闭。
- src/gg 使用 [Golden Gate 5821cb1](https://github.com/tqmane/reims-golden-gate/tree/5821cb106200de169bd72c8fe6247679fcfeeb55) 的 LF 检出。cache 中使用 [修正后的 kit](https://github.com/tqmane/reims-golden-gate/releases/tag/gg-engine-000f4824-335289fb-1) 的 GoldenGateKit-macos.tar.gz。脚本检查 kit、清单、外部驱动脚本和镜像的 SHA-256。上游更早的 kit 有[构建输入缺失记录](https://github.com/tqmane/reims-golden-gate/issues/1)。
- assets.py 从锁定清单核对或下载 23 个对象，已有的 27 IPSW 位于上级 reims 目录。bridge.py 在 Windows 回环地址 33576 提供白名单文件，收取实验进度和本地引导包，运行期间只允许可信本机用户和此实验来宾。不要暴露到局域网。来宾通过 QEMU 用户网络的 10.0.2.2 访问。构建完成即关闭这个进程。

## 实验顺序

1. builder.py create 从关机状态的测试机完整复制 26 和它的引导盘。创建新的 123 GiB 工作盘及 101 GiB 目标盘。禁止覆盖已存在的实验。builder.py check 校验映像没有父盘，并检查启动参数。builder.py start 只在独立注册目录启动 builder26。需要结束时用 builder.py stop 请求正常关机。
2. 仅在上述隔离构建器中运行 start.sh 和 run.sh。先审阅脚本，复制到来宾后再运行。start.sh 会格式化专用空白 123 GiB 盘并校验 27 源镜像。run.sh 默认只准备数据和暂存安装套件。显式传入 --install-lab 才会向独立的空白 101 GiB 虚拟盘安装。禁止任何物理磁盘直通。只要盘号、身份、布局或容量校验失败就停下，已分区的目标拒绝自动重写。
3. build.py 在来宾中执行各步骤，要求测试账号使用 sudo。HAO 运行时以普通账号生成，签名工作在独占的临时目录。解包阶段按 [Darwin stat.h](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/sys/stat.h) 和 [Python 3.14](https://github.com/python/cpython/blob/3.14/Lib/stat.py) 的定义补齐 3.12 缺少的文件属性常量。临时工作盘中每阶段完成后记录检查点。重试保留上次失败目录，注意剩余空间。
4. boot.py 接收独立的 128 MiB raw 引导模板、与该次安装匹配的 EFI 归档、来宾计算的 SHA-256 和全新的 .raw 输出文件名。需 pyfatfs 1.1.0。使用 HAO 的引导包为基础，只从模板复制 Graft、ReimsGraphics、RgfxGate 三个驱动及其配置条目。输出需复读校验。绝不可用普通 Reims 引导盘覆盖已绑定的 27 引导配置。
5. 使用已安装的 golden27 实验机时，可通过 ../reims-office/office26.py --golden 选择独立注册目录，沿用 check、headless、open、stop 等动作。metrics.py 从一轮结束后的 qemu.log 提取帧提交、额外拷贝、内存分配和管线初次等待。不同渲染上下文分别记录，不把回调耗时或显示刷新率当作桌面帧率。用 python -B -m unittest discover -s tools/reims-golden 从仓库根目录运行单元测试。

## 其他路线

[同款 H 255 和 780M 案例](https://github.com/tnanhkiet/reims-vgpu/tree/macos-27-x86-64)从已安装的系统启动，确认了 WHPX 下保留兼容组件的重要性。其 16 GiB、2848×1608 和 120 Hz 是配置，不能代替实测帧率。

- [Stela](https://github.com/tylertms/Stela) 作者已撤下项目。[Stambha](https://github.com/garvitsurana271/stambha) 的 AMD 显卡支持仍属实验性质。两者解决的是完整 ARM 系统动态翻译问题。
- [Anathema](https://github.com/summythq/anathema/blob/main/PROGRESS.md) 的进度表可用于跟踪 x86 移植。需要再验证 QEMU 下的 Metal 与长时间桌面稳定性。
- [Reims #275](https://github.com/steelbrain/reims-vgpu/pull/275) 针对暂存拷贝分配的长尾延迟。首先复核本机实际分配时间与拷贝频率。该报告里的 Linux 独显与双高刷环境不能直接代表这台 780M。[#224](https://github.com/steelbrain/reims-vgpu/pull/224) 是 Windows ARM TCG 路径的共享页改进。WHPX 的 x86 来宾无需走 QEMU 的 ARM 指令翻译缓存。
