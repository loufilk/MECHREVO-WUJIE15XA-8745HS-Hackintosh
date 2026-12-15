# Windows 780M 的 H.264 上传实验

[Reims 的 Windows 路径](https://github.com/steelbrain/reims-vgpu/blob/d06718de7bf23fa45668bd84c056a1ec6045c893/crates/reims-vgpu/src/graphics/vaapi.rs)默认不发布编码能力。它没有实现把来宾输入直接写入共享 D3D12 编码纹理的路径。这里利用[现有编码器的主机内存上传分支](https://github.com/steelbrain/reims-vgpu/blob/d06718de7bf23fa45668bd84c056a1ec6045c893/crates/reims-vgpu/src/graphics/vaapi/encode.rs)。这条路径仍有额外拷贝。

- prepare.py 只向新目录展开固定提交的源码，检查归档与待修改文件的 SHA-256。原版程序和虚拟机保持原样。
- win_h264.rs 在 Windows 上检查实验开关和驱动返回的 780M 名称，按驱动的实际能力筛选 Constrained Baseline、Main 和 High。上游的 Linux 选择逻辑保留。不开放 HEVC 或 AV1 编码。设置仅影响载入新库的进程。默认关闭。
- 每个实验编码会话持有一次 1 ms 计时请求，销毁时成对释放。Windows 11 可能降低不可见应用的计时精度。高精度计时可能增加功耗，未验证续航。参见 [Microsoft 文档](https://learn.microsoft.com/en-us/windows/win32/api/timeapi/nf-timeapi-timebeginperiod)。
- 发行版 QEMU 静态链接了原始库。单独编译的库、设置环境变量或者启动本项目的日用入口都不会把补丁装进这个 QEMU。必须用配套 QEMU 源码链接实验库，在隔离测试机中显式启用 REIMS_LAB_780M_H264=1，并验证会话实际选择、失败回退、颜色、延迟和能耗。不能把独立测试的数据当成来宾会议成绩。

## 复现

需要 Python 3.13、PyAV 19.1、Rust MSVC 1.98.1、Visual Studio Build Tools、CMake 和已启动过的原版实验机日志。仅从日志提取用于选卡的临时 LUID，不将它写入结果。va_caps.py 核验原版三项 DLL，再调用 VA-API。probe.py 只使用合成帧，包和输出都留在 D 盘。每次给出新的结果目录名。构建目录需要预留空间。以下为仓库根目录下的 PowerShell 命令。

```powershell
$w = 'D:\Reims-macOS27\work'
$o = "$w\office"
$tool = 'tools/reims-office/encoder'
$env:TMP = $env:TEMP = "$o\tmp"
$env:CARGO_HOME = "$w\engine\cargo"
$env:CARGO_TARGET_DIR = "$o\target"
$env:PATH = "$w\engine\rust\bin;$o\cmaketools\cmake\data\bin;$env:PATH"
$env:PYTHONPATH = "$o\av-lib"
# 在新目录复现一次即可。已有源码和结果时不重复下载或覆盖。
curl.exe -fsSL "https://codeload.github.com/steelbrain/reims-vgpu/tar.gz/d06718de7bf23fa45668bd84c056a1ec6045c893" -o "$w\engine\reims.tar.gz"
curl.exe -fsSL "https://codeload.github.com/steelbrain/metal2vulkan/tar.gz/be289d6d80ebe0f837402283ef1805ba4ab09677" -o "$o\metal2vulkan.tar.gz"
python -B "$tool/prepare.py" "$w\engine\reims.tar.gz" "$o\experimental" --metal "$o\metal2vulkan.tar.gz"
cargo check --locked -j 2 -p reims-vgpu --manifest-path "$o\experimental\Cargo.toml"
python -B "$tool/../va_caps.py" --work $w
python -B "$tool/probe.py" a1 --work $w
python -B "$tool/probe.py" b1 --work $w --fine
python -B "$tool/probe.py" b2 --work $w --fine
python -B "$tool/probe.py" a2 --work $w
python -B "$tool/probe.py" wrapper1 --work $w --annex
```

## 本机实测

Windows 11、Ryzen 7 H 255、780M、Mesa D3D12 26.3.2。后端列出 H.264、HEVC、AV1 编码入口，VP9 只列解码。这里只把 H.264 交给 Reims 编码器实际验证。每种配置各 180 帧，NV12 移动亮条，30 fps 时间戳，不等待播放时钟。每次要求同步取回对应帧。P95 为 180 次调用耗时的第 171 个有序样本，吞吐包含生成画面，不含保存和解码。用独立 FFmpeg 解码器逐帧检查尺寸、解码错误和 9 个亮度采样点。

| 条件 | 720p High 帧/秒 | 720p P95 ms | 1080p High 帧/秒 | 1080p P95 ms | 1080p 最慢帧 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| A1 默认 | 64.19 | 15.990 | 62.48 | 15.935 | 119.388 |
| B1 1 ms | 287.98 | 4.158 | 218.89 | 5.202 | 89.778 |
| B2 1 ms | 274.02 | 4.833 | 227.22 | 5.363 | 36.103 |
| A2 默认 | 64.49 | 16.000 | 62.27 | 15.960 | 117.841 |

安装器同时运行，第一次默认组使用加入计时开关前的基准程序。4 轮 × 3 配置 × 2 尺寸 × 180 帧均通过，最大亮度误差 1。B1 的 1080p Constrained Baseline 最慢帧仍为 105.389 ms。重构后主程序与补丁共用同一计时和筛选模块，在库构建期间复核 1080p High 为 209.33 帧/秒，P95 5.775 ms，最慢 70.311 ms。不能将峰值吞吐等同于端到端低延迟或生产稳定性。

## 集成和出错恢复

`--annex` 在固定源码的 reims-vgpu 库内运行带 testkit 的 Windows 测试。它走实际 VaEncoder 会话、主机内存上传和 Annex B 封装，绕过来宾设备和 QEMU。启用之前先检测显卡和 DLL。复现时建议先将实验机正常关机，给 Rust 编译和链接留出内存。

本机 MSVC release 库构建成功。集成测试以固定量化参数验证 720p 与 1080p 下的 Constrained Baseline、Main、High。每组送 61 帧，第 5 帧仅提供 16 字节输出空间。所有组均报告该帧溢出，并在下一帧重新给出关键帧和参数集。六路码流均由独立解码器读回 60 帧，共 360 帧。每帧检查尺寸、格式、错误标记和 12 个亮度点，最大采样误差 2。再次通过 probe.py 入口复核，结果一致。样本、临时选卡标识和二进制文件不提交。

Studio 27 已使用 CLANG64 gnullvm 和 mesa_fence.py 补丁完成集成。原版入口保留。详见 [Studio 测试](../../reims-golden/STUDIO.md)。
