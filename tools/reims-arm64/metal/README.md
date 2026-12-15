# ARM64 来宾 Metal 回归测试

此目录只含源码。测试只需一个可写的专用虚拟 U 盘，避免给虚拟机共享宿主磁盘或用户主目录。请勿将生成的程序、虚拟盘或个人信息提交到仓库。

## 编译与启动

使用 Zig 0.15.2 在 Windows 上交叉编译，或在装有开发工具的 ARM64 Mac 上用 clang 编译。在本目录执行其中一行。

```sh
zig cc -target aarch64-macos.14.0 -O2 -Wall -Wextra -Werror metalcheck.c -o METALCHK
clang -arch arm64 -O2 -Wall -Wextra -Werror metalcheck.c -o METALCHK
```

将 `METALCHK` 和 LF 换行的 `Start.command` 一同放在名为 REIMSLAB 的空白 FAT 卷根目录。接入测试虚拟机，在 macOS 图形桌面内的终端执行下方命令。保持默认安全策略，若系统拒绝运行，先检查文件完整性和签名。

```sh
/bin/zsh /Volumes/REIMSLAB/Start.command
```

脚本复制到临时目录运行，测试完成后清理程序，输出到屏幕和同卷的 `RESULT.TXT`（覆盖旧结果）。先核对两个退出码和结束标志，然后在访达推出该卷，最后再从宿主卸载并读取。不要同时从两端写入。

## 判读

- `compute` 通过默认 Metal 设备运行着色器。每轮改动种子，262144 个 32 位整数分别执行 32 轮运算。CPU 校验全部结果，任意一处不同都会报错。计时包含编码、提交和等待完成，排除 CPU 校验，预热 2 次后采样 12 次。
- `draw` 在 800×500 的 CAMetalLayer 上绘制移动三角形。预热 5 帧后最多 180 帧，若已满 12 秒且达到 15 帧则提前结束。每帧等待上一条命令完成，故 `submit_complete_fps` 只代表这个串行工作负载的吞吐量。它不能代替游戏帧率、桌面刷新率或用户端可见帧率。
- `*_gpu_timestamps` 来自命令缓冲区报告的有效起止时间，可能由虚拟设备合成。仅在上一帧已有递增的 `presentedTime` 时记录呈现间隔。若因异步呈现漏采，长间隔不能直接当作掉帧。无样本记为 unavailable。
- 版本和 Metal 设备名由来宾报告。要判断宿主选用了哪个 GPU，请交叉核对 Reims 日志、设备选择和该 QEMU 进程的 3D 引擎计数器。共享 GPU 或同进程的桌面合成都会影响利用率。
- 另可从仓库根目录运行 `python -B tools/reims-arm64/measure.py compare`，在 1280×800 的无窗口模式交替测量 14 对 PNG、PPM 取帧与隐藏 Tk 解码时间。运行 `python -B tools/reims-arm64/measure.py finder` 时，先在来宾关闭所有访达窗口，使访达处于前台并保持桌面静止。确认后只发送一次 Command+N，按 8 像素间隔采样中央区域，红通道变化超过 20 的点占比超过 3% 时记录区间。前 5 秒约每 90 ms 采样，之后约每 250 ms。需目视确认访达窗口出现，排除通知、屏保、动态壁纸等干扰。

相关资料见 [Apple 的 Metal 计算示例](https://developer.apple.com/documentation/metal/performing-calculations-on-a-gpu) 和 [Reims 上游基准](https://github.com/steelbrain/reims-vgpu/blob/d06718de7bf23fa45668bd84c056a1ec6045c893/docs/graphics-kext/benchmark.md)。两者的负载与这里的测试不同。

## Windows 离线编译与 HAO 对照

使用 Python 3.10+ 和 PowerShell 7。在本目录运行 python -B precompile.py D:/Reims-macOS27/metal-ab，输出目录必须尚不存在。默认 SDK 目录为 D:/Program Files/Metal Developer Tools，可用第二个参数指定。脚本验证 Apple 编译器和链接器签名，从 metalcheck.c 提取 MSL，生成最低目标为 14 和 26 的 L14、L26。

将两个库、compare.sh、hao.sh 和分别编译为 x86_64 的 M、arm64 的 MA 的 metalcheck 程序放在同一只读测试卷上，保留可执行位。执行 sh compare.sh，独立冷启动后执行 sh compare.sh reverse。以 sh hao.sh 在 x86_64 + HAO 来宾对比两种架构。最后一列为计算提交到完成 P95 毫秒或每秒绘制提交次数。首次管线创建另计。

本机工具 6.2 两次不同顺序的测试中，源码首次编译 2691.431 和 3278.415 ms，L26 首次加载 4.469 和 3.643 ms。两种架构使用 L26 各通过四轮计算和四轮绘制。该收益限于能替换着色器加载逻辑的程序。metal-nt 不识别 gfx1103，库不提供原生显卡驱动。
