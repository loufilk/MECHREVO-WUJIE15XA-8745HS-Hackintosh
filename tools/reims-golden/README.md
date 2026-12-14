# 在 H 255 和 780M 上验证 Golden Gate x86-64

本项目用于本地实验。Windows 11 的 WHPX 运行 x86-64 来宾，Reims 把 Metal 工作交给 780M，HAO 负责缺失的兼容组件。Golden Gate 的版本是 27.2.1（26B131），构建依赖一部分来自 26.7.3（25G342）的 Intel 组件。选择 6 个虚拟处理器、8 GiB 内存、1280×800 单屏便于与 [26 实验](../reims-office) 比较。应用能否运行、视频通话能否使用，都需要另测。

[苹果许可](https://www.apple.com/legal/sla/)的标准硬件范围限于 Apple 品牌设备，这台 PC 不在范围内。仓库只存实验代码，不包含 macOS 镜像、用户配置、驱动二进制、设备身份、密钥、账号、日志或测试磁盘。请在有相应授权的环境中使用。

## 依赖和工作目录

- 在 D 盘的 Reims-macOS27/work/golden 中运行 Windows 工具。临时文件指向其 tmp 子目录，保留空闲磁盘和内存，不并行运行其他虚拟机。使用 Python 3.12 或更高版本。固定的 [Reims d06718d](https://github.com/steelbrain/reims-vgpu/tree/d06718de7bf23fa45668bd84c056a1ec6045c893) 和已安装的 96 GiB office26 测试盘在上级目录。原机器的 26 和 ARM 27 均保持关闭。
- src/gg 使用 [Golden Gate 5821cb1](https://github.com/tqmane/reims-golden-gate/tree/5821cb106200de169bd72c8fe6247679fcfeeb55) 的 LF 检出。cache 中使用 [修正后的 kit](https://github.com/tqmane/reims-golden-gate/releases/tag/gg-engine-000f4824-335289fb-1) 的 GoldenGateKit-macos.tar.gz。脚本检查 kit、清单、外部驱动脚本和镜像的 SHA-256。上游更早的 kit 有[构建输入缺失记录](https://github.com/tqmane/reims-golden-gate/issues/1)。
- assets.py 从锁定清单核对或下载 23 个对象，已有的 27 IPSW 位于上级 reims 目录。bridge.py 在 Windows 回环地址 33576 提供白名单文件，收取实验进度和本地引导包，运行期间只允许可信本机用户和此实验来宾。不要暴露到局域网。来宾通过 QEMU 用户网络的 10.0.2.2 访问。构建完成即关闭这个进程。

## 实验顺序

1. builder.py create 从关机状态的测试机完整复制 26 和它的引导盘。创建新的 123 GiB 工作盘及 101 GiB 目标盘。禁止覆盖已存在的实验。builder.py check 校验映像没有父盘，并检查启动参数。builder.py start 只在独立注册目录启动 builder26。需要结束时用 builder.py stop 请求正常关机。
2. 仅在上述隔离构建器中使用 [Apple 命令行工具](https://developer.apple.com/documentation/xcode/installing-the-command-line-tools/)，需要 otool、dyld_info 和 llvm-objdump 校验生成的动态库。先审阅 start.sh 和 run.sh，复制到来宾后再运行。start.sh 会格式化专用空白 123 GiB 盘并校验 27 源镜像。run.sh 默认只准备数据和暂存安装套件。显式传入 --install-lab 才会向独立的空白 101 GiB 虚拟盘安装。禁止任何物理磁盘直通。只要盘号、身份、布局或容量校验失败就停下，已分区的目标拒绝自动重写。
3. build.py 在来宾中执行各步骤，要求测试账号使用 sudo。HAO 运行时以普通账号生成，签名工作在独占的临时目录。解包阶段按 [Darwin stat.h](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/sys/stat.h) 和 [Python 3.14](https://github.com/python/cpython/blob/3.14/Lib/stat.py) 的定义补齐 3.12 缺少的文件属性常量。临时工作盘中每阶段完成后记录检查点。重试保留上次失败目录，注意剩余空间。
4. boot.py 接收独立的 128 MiB raw 引导模板、与该次安装匹配的 EFI 归档、来宾计算的 SHA-256 和全新的 .raw 输出文件名。需 pyfatfs 1.1.0。使用 HAO 的引导包为基础，只从模板复制 Graft、ReimsGraphics、RgfxGate 三个驱动及其配置条目。输出需复读校验。绝不可用普通 Reims 引导盘覆盖已绑定的 27 引导配置。
5. 正常关闭构建机再运行 provision.py，参数依次为 data 下的引导包路径和来宾本次打印的 SHA-256。工具使用已有 edk2 缓存创建新固件变量，通过 boot.py 生成引导盘，比较转换前后的内容，再注册独立副本。已经存在的同名虚拟机拒绝覆盖。
6. 使用已安装的 golden27 实验机时，可通过 ../reims-office/office26.py --golden 选择独立注册目录，沿用 check、headless、open、stop 等动作。metrics.py 从一轮结束后的 qemu.log 提取帧提交、额外拷贝、内存分配和管线初次等待。不同渲染上下文分别记录，不把回调耗时或显示刷新率当作桌面帧率。用 python -B -m unittest discover -s tools/reims-golden 从仓库根目录运行单元测试。

## 离线组装与启动

[HAO](https://github.com/lythka/hao) 的开发预览版需要降低来宾保护。只用断网的实验副本，不接入个人账号、工作数据、宿主目录或真实磁盘。原 26 的启动配置与磁盘独立。本机原有 ARM 27 实例已清除。文中的 IPSW 路径仅用于重建初始工作盘。

- 在暂存完成后关闭常规构建机。实验构建机使用 26 构建盘和 GGWORK 的临时写入层、独立固件变量、无网卡和全新的 101 GiB 目标盘。主机不运行文件桥。先核对 HAO 构建环境和 firmlink 工具，避免复制整个系统后才发现环境不匹配。
- 在来宾中卸载并断开临时介质后，使用构建环境的 Python 执行 `build.py --offline`。程序检查网卡、默认路由、NVMe 序列号、容量和分区归属。磁盘编号随启动顺序变化，不能写死。此模式复用已有的暂存套件，给新任务单独命名。
- 成功后将来宾实验目录中的 boot.tgz 和 boot.sha256 复制到专用的 96 MiB FAT16 虚拟介质。在来宾中校验、弹出，再从 QEMU 断开。用 `receive.py offline/介质文件.img 来宾显示的SHA256` 导入并复核内容。正常关闭来宾后再执行 provision.py。它会对比完整系统盘与引导盘的副本。
- golden27 的配置和实际启动参数都必须禁用网络。用 `office26.py --golden --silent check` 检查，使用 `headless` 才会启动。保留 26 原有的网络设置。磁盘格式检查只验证容器，是否能进桌面和运行应用需另测。

## 本机输入复核

- HAO 运行时生成报告中 4,810 个文件匹配，0 个缺失或不同。首启后才制作的 965 个 AOT 缓存未计入。26 兼容组件提取报告找到 62 项，必需项和可选项都没有缺失。
- 27 系统镜像组、内核、26 的 kmutil、共享缓存主文件、内核集合构建库以及 native、extensions、DriverKit、recovery 这四组构建输出均匹配套件参考摘要。DriverKit 的所有权和权限信息使用 out/driverkit/metadata.tsv。
- 预启动组件整组摘要与参考值不同。独立审计逐一核对了 132 个映射文件及其来源，还比较了 2 个生成的 BuildManifest。只在内存中忽略清单里唯一一个 com.apple.rootless 扩展属性记录后，整组摘要就与参考值相同。原始文件和清单保持原样。对应逻辑在 build.py 的 audit_boot。

## 27 首次实机记录

2026-12-14 在 H 255 和 780M 上完成一次离线组装。以下时间均来自 Windows 侧观察，不能当作基准测试的平均值。

| 阶段 | 观察 |
| --- | --- |
| 26 创建 | 从创建虚拟机到转换完 2.7 GB 在线安装镜像约 3 分 40 秒。从恢复界面到保存桌面截图另隔约 52 分钟，含安装和人工操作。 |
| 27 组装 | 使用已暂存的输入，22:59:19 开始，23:35:13 已导出 EFI，约 36 分钟。未计此前下载、制作输入和复制独立磁盘的时间。 |
| 内核和文件系统 | 通过 firmlink 检查。两条 KextExcludeList 警告后 Darwin 27 内核集合成功链接。系统在卸载重试后完成 14 项配方和最终引导包检查，结果为 assembled。 |
| 启动介质 | 来宾和主机 SHA-256 匹配。合并后 29 个文件逐一回读，独立的系统盘和引导盘通过 qemu-img compare。实际进程使用 WHPX、Reims 图形设备和无网卡模式。 |
| 27 首启 | 从调用启动到首次观察到欢迎页约 125 秒，含手动选择 OpenCore 启动项。进入了简体中文设置助理，Liquid Glass 示例图片正常。设置页面的几次切换耗时超过一分钟。 |
| 稳定性 | 创建本地账户后，最后一段欢迎动画停止更新，多分钟仍有后台磁盘活动。临时连接和断开第二块虚拟显示器未恢复主屏。不能将设置画面或 Reims 命令完成记录计为 Metal 正确性和桌面性能验证。 |

构建时在一块来宾磁盘镜像上观察到约 175 万次 I/O，平均每次 4 KiB。应把这部分一次性封装工作和日常启动分别计时。26 的 46.48、48.47 秒是安装完成后的两次登录到桌面测试，从主机调用启动开始计时。27 需按同一口径复测。

## 其他路线

[nullarc](https://github.com/luuumi-dev/nullarc) 是独立的 26 原生显卡驱动路线。[支持表](https://github.com/luuumi-dev/nullarc/blob/main/docs/INSTALL.md)列出了 1002:1900，已测试的 Firebat U6C 也使用 H 255。作者报告在 26.6.2 的 2560×1600 内屏上，窗口拖动和 Core Animation 达到 116–120 帧/秒。这组数据不能外推到无界 15X 或 27。[当前问题](https://github.com/luuumi-dev/nullarc/blob/main/BUGS.md)包括尚待验证的 Metal 绘制问题。硬件解码、外接显示、合盖唤醒和长时间通话都需单独评估。本实验不部署原生驱动。

[同款 H 255 和 780M 案例](https://github.com/tnanhkiet/reims-vgpu/tree/macos-27-x86-64)从已安装的系统启动，确认了 WHPX 下保留兼容组件的重要性。其 16 GiB、2848×1608 和 120 Hz 是配置，不能代替实测帧率。

- [Stela](https://github.com/tylertms/Stela) 作者已撤下项目。[Stambha](https://github.com/garvitsurana271/stambha) 的 AMD 显卡支持仍属实验性质。两者解决的是完整 ARM 系统动态翻译问题。
- [Anathema](https://github.com/summythq/anathema/blob/main/PROGRESS.md) 的进度表可用于跟踪 x86 移植。需要再验证 QEMU 下的 Metal 与长时间桌面稳定性。
- [Reims #275](https://github.com/steelbrain/reims-vgpu/pull/275) 针对暂存拷贝分配的长尾延迟。首先复核本机实际分配时间与拷贝频率。该报告里的 Linux 独显与双高刷环境不能直接代表这台 780M。[#224](https://github.com/steelbrain/reims-vgpu/pull/224) 是 Windows ARM TCG 路径的共享页改进。WHPX 的 x86 来宾无需走 QEMU 的 ARM 指令翻译缓存。

## 26 的对照数据

从本机最近五份已结束的 26 日志提取，按旧到新排列。不同运行的工作负载不同。分配和等待取各渲染上下文中最长的一次，回调取各上下文 P99 的最大值。日志只记录首帧后的帧数，不能从这个数推断帧率。

| 记录帧数 | 最长分配（毫秒） | 位置 | 首次使用管线最长等待（毫秒） | 完成回调 P99（毫秒） |
|---:|---:|---|---:|---:|
| 1309 | 30.015 | private-take | 1.6 | 0.066 |
| 922 | 10.530 | private-take | 0.1 | 0.061 |
| 798 | 10.826 | texture-block | 0.1 | 0.066 |
| 800 | 12.127 | texture-block | 0.6 | 0.066 |
| 1902 | 5.586 | shared-take | 21.8 | 0.053 |

最长分配的一次为 66,387,968 字节。优先验证大块显存预分配和首用管线等待。要证明实际卡顿由它们引起，仍需关联逐帧呈现时间。回调指标不包含提交后排队和 GPU 执行。
