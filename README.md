# RealSense RGB-D 采集

Windows 下用 VS Code 打开 RGBD.code-workspace，按 Ctrl+Shift+B 运行。首次配置需要 Python 3.11，在项目根目录执行以下 PowerShell 命令。已有 .venv311 时可以直接运行最后一行。

```powershell
New-Item -Force -ItemType Directory .cache
$env:TEMP=$env:TMP=$env:PIP_CACHE_DIR="$PWD\.cache"
py -3.11 -m venv .venv311
.\.venv311\Scripts\python.exe -m pip install -r requirements.txt
.\.venv311\Scripts\python.exe capture.py
```

用 USB 3 连接相机，关闭其他占用相机的程序。点击预览窗口，切到英文输入法，轻按下列按键。

|键|操作|
|---|---|
|R|开始，或在暂停后继续同一段录像|
|P|暂停写入，保持预览|
|S|结束本段并返回预览，再按 R 创建新文件|
|Q / Esc|结束并退出|

开始和结束一段时会重启相机流，请等曝光稳定后再移动物体。用 Q 正常退出，避免强行终止导致文件索引不完整。剩余空间低于 5 GiB 时停止录制。

每段保存为 image/rgbd_日期_时间_微秒.bag，可用 RealSense Viewer 回放。SDK 同时记录彩色流和原生 Z16 深度流，目标为 1280×720 和 848×480，各 30 FPS。预览 FPS 仅代表界面处理速度。按未压缩像素估算每分钟约 6.4 GB，实际大小取决于 SDK 编码。

深度预览按 0 至 2 米映射颜色，黑色表示无效值。Center Z 是深度图中心像素沿光轴的距离。两路镜头视角不同，制作分割数据集时用 rs.align(rs.stream.color) 对齐后再通过彩色掩膜取深度。原生深度值乘以设备 depth_scale 得到米。

录像、虚拟环境、缓存均由 .gitignore 排除。
