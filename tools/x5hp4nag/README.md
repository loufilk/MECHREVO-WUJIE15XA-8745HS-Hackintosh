# 无界 15X Pro · X5HP4NAG 适配

适用主板 `WUJIE Series-X5HP4NAG`，BIOS `N.1.08MRO14`，Ryzen 7 H 255，Radeon 780M，内屏 BOE0D6C 2560×1600 120 Hz。目标为 OpenCore 1.0.8 和 macOS Tahoe 26。硬件来自 Windows 枚举，macOS 真机启动、稳定性、续航和睡眠均待验证。

## 在 Windows 上构建

使用 Python 3.10 或更高版本，在仓库根目录执行。首次需要联网，依赖的版本和 SHA-256 固定在 [assets.py](assets.py)。系统只读检查主板、BIOS 和 DSDT。程序只向仓库下的 `.local/` 写文件，不挂载或修改启动分区。

```powershell
python tools/x5hp4nag/build.py
python tools/x5hp4nag/build.py --native --usb-poll
python tools/x5hp4nag/build.py --metal
python tools/x5hp4nag/postinstall.py
```

| 本地目录 | 用途 |
|---|---|
| `install/EFI` | 首次安装和恢复。使用基础显示、详细启动输出、触控板轮询，保留 SIP 和 AMFI 检查。 |
| `install-native-usb-poll/EFI` | 触控板或 USB 异常时的备用配置。用固件原有触控板逻辑和 USB 轮询。 |
| `metal/EFI` | 进入系统后测试 780M。启用 PhxBringup 和 AMFIPass，按驱动要求降低 SIP 和 AMFI 保护。 |
| `AfterInstall/` | 原版 nullarc 0.4.0-alpha、YT6801 1.0.13、校验清单及维护脚本。 |

各配置使用同一份本地生成的 MacBookPro16,1 身份。请保管好 `.local/identity.private.plist`，不要公开生成目录或上传序列号。重复构建前先移走对应的旧输出目录，保留身份文件和缓存。可加 `--offline` 只读已有下载缓存。其他电脑可以用 `--dsdt 路径` 指向本机原始 DSDT.aml，指纹必须一致。换 BIOS 后先重新核对设备路径、EC 字段和 ACPI 方法。

## 测试顺序

1. 先备份重要数据、原有 EFI 和 Windows 设备加密恢复密钥。使用独立测试盘和可移除启动介质，保留 Windows Boot Manager。EFI 包只负责引导，需要另备 macOS 安装介质。不要用该 EFI 覆盖 Windows 的 EFI 分区。
2. 先用安装版验证启动、磁盘、键盘、触控板、电池和网络。安装器中不保证 Wi-Fi 能用。请准备离线安装介质或已验证的联网方式。首次验证时保持开盖、接电，避免自动睡眠。
3. 保留一份独立可启动的安装版。只有接受系统安全性下降、受保护视频或签名检查类应用可能失效的风险后，才切换到加速版。请阅读 [nullarc 安装说明](https://github.com/luuumi-dev/nullarc/blob/main/docs/INSTALL.md) 和包内许可。部分组件限非商业用途。
4. 在 macOS 的 `AfterInstall` 目录运行下列命令。先检查，只有检查通过且接受变更时才按包内 `INSTALL.md` 选择安装方式。单独更换 EFI 不会安装图形加速组件。

```bash
shasum -a 256 -c SHA256SUMS
ditto -x -k nullarc-0.4.0-alpha.zip .
cd nullarc-0.4.0-alpha
sudo ./install.sh --check
```

5. 安装后回到 `AfterInstall` 执行 `bash maintenance.sh audit`。脚本只读取状态。实际测试冷启动、连续重启、拖动窗口、视频播放、亮度、触控板手势、扬声器和麦克风、Wi-Fi 重连、蓝牙、插拔 USB 及充放电。记录相同亮度下的空闲功耗后再调整节能策略。
6. 黑屏或卡死时从保留的安装版启动。必要时按 nullarc 文档卸载，直接使用固件启动菜单选择 Windows Boot Manager 可回到原系统。EFI 切换不会自动撤销已安装的 macOS 驱动、系统服务或固件变量。

## 硬件差异与可选项

- **触控板**。实际设备在 `\_SB.I2CB.TPAD`，型号 UNIW0001，地址 0x2C。补丁只改名两个有明确上下文的状态方法，保留 IC1E 控制器开关、HID 描述符 0x20 和资源表。非 Darwin 调用原始方法。默认轮询，单独加 `--native` 可完全移除触控板补丁及轮询参数。
- **USB**。默认沿用上游 WujieXhciIntx。若开机约 45 秒后设备掉线，单独用 `--usb-poll` 切到 PhxXhciKick。两套机制互斥。未进行全端口映射。
- **存储与音频**。PC41Q 位于 GPP8。默认沿用固件 ASPM 策略，去掉上游第二块盘的注入。仅在磁盘稳定后用 `--nvme-l1` 测试单盘 L1。SN6140 的 layout-id 和 alcid 均为 21，按 Lilu、AppleALC、SimpleHDA 1.0.0 的顺序加载。
- **网络**。构建时检查 MT7922 的 14C3:7922 与蓝牙 13D3:3585。YT6801 需要在系统内单独安装 [DriverKit 扩展](https://github.com/MiniYv/yt6801-for-macOS)。只有扩展绑定失败时才考虑 `--metal --ethernet`，该配置额外设置 dk=0x8001。
- **睡眠和外接屏**。固件没有可用的传统 S3。默认不伪造 S3，不安装休眠策略，不启用未经验证的外接输出或 GFXOFF。高级选项 `--metal --s4` 只准备 EFI 侧的改名、策略驱动与 HibernateMode，另需[上游的定制 GPU 组件和唤醒服务](../../README.md)。随包原版 nullarc 无法保证整机休眠恢复。没有验证前不要合盖测试。外接屏时序和功耗控制同样需要真机测量。

## 更新后恢复

若系统更新删除整个 PhxGPU 目录，先用备用 EFI 启动，检查 `bash maintenance.sh audit` 的结果。使用本套原版加速组件时可在 `AfterInstall` 执行 `sudo bash maintenance.sh restore-plugin`。工具校验原版 ZIP、已安装 PhxAccel 二进制和两个原有链接，只在目标完全缺失时重建插件并检查签名。它拒绝覆盖残留目录或不同版本，不写 NVRAM，不打开 phxboot 开关。自编译版本、引导保护已触发或仍无法加载时请使用对应版本的安装与卸载说明。此工具尚未在 macOS 真机验证。

## 开发验证

```powershell
python tools/x5hp4nag/test_board.py -v
```

在本机将环境变量 `X5_ACPICA` 指向 [ACPICA Windows 20260408](https://github.com/open-acpica/acpica/releases/tag/20260408) 的工具目录后重跑，可额外执行 AML 编译与模拟测试。模拟器使用本机 DSDT 的内存副本和临时 DPMF 声明，分别测试控制器启用、禁用以及 Darwin 和非 Darwin 分支。临时声明不会进入 EFI。测试覆盖配置组合、补丁唯一性、设备路径和固件不匹配时停止构建。每次构建另用 [OpenCore 1.0.8](https://github.com/acidanthera/OpenCorePkg/releases/tag/1.0.8) 的 ocvalidate 验证并核对启用项的文件和驱动 ID。
