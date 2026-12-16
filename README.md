# RealSense RGB-D 采集

Windows 下用 VS Code 打开 RGBD.code-workspace，按 Ctrl+Shift+B 运行。首次配置需要 Python 3.11，在项目根目录执行以下 PowerShell 命令。已有 .venv311 时可以直接运行最后一行。

```powershell
New-Item -Force -ItemType Directory .cache
$env:TEMP=$env:TMP=$env:PIP_CACHE_DIR="$PWD\.cache"
py -3.11 -m venv .venv311
.\.venv311\Scripts\python.exe -m pip install -r requirements.txt
.\.venv311\Scripts\python.exe capture.py
```

用 USB 3 连接相机，关闭其他占用相机的程序。双击 run.cmd 也可以启动。窗口内可直接点击中文按钮，或切到英文输入法使用下列快捷键。

|键|操作|
|---|---|
|R|开始，或在暂停后继续同一段录像|
|P|暂停写入，保持预览|
|S|结束本段并返回预览，再按 R 创建新文件|
|Q / Esc|结束并退出|

开始和结束一段时会重启相机流，请等曝光稳定后再移动物体。用 Q 正常退出，避免强行终止导致文件索引不完整。剩余空间低于 5 GiB 时停止录制。

每段保存为 image/rgbd_日期_时间_微秒.bag，可用 RealSense Viewer 回放。SDK 同时记录彩色流和原生 Z16 深度流，目标为 1280×720 和 848×480，各 30 FPS。预览 FPS 仅代表界面处理速度。按未压缩像素估算每分钟约 6.4 GB，实际大小取决于 SDK 编码。

深度预览按 0 至 2 米映射颜色，黑色表示无效值。中心深度 是深度图中心像素沿光轴的距离。两路镜头视角不同，制作分割数据集时用 rs.align(rs.stream.color) 对齐后再通过彩色掩膜取深度。原生深度值乘以设备 depth_scale 得到米。

录像、虚拟环境、缓存均由 .gitignore 排除。

## 状态与日志

顶部显示正在录制、已暂停录制、已停止录制或相机未连接。按钮按下后会显示操作进度，灰色按钮表示当前不可用。连接失败时检查相机后点击“重新连接”。点击“打开保存目录”可查看录像。

- 本次已保存按程序启动以来正常关闭、收到过成对画面且文件非空的录像段数统计。暂停后继续仍是同一段。此计数不代表已完成回放验证。
- 目录非空录像文件数在启动和保存后统计，包含历史 .bag 文件，可能包含未完整写入的文件。
- 当前段接收数是录制期间程序收到的彩色与深度画面对数，暂停期间不增加。实际写入量以回放为准。
- 采集日志记录操作时间、状态切换、保存文件名和异常提示。退出后日志不保留。

界面使用 Python 自带的 tkinter，需要可用的 Tcl/Tk 和桌面环境。运行 python -m unittest -v 可用模拟设备测试按钮和保存逻辑。
