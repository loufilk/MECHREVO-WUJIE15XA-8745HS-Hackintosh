# Windows x64 → ARM64 的翻译缓存实验

本实验基于 [Reims d06718d](https://github.com/steelbrain/reims-vgpu/tree/d06718de7bf23fa45668bd84c056a1ec6045c893)，使用发行版附带的 QEMU 11.1.90。Rust 代码修改 `reims-ctl` 生成的 vmapple 启动参数。原有 `-accel tcg,thread=multi` 增加可选的 `tb-size`，单次只指定一个加速器。实测试过另加一个 `-accel`，首项可用时 QEMU 仍然选择第一项。保留原版 GPU 驱动、Ambrosia、4 vCPU 和 8 GiB 来宾内存。没有重写 TCG 翻译器或 Metal 后端。

## 测量结果

测试机为 Ryzen 7 H 255、32 GiB、Windows 11。独立 QEMU virt 机器无磁盘、无网卡，使用 256 MiB RAM。一个核心执行程序，其余核心保持 PSCI 关机状态。AArch64 指令流中每个块有三条整数运算和一条直接分支。每轮向 PL011 送出虚拟计数器起止值以及校验和。宿主同时计时并读取 `info jit`。QEMU 顺序启动，原 macOS 进程仍在，宿主用电池，存在编译及调度噪声。

| 顺序 | 缓存 | 第一轮 ms | 第二轮 ms | 第三轮 ms | 清空次数 | 三轮墙钟秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A1 | 默认 1024 MiB | 20473.8 | 18017.3 | 18174.4 | 3 | 56.67 |
| B1 | 1536 MiB | 20478.2 | 266.6 | 267.1 | 0 | 21.02 |
| B2 | 1536 MiB | 23858.7 | 324.6 | 318.5 | 0 | 24.51 |
| A2 | 默认 1024 MiB | 18575.7 | 19937.2 | 20142.7 | 3 | 58.66 |

365 万个块在大缓存中占约 1118 MiB。每轮校验和均为 3330628650000。这是刻意跨过 1 GiB 容量的重复负载，三轮总时间均值约 57.67 vs 22.77 秒，首次翻译没有稳定收益。小对照组 30 万块约占 92 MiB，A/B/B/A 的总时间为 1.55、1.95、1.93、1.97 秒，无清空，未证明加速。不要据此推算 macOS 开机、访达或游戏帧率。

## 复测

在仓库根目录中使用 PowerShell 运行。所有写入都在指定工作盘。将下面的工作盘路径改为自己的数据根目录。复测无需关机，建议先结束其他负载。单进程压力测试会额外占用约 1.5–2 GiB 内存。

```powershell
$root = 'D:\Reims-macOS27\work\reims'
$kit = "$root\chain\reims-vgpu-2026-12-12.d06718d-windows-x86_64"
$exe = "$kit\qemu\bin\qemu-system-aarch64.exe"
$env:TEMP = $env:TMP = "$root\tmp"
$tool = 'tools/reims-arm64'
python -B "$tool/engine/tcgbench.py" --qemu $exe --base "$root\tmp" --blocks 3650000 --cache 0 1536 1536 0
python -B "$tool/engine/tcgbench.py" --qemu $exe --base "$root\tmp" --blocks 300000 --cache 0 1536 1536 0
```

## 构建与切换

需要 Windows x64、Python 3.13、Rust 1.98.1 MSVC、Windows SDK。用原版控制器生成一次 `command` 后，数据根目录的 `data\prebuilt` 下有对应的 `Config-*.cpio`。使用原控制器命令实际指定的文件。准备程序只提取已经固定 SHA-256 的公开图形模块，不会复制整份配置到源代码。不要提交构建目录、私有配置、日志或二进制。

```powershell
$lab = 'D:\Reims-macOS27\work\engine'
$env:CARGO_HOME = "$lab\cargo"
$env:CARGO_TARGET_DIR = "$lab\target"
$rev = 'd06718de7bf23fa45668bd84c056a1ec6045c893'
New-Item -ItemType Directory -Force -Path $lab | Out-Null
curl.exe -fSL "https://codeload.github.com/steelbrain/reims-vgpu/tar.gz/$rev" -o "$lab\reims.tar.gz"
$stock = "$root\data\prebuilt\Config-f99cd0c038fc615c.cpio"
python -B "$tool/engine/prepare.py" "$lab\reims.tar.gz" "$lab\new-source" --stock $stock --build
if ($LASTEXITCODE) { throw 'Build failed' }
$dest = "$kit\bin\reims-ctl-cache.exe"
Copy-Item -LiteralPath "$lab\target\release\reims-ctl.exe" -Destination $dest
(Get-FileHash -LiteralPath $dest).Hash | Set-Content "$kit\bin\reims-ctl-cache.sha256" -Encoding ascii
python -B "$tool/reims27.py" --root $root --tcg-cache-mib 1536 check-cache
if ($LASTEXITCODE) { throw 'Unexpected change in generated command' }
```

准备程序需要全新的源码目标目录。原版控制器不被覆盖。缓存版每次冷启动都会校验文件摘要和启动命令，除版本注释、空行和指定的缓存容量外，遇到任何差异会拒绝启动。额外预留 512 MiB 物理内存。

- 已经正常关机后，用 `python -B tools/reims-arm64/reims27.py --tcg-cache-mib 1536 open` 试验。
- 恢复默认时，正常关机后用 `python -B tools/reims-arm64/reims27.py open`。
- 运行或暂停后重连不会改变缓存。使用 `Get-ReimsStatus.ps1` 查看 `TranslationCacheMiB`、`TranslationFlushes` 和运行时间。实验首轮只校验启动命令和独立指令流，未重启现有 macOS 进行端到端复测。
