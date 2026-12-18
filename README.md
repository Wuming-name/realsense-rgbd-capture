# RealSense RGB-D 数据采集使用手册

在 Windows 上连接 RealSense 相机，录制完整的彩色与深度视频，并按时间间隔导出适合目标识别、实例分割和抓取定位的图像组。默认每秒约 2 组。

[下载适合打印的 PDF 手册](RealSense_RGBD_Guide.pdf)

## 彩色曝光和采集参数

预览时点“恢复自动”，等待亮度稳定。参考右侧相机读数，在输入框填入范围内的数值并按回车或点“应用手动值”。白色物体过亮时可以先降低约 20%，再观察棱边和阴影。数值和步长使用设备原生单位。手动设置只影响彩色传感器。录制和暂停时不能修改，自动模式下相机仍会自行调节。要更改曝光，请停止保存后再调。

每段录像保留原目录和 pairs.csv，另存以下参数。

- settings.json 保存开始录制时设备型号、序列号、固件、抽帧间隔及支持的彩色和深度选项。对外分享前留意序列号。
- exposure.csv 按两路时间戳记录采集时收到的帧元数据和最近一次传感器读数。传感器读数约每半秒刷新。
- frames/camera.json 保留内参、深度单位、深度到彩色的外参，增加帧率、格式及 capture_settings 快照。
- frames/exposure.csv 按 PNG 文件名关联参数。actual_exposure 等列来自帧元数据，sensor_exposure 等列为最近的传感器读数，二者的原生单位可能不同。缺失值留空。旧录像没有记录的信息无法补回。

## 01 获取项目

### 开始前准备
准备 Windows 10 或 11 的 64 位电脑、USB 3 数据线、支持下列双流配置的 RealSense 相机和可用的 D 盘。先将相机直接接入电脑，关闭占用相机的其他程序。

|工具|用途与检查方法|
|---|---|
|Git for Windows|下载和更新代码。打开 PowerShell，运行 git --version。|
|Python 3.11 x64|推荐安装到 D 盘，保留 pip、venv 和 Tcl/Tk。输入 py -0p 检查。|
|VS Code|可选。也可以双击启动脚本，无需配置编辑器。|

[Git 下载](https://git-scm.com/download/win) · [Python 下载](https://www.python.org/downloads/windows/) · [VS Code 下载](https://code.visualstudio.com/)

### 首次下载用 git clone
从开始菜单打开 PowerShell。逐行复制下列命令。第二行把项目下载到 D 盘指定目录。公开仓库可以匿名读取，不需要配置 SSH 密钥。

```powershell
Set-Location D:\
git clone https://github.com/Wuming-name/realsense-rgbd-capture.git RGBD
Set-Location D:\RGBD
git remote -v
Get-ChildItem -Name
```

确认能看到 capture.py、export_rgbd.py、requirements.txt 和 run.cmd。若 D:\RGBD 已有文件，请改用空目录并同步修改后文路径。已有可用项目的用户可以跳到第 3 节。

### 不使用 Git 也可以下载
打开 [项目主页](https://github.com/Wuming-name/realsense-rgbd-capture)，点击 Code → Download ZIP。解压后把含 capture.py 的那一层文件夹放到 D:\RGBD。不要直接在压缩包里运行。ZIP 下载的副本不能直接执行 git pull。

仓库不包含个人录像、缓存和虚拟环境。第一次下载后没有 image 文件夹是正常现象，程序启动时会自动创建。

## 02 配置 Python 环境

### 把新环境与缓存放在 D 盘
在同一个 PowerShell 窗口执行以下命令。临时目录和 pip 缓存设置仅在本窗口有效。以后新开窗口安装依赖时，先重新设置这三个变量。

```powershell
Set-Location D:\RGBD
New-Item -ItemType Directory -Force .cache | Out-Null
$env:TEMP = $env:TMP = $env:PIP_CACHE_DIR = "$PWD\.cache"
py -3.11 -m venv .venv311
$python = ".\.venv311\Scripts\python.exe"
& $python -m pip install -r requirements.txt
```

如果找不到 py，或 py -0p 没有列出 Python 3.11，请将上面的建环境命令换成下面这一行，按实际安装位置修改。随后继续执行 $python 赋值及安装命令。

```powershell
& "D:\Python311\python.exe" -m venv .venv311
```

### 核对依赖和解释器
项目锁定 numpy 2.4.6、opencv-python 5.1.0.95、pyrealsense2 2.59.2.11152。请以下载版本中的 requirements.txt 为准。直接使用虚拟环境的解释器，无需激活脚本。

```powershell
& $python -c "import sys,tkinter,cv2,numpy,pyrealsense2; print(sys.executable)"
& $python -m pip check
& $python -m unittest -v
```

第一条应显示 D:\RGBD\.venv311\Scripts\python.exe。第二条应无依赖冲突，第三条应以 OK 结束。测试需要图形桌面，使用模拟设备和 SDK 软件设备，不能替代实机试录。

### 已有环境如何处理
如果项目里已有可工作的 .venv311，可以直接启动。用 uv 创建的环境可能没有 pip，需要补装时可先运行下列命令。切勿将其他电脑的虚拟环境直接复制过来。

```powershell
.\.venv311\Scripts\python.exe -m ensurepip --upgrade
```

## 03 启动与录制

### 三种启动方式任选一种
双击项目根目录中的 run.cmd。或者用 VS Code 打开 RGBD.code-workspace，按 Ctrl + Shift + B 运行默认采集任务。需要查看完整报错时，在项目根目录执行下列命令。

```powershell
.\.venv311\Scripts\python.exe capture.py
```

### 第一次试录
启动后确认左右两幅画面都在更新。“已停止录制”表示连接成功、仅预览。右图十字处显示的是深度相机光轴方向的深度。伪彩色显示范围为 0 至 2 米，黑色表示无效值。

|操作|结果|
|---|---|
|开始录制  R|创建新目录并录制。等日志显示“正在录制”再开始摆放。|
|暂停录制  P|暂停写入，继续显示现场画面。|
|继续录制  R|写入同一段录像，抽帧设置不变。|
|停止并保存  S|结束录像，恢复预览，后台导出配对图像。|
|打开保存目录|打开项目下的 image，按日期和时间查找本段。|
|重新连接|连接失败时，排除占用或接线问题后点击。|
|退出  Q 或 Esc|结束当前录像，等待导出完成后退出。|

### 设置相邻图片的时间间隔
开始前填写“抽帧间隔（秒）”。填 0.5 表示每秒约 2 组，填 1 表示每秒约 1 组，填 0.25 表示每秒约 4 组。暂停期间不能修改，重启程序恢复默认值。完整录像仍按相机帧率记录。

试录 10 秒，期间缓慢改变物体朝向。点击停止后等日志出现“已导出”，预计得到约 20 组。时间戳配对、丢帧、暂停和片段长度会影响数量。不要在导出期间强行关闭终端。

“本次已保存”按本次启动后正常结束、有画面且非空的录像段数统计。“目录非空录像文件”包含历史文件。“当前段接收”是程序收到的画面对数。训练样本数以 pairs.csv 为准。

## 04 相机与布光设置

### 黑色背景上的白色打印件
把相机固定在部署时的支架上，覆盖整个抓取区域。先将最小物体分别放在中心和四角，确认彩色图和深度图都能看见。支架位置改变后，重新检查相机到机器人基座的外参。

|参数|建议起点与判断依据|
|---|---|
|彩色流|程序固定为 1280×720、30 帧/秒。以原尺寸 PNG 检查边缘。|
|深度流|848×480、30 帧/秒、Z16。先保留深度自动曝光作为基线。|
|彩色曝光|静态试 4、8、12 毫秒附近的可用档位，运动先试 2 至 5 毫秒。|
|彩色增益|先用低档。噪点多时先改善照明，再逐档增加增益。|
|白平衡|固定灯光下用中性灰卡自动测一次，稳定后锁定同一色温。|
|对比度和锐度|先用默认值。避免锐化造成白边，检查小物体的棱线。|

这些曝光时间是实验起点。设备的可用档位与单位可能不同，请核对实际曝光读数。不要把毫秒数直接当成 SDK 控制值。彩色与深度传感器要分别设置。

### 可操作的调试流程
1. 在相机左右前方约 45° 放置两盏带柔光罩的灯，一侧稍弱。保留侧面明暗差，避免顶面反光和背景褶皱。用固定的灯光和支架完成所有对照。
2. 退出采集程序，在 RealSense Viewer 中选择彩色传感器。先看自动曝光效果，再关掉彩色自动曝光，固定低增益，逐档缩短曝光。检查白色块顶面、侧面和边线是否可分。
3. 保持设置不变，录制静止与移动两组样本。静止清晰但移动拖影时缩短曝光并补光。静止也发虚时检查镜头、距离、相机晃动和目标像素大小。
4. 关闭 Viewer 再运行本项目，检查导出的 PNG。启动录制会重启相机流，不能假设 Viewer 的设置会保留。在采集界面应用手动曝光并核对读数。增益与白平衡仍需在外部调节。

[RealSense 深度配置参考](https://github.com/realsenseai/librealsense/wiki/D400-Series-Visual-Presets) · [彩色曝光档位说明](https://github.com/realsenseai/librealsense/issues/5493)

## 05 找到图片和深度数据

### 每段录像对应一个目录
在 image 下打开 rgbd_日期_时间_微秒 文件夹。recording.db3 为完整录像。frames.partial 表示仍在导出或导出中断，完成后目录名变为 frames。

|相对路径|数据用途|
|---|---|
|frames/color|1280×720 彩色 PNG，用于标注、检测和分割。|
|frames/depth_raw|848×480 原生 16 位深度 PNG，保留深度相机视角。|
|frames/depth_aligned|1280×720 对齐深度 PNG，可用彩色图掩膜取值。|
|frames/pairs.csv|同名文件、两路帧号、时间戳和绝对时间差，单位为毫秒。|
|frames/camera.json|两路内参、畸变、相机间外参、深度比例和抽帧间隔。|

三类图像按文件名配对。例如 000001.png 对应同一组。按原位深读取深度 PNG，零值无效。有效像素乘 depth_unit_m 得到米。对齐会产生空洞，建议在物体掩膜内部取有效深度中位数。相机间外参不能替代机械臂手眼标定。

### 从旧录像重新抽帧
以下命令选取最近修改的录像。先查看打印的路径，确认是要处理的文件且已结束录制，再执行最后一行。也可手动将 $clip 指向某一段录像的完整路径。

```powershell
Set-Location D:\RGBD
$clip = Get-ChildItem .\image -Filter *.db3 -Recurse |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
$clip.FullName
.\.venv311\Scripts\python.exe export_rgbd.py $clip.FullName --interval 0.5
```

命令行结果另存为 samples_500ms。已有同名目录不会覆盖。若需重试，先把对应的旧结果或 .partial 文件夹改名备份。旧版单文件录像的图片保存在与录像同名的目录下。

配对要求两路时间戳属于同一时钟域，时间差不超过约 16.67 毫秒。导出按彩色时间戳抽帧，首个采样点偏移半个抽帧间隔，最多 0.25 秒。极短的录像可能没有合格样本。

## 06 验收数据和维护项目

### 批量采集前检查
建议在中心和四角各取 10 组样本，包含静止、旋转和部分遮挡。以下是试采筛选目标，需结合目标尺寸、设备和抓取误差调整。

|检查项|初步验收方法|
|---|---|
|白色物体高光|在白块内部检查三通道均不低于 250 的像素，争取低于 1%。|
|边缘和尺度|按训练输入尺寸查看最小目标，棱线可分、无明显拖影。|
|目标深度|在收缩后的目标掩膜内检查非零比例，先争取达到 90%。|
|样本多样性|改变朝向、位置和遮挡。场景没变时暂停，不靠抽帧去重。|
|训练集划分|按录像、摆放批次或日期分组，避免相邻帧跨训练集和验证集。|

界面的近纯白比例统计整幅缩小的预览图，达到 0.3% 会提示。小白块即使整块过曝，也可能不触发提示。请同时查看原图。静态物体深度还要对照实测距离，并记录多帧波动。

### 常见问题
|现象|处理办法|
|---|---|
|找不到解释器|检查当前目录和 .venv311 文件夹，按第 2 节重新建立环境。|
|安装提示没有匹配版本|检查 64 位 Python 3.11、网络和软件源是否提供锁定版本。|
|相机未连接|关闭 Viewer 等应用，检查 USB 3 线与接口，点击重新连接。|
|启动录制失败|查看日志中的 SDK 原因。此版本要求 .db3，不能改为 .bag。|
|导出未完成|检查磁盘和日志。低于 5 GiB 会停止录制或导出，保留原录像。|

### 更新代码
退出采集程序，在克隆目录执行 git status。若有本地修改先备份或提交，工作区干净时再更新。更新后按第 2 节重新安装依赖并测试。采集数据不随 Git 同步，请另行备份。

```powershell
git status
git pull --ff-only
```
