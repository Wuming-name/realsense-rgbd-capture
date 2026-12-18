"""RealSense 彩色与深度录像采集。"""
import os
import csv
import camera_settings as settings
import shutil
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from export_rgbd import DEFAULT_INTERVAL, export, validate_interval
from datetime import datetime
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from tkinter.scrolledtext import ScrolledText

import cv2
import numpy as np
import pyrealsense2 as rs

OUTPUT = Path(__file__).resolve().parent / "image"
MIN_GIB = 5
RECORD_SUFFIX = ".db3"  # pyrealsense2 2.59.2 要求使用此扩展名
IDLE, REC, PAUSE, OFF = "已停止录制", "正在录制", "已暂停录制", "相机未连接"


def free_space():
    return shutil.disk_usage(OUTPUT).free / 2**30


def preview(color, depth, scale):
    """仅对预览副本缩放、着色。"""
    h, w = depth.shape
    z = depth[h // 2, w // 2] * scale
    heat = cv2.applyColorMap(cv2.convertScaleAbs(depth, alpha=255 * scale / 2),
                             cv2.COLORMAP_TURBO)
    heat[depth == 0] = 0
    rgb, heat = [cv2.resize(im, (544, 306)) for im in (color, heat)]
    cv2.drawMarker(heat, (272, 153), (255, 255, 255), cv2.MARKER_CROSS, 18, 1)
    white = cv2.inRange(rgb, (250, 250, 250), (255, 255, 255))
    return ([cv2.imencode(".ppm", im)[1].tobytes() for im in (rgb, heat)],
            z, cv2.countNonZero(white) * 100 / white.size)


class Camera:
    """所有设备调用在同一个工作线程执行，界面线程只处理事件。"""
    def __init__(self):
        self.commands = Queue()
        self.events = Queue()
        self.images = Queue(maxsize=1)
        self.pipe = self.recorder = self.path = None
        self.state = OFF
        self.elapsed = self.pairs = 0
        self.sensors = ()
        self.manual = None
        self.exposure_selected = False
        self.interval = DEFAULT_INTERVAL
        self.trace = None

    def exposure_status(self):
        sensor = self.sensors[0]
        self.events.put(("exposure", settings.limits(sensor),
                         settings.read(sensor, "enable_auto_exposure"),
                         settings.read(sensor, "exposure")))

    def apply_exposure(self, value):
        try:
            self.manual = settings.configure(self.sensors[0], value)
            self.exposure_selected = True
            mode = "自动" if self.manual is None else f"手动 {self.manual:g}"
            self.events.put(("log", "彩色曝光已设置为" + mode))
        except (RuntimeError, ValueError) as exc:
            self.events.put(("log", f"调节曝光失败，请检查读数：{exc}"))
        self.exposure_status()

    def change(self, state, message):
        self.state = state
        self.events.put(("state", state, message))

    def start(self, record=False):
        if record and free_space() < MIN_GIB:
            self.change(IDLE, "剩余空间不足 5 吉字节，无法开始录制。")
            return
        self.close()
        cfg = rs.config()
        cfg.enable_stream(rs.stream.color, 1280, 720, rs.format.bgr8, 30)
        cfg.enable_stream(rs.stream.depth, 848, 480, rs.format.z16, 30)
        if record:
            folder = OUTPUT / datetime.now().strftime("rgbd_%Y%m%d_%H%M%S_%f")
            folder.mkdir()
            self.path = folder / ("recording" + RECORD_SUFFIX)
            cfg.enable_record_to_file(str(self.path.relative_to(OUTPUT)))
        pipe = rs.pipeline()
        profile = pipe.start(cfg)
        self.pipe = pipe
        device = profile.get_device()
        self.scale = device.first_depth_sensor().get_depth_scale()
        self.recorder = device.as_recorder() if record else None
        self.sensors = (device.first_color_sensor(), device.first_depth_sensor())
        if self.exposure_selected:
            try:
                settings.configure(self.sensors[0], self.manual)
            except (RuntimeError, ValueError) as exc:
                if record:
                    raise
                self.exposure_selected = False
                self.events.put(("log", f"未能恢复曝光，已使用相机当前设置：{exc}"))
        elif settings.limits(self.sensors[0]) and settings.read(self.sensors[0], "enable_auto_exposure") == 0:
            self.manual = settings.read(self.sensors[0], "exposure")
            self.exposure_selected = self.manual is not None
        self.exposure_status()
        if record:
            settings.snapshot(folder, device, self.sensors, self.interval)
            self.trace = (folder / "exposure.csv").open("w", newline="", encoding="utf-8")
            self.writer = csv.writer(self.trace)
            self.writer.writerow(settings.HEADER + settings.READBACK)
            self.next_read = 0
        self.started = self.tick = self.last = time.monotonic()
        self.elapsed = self.pairs = self.count = self.fps = 0
        self.free = free_space()
        self.change(REC if record else IDLE,
                    f"开始录制  {self.path.parent.name}" if record else "相机已连接，实时预览中。")

    def close(self, failed=False):
        path, self.path = self.path, None
        pipe, self.pipe = self.pipe, None
        self.recorder = None
        self.sensors = ()
        try:
            if pipe is not None:
                pipe.stop()
            del pipe
            if path:
                if not failed and self.pairs and path.stat().st_size > 0:
                    self.events.put(("saved", path, self.pairs))
                else:
                    detail = f"请检查 {path}" if path.exists() else "未生成录像文件"
                    self.events.put(("log", f"未计入本次段数。{detail}"))
        finally:
            self.state = OFF
            if self.trace:
                self.trace.close()
                self.trace = self.writer = None

    def handle(self, cmd):
        if isinstance(cmd, tuple) and self.state == IDLE:
            self.apply_exposure(cmd[1])
        elif cmd == "connect" and self.state == OFF:
            self.start()
        elif cmd == "record" and self.state == IDLE:
            self.start(True)
        elif cmd == "record" and self.state == PAUSE:
            self.recorder.resume()
            self.started = time.monotonic()
            self.change(REC, "继续录制当前录像。")
        elif cmd == "pause" and self.state == REC:
            self.recorder.pause()
            self.elapsed += time.monotonic() - self.started
            self.change(PAUSE, "已暂停写入，实时预览继续。")
        elif cmd == "stop" and self.state in (REC, PAUSE):
            self.start()
        else:
            self.change(self.state, "当前状态已更新。")

    def frame(self):
        ok, frames = self.pipe.try_wait_for_frames(100)
        now = time.monotonic()
        if now - self.last > 5:
            raise TimeoutError("相机连续五秒未返回完整画面。")
        if not ok:
            return
        color, depth = frames.get_color_frame(), frames.get_depth_frame()
        if not color or not depth:
            return
        self.last = now
        self.count += 1
        if self.state == REC:
            self.pairs += 1
            if now >= self.next_read:
                self.readback = [settings.read(s, k) for s in self.sensors for k in settings.DYNAMIC]
                self.next_read = now + .5
                self.trace.flush()
            self.writer.writerow([color.timestamp, depth.timestamp] + settings.metadata(color)
                                 + settings.metadata(depth) + self.readback)
        if now - self.tick >= .5:
            self.fps = self.count / (now - self.tick)
            self.tick, self.count = now, 0
            self.free = free_space()
            if self.state == IDLE:
                self.exposure_status()
            if self.path and self.free < MIN_GIB:
                self.events.put(("log", "磁盘空间不足，正在自动结束录像。"))
                self.commands.put("stop")
        if not self.images.full():
            pictures, z, white = preview(np.asanyarray(color.get_data()),
                                  np.asanyarray(depth.get_data()), self.scale)
            duration = self.elapsed + (now - self.started if self.state == REC else 0)
            self.images.put((pictures, z, self.fps, duration, self.free, self.pairs, white))

    def run(self):
        self.commands.put("connect")
        while True:
            cmd = None
            try:
                try:
                    cmd = self.commands.get(block=self.pipe is None)
                except Empty:
                    self.frame()
                    continue
                if cmd == "quit":
                    self.close()
                    break
                self.handle(cmd)
            except Exception as exc:
                print("采集异常", exc, flush=True)
                retry = cmd == "record" and self.state == OFF
                stage = "启动录制失败" if retry else "采集异常"
                self.events.put(("log", f"{stage}，设备驱动返回：{exc}"))
                try:
                    self.close(failed=True)
                except Exception as stop_error:
                    print("关闭异常", stop_error, flush=True)
                if retry:
                    self.events.put(("log", "正在自动恢复预览…"))
                    self.commands.put("connect")
                    continue
                self.change(OFF, "采集异常，已停止。请检查相机连接、设备占用和磁盘空间后重试。")
                if cmd == "quit":
                    break
        self.events.put(("exit",))


BG, CARD, TEXT, MUTED = "#101924", "#1b2939", "#eff5fc", "#afc1d5"
FONT = "Microsoft YaHei UI"


class App:
    def __init__(self, root):
        self.root = root
        root.title("英特尔深度相机 · 图像采集")
        root.configure(bg=BG, padx=16, pady=12)
        root.resizable(False, True)
        self.camera = Camera()
        self.saved = 0
        self.exports = ThreadPoolExecutor(max_workers=1)
        self.pending = 0
        self.stopped = False
        self.closing = False
        self.state = "正在连接相机"
        self.busy = True

        def bar():
            box = tk.Frame(root, bg=BG)
            box.pack(fill="x", pady=4)
            return box

        def label(parent, text, size=11, fg=TEXT, **kwargs):
            item = tk.Label(parent, text=text, bg=BG, fg=fg, font=(FONT, size), **kwargs)
            item.pack(side="left", padx=5)
            return item

        top = bar()
        label(top, "彩色与深度采集", 17)
        self.status = label(top, self.state, 13, "#57dfbd")
        self.stats = label(top, "", 12)
        row = bar()
        self.views = []
        for title in ("彩色画面    1280 × 720", "深度画面    848 × 480"):
            pane = tk.Frame(row, bg=CARD)
            pane.pack(side="left", padx=4)
            tk.Label(pane, text=title, fg=MUTED, bg=CARD, font=(FONT, 10),
                     anchor="w", padx=10, pady=5).pack(fill="x")
            canvas = tk.Canvas(pane, width=544, height=306, bg="#0a111a", highlightthickness=0)
            canvas.pack()
            self.views.append(canvas)
        self.clear()
        self.metrics = label(bar(), "等待相机画面…", 11, MUTED)
        options = bar()
        label(options, "抽帧间隔（秒）")
        self.clip_interval = DEFAULT_INTERVAL
        self.interval = tk.StringVar(root, value=str(DEFAULT_INTERVAL))
        self.entry = tk.Entry(options, textvariable=self.interval, width=8,
                              font=(FONT, 11), justify="center")
        self.entry.pack(side="left", padx=4)
        self.rate = label(options, "", 10, MUTED)
        self.interval.trace_add("write", self.show_rate)
        self.show_rate()
        self.highlight = label(options, "", 10)
        exposure = bar()
        label(exposure, "彩色曝光")
        self.exposure_value = tk.StringVar(root)
        self.exposure_input = tk.Entry(exposure, textvariable=self.exposure_value,
                                       width=8, justify="center", font=(FONT, 11))
        self.exposure_input.pack(side="left", padx=4)
        self.exposure_input.bind("<Return>", lambda _: self.set_exposure(False))
        self.manual_btn = tk.Button(exposure, text="应用手动值", command=lambda: self.set_exposure(False))
        self.auto_btn = tk.Button(exposure, text="恢复自动", command=lambda: self.set_exposure(True))
        for b in (self.manual_btn, self.auto_btn):
            b.configure(bg="#285c94", fg="white", font=(FONT, 10), relief="flat", padx=10)
            b.pack(side="left", padx=4)
        self.exposure_label = label(exposure, "等待读取相机参数", 10, MUTED)
        self.bounds = None
        controls = bar()
        self.buttons = {}
        for cmd, text, color in [
            ("record", "开始录制", "#087560"), ("pause", "暂停录制", "#945809"),
            ("stop", "停止并保存", "#b13847"), ("connect", "重新连接", "#285c94"),
            ("folder", "打开保存目录", "#31465e"), ("quit", "退出", "#31465e")]:
            button = tk.Button(controls, text=text, width=12, pady=7, bg=color, fg="white",
                               font=(FONT, 11, "bold"), relief="flat", overrelief="raised",
                               activebackground="#407cc0", activeforeground="white",
                               disabledforeground="#8496ac", cursor="hand2",
                               command=lambda c=cmd: self.request(c))
            button.base = color
            button.pack(side="left", expand=True, fill="x", padx=4)
            self.buttons[cmd] = button
        label(bar(), "采集日志", 12)
        self.history = ScrolledText(root, height=5, width=80, bg=CARD, fg=TEXT,
                                    font=(FONT, 10), relief="flat", padx=10, pady=5, state="disabled")
        self.history.pack(fill="both", expand=True, padx=4)
        self.log(f"保存目录  {OUTPUT}")
        self.update_stats()
        self.refresh()
        root.protocol("WM_DELETE_WINDOW", lambda: self.request("quit"))
        root.bind("<KeyPress>", self.key)
        Thread(target=self.camera.run, daemon=True).start()
        root.after(20, self.poll)

    def clear(self):
        for view in self.views:
            view.delete("all")
            view.create_text(272, 153, text="暂无画面", fill=MUTED, font=(FONT, 13))

    def key(self, event):
        cmd = {"r": "record", "p": "pause", "s": "stop", "q": "quit",
               "escape": "quit"}.get(event.keysym.lower())
        if cmd:
            self.buttons[cmd].invoke()

    def log(self, text):
        self.history.configure(state="normal")
        self.history.insert("end", f"{datetime.now():%H:%M:%S}    {text}\n")
        self.history.see("end")
        self.history.configure(state="disabled")

    def update_stats(self):
        total = sum(1 for pattern in ("*", "rgbd_*/recording.db3") for path in OUTPUT.glob(pattern)
                    if path.suffix.lower() in (RECORD_SUFFIX, ".bag")
                    and path.is_file() and path.stat().st_size)
        self.stats.configure(text=f"    本次已保存  {self.saved} 段      目录非空录像文件  {total} 个")

    def show_rate(self, *_):
        try:
            seconds = validate_interval(self.interval.get())
            self.rate.configure(text=f"约 {1/seconds:.3g} 组/秒  ·  完整录像保留", fg=MUTED)
        except ValueError:
            self.rate.configure(text="请输入有效间隔，例如 0.5", fg="#ffad75")

    def set_exposure(self, auto):
        if self.busy or self.state != IDLE or not self.bounds:
            return
        try:
            value = None if auto else float(self.exposure_value.get())
        except ValueError:
            self.log("请输入彩色曝光数值。")
            return
        self.camera.commands.put(("exposure", value))

    def refresh(self):
        enabled = self.state == IDLE and not self.busy and self.bounds
        for widget in (self.manual_btn, self.auto_btn, self.exposure_input):
            widget.configure(state="normal" if enabled else "disabled")
        self.entry.configure(state="disabled" if self.busy or self.state in (REC, PAUSE) else "normal")
        allowed = {IDLE: {"record"}, REC: {"pause", "stop"}, PAUSE: {"record", "stop"},
                   OFF: {"connect"}}.get(self.state, set())
        self.buttons["record"].configure(text="继续录制" if self.state == PAUSE else "开始录制")
        for cmd, b in self.buttons.items():
            enabled = not self.closing and (cmd in ("quit", "folder") or
                                             (not self.busy and cmd in allowed))
            b.configure(state="normal" if enabled else "disabled", bg=b.base if enabled else CARD)
        if not self.busy:
            color = {REC: "#ff737e", PAUSE: "#ffce70", OFF: "#ffad75"}.get(self.state, "#57dfbd")
            self.status.configure(text="●  " + self.state, fg=color)

    def request(self, cmd):
        if self.closing or str(self.buttons[cmd]["state"]) == "disabled":
            return
        if cmd == "record" and self.state == IDLE:
            try:
                self.clip_interval = validate_interval(self.interval.get())
            except ValueError as exc:
                self.log(str(exc))
                return
            self.camera.interval = self.clip_interval
            self.log(f"本段每 {self.clip_interval:g} 秒导出一组彩色图和深度图。")
        if cmd == "folder":
            try:
                os.startfile(str(OUTPUT))
                self.log(f"已打开保存目录  {OUTPUT}")
            except OSError:
                self.log(f"无法打开目录，请手动访问 {OUTPUT}")
            return
        self.closing = cmd == "quit"
        self.busy = True
        message = {"record": "正在继续录制" if self.state == PAUSE else "正在启动录制",
                   "pause": "正在暂停", "stop": "正在停止并保存",
                   "connect": "正在重新连接", "quit": "正在关闭采集"}[cmd]
        self.status.configure(text=message + "…", fg="#ffce70")
        self.log(message + "…")
        self.refresh()
        self.camera.commands.put(cmd)

    def export_clip(self, path, interval):
        events = self.camera.events
        try:
            export(path, lambda text: events.put(("log", text)), interval=interval)
        except Exception as exc:
            events.put(("log", f"导出未完成，原录像保留在 {path}。原因：{exc}"))
        finally:
            events.put(("finished",))

    def poll(self):
        while not self.camera.events.empty():
            event = self.camera.events.get()
            if event[0] == "exit":
                self.stopped = True
                if self.pending:
                    self.status.configure(text="正在等待图像导出…")
            elif event[0] == "finished":
                self.pending -= 1
            elif event[0] == "saved":
                self.saved += 1
                self.update_stats()
                self.log(f"已保存第 {self.saved} 段  {event[1]}  ·  收到 {event[2]} 对画面")
                self.pending += 1
                self.log(f"已加入图像导出队列，待完成 {self.pending} 段。")
                self.exports.submit(self.export_clip, event[1], self.clip_interval)
            elif event[0] == "exposure":
                _, self.bounds, auto, current = event
                text = "当前相机不支持调节彩色曝光"
                if self.bounds and current is not None:
                    lo, hi, step = self.bounds
                    if not self.exposure_value.get() and self.root.focus_get() != self.exposure_input:
                        self.exposure_value.set(f"{current:g}")
                    mode = "自动" if auto else "手动"
                    text = f"{mode}读数 {current:g}  ·  范围 {lo:g}～{hi:g}，步长 {step:g}  ·  录制期间锁定操作"
                self.exposure_label.configure(text=text)
                self.refresh()
            elif event[0] == "state":
                self.state = event[1]
                self.busy = self.closing
                self.log(f"{self.state}  ·  {event[2]}")
                if self.state == OFF:
                    self.bounds = None
                    self.exposure_label.configure(text="未连接")
                    self.highlight.configure(text="")
                    self.clear()
                    self.metrics.configure(text="无实时数据，可点击“重新连接”。")
                self.refresh()
            else:
                self.log(event[1])
        if self.stopped and not self.pending:
            self.exports.shutdown(wait=False)
            self.root.destroy()
            return
        if not self.camera.images.empty():
            pictures, z, fps, duration, free, pairs, white = self.camera.images.get()
            if self.state != OFF:
                self.highlight.configure(text=f"预览近纯白占比 {white:.2f}%" +
                                         ("  ·  请检查白色物体是否过曝" if white >= .3 else ""),
                                         fg="#ffad75" if white >= .3 else MUTED)
                for view, data in zip(self.views, pictures):
                    view.picture = tk.PhotoImage(data=data, format="PPM")
                    view.delete("all")
                    view.create_image(0, 0, anchor="nw", image=view.picture)
                dist = f"{z:.3f} 米" if z else "无效"
                self.metrics.configure(text=f"采集速率  {fps:.1f} 帧/秒      中心深度  {dist}      "
                                       f"录制时长  {duration:.1f} 秒      当前段接收  {pairs} 对      "
                                       f"剩余空间  {free:.1f} 吉字节")
        self.root.after(20, self.poll)


if __name__ == "__main__":
    OUTPUT.mkdir(exist_ok=True)
    os.chdir(OUTPUT)
    window = tk.Tk()
    App(window)
    window.mainloop()
