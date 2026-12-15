# Studio 27 离线实验版

保留 26 和原 27，优化版使用独立的 101 GiB 虚拟盘。HAO 降低了部分来宾保护，不应接入真实账户和个人文件。用 office26.py --studio --silent --work D:/Reims-macOS27/work status 检查，末尾改用 open 或 stop 启停。加 --stock-engine 可回退引擎，使用同一系统盘。

WHPX 8 vCPU、8 GiB、VirtIO IOThread，关闭 x-avx512-xstate 后保留 AVX2，WindowManager 在观察期间停止反复崩溃。两次启动到桌面为 91.6 和 127.1 秒，包含登录。26 历史记录约 46–48 秒。

固定 Reims d06718de、metal2vulkan be289d6d、QEMU c143c2f4、keycodemapdb f5772a62，CLANG64 gnullvm，Mesa 26.3.2。编码上传同步修复前有 444/1440 帧标记错误，加入 GPU fence 后同组为零。部署版另测 7200 帧采样通过，1080p 两轮 P95 为 22.89 和 17.43 ms，最长延迟约 1.59 秒。未测试真实会议。

另测让 Mesa 和 Reims 共用系统 D3D12 设备创建路径。两组各 2160 帧均无采样、重复或时间戳错误。1080p 解码吞吐中位数约从 120 提升到 164 帧/秒，首次突发编码 P95 从 102.12 升至 487.96 ms。仅一次顺序对照，保留原部署 DLL。合成吞吐不代表屏幕帧率。
