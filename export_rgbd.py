"""从 RealSense 录像导出一对一的彩色、原始深度和对齐深度图。"""
import csv
import camera_settings as settings
import json
import os
import shutil
import argparse
import math
from pathlib import Path

import cv2
import numpy as np
import pyrealsense2 as rs


def intrinsics(frame):
    p = frame.profile.as_video_stream_profile().get_intrinsics()
    return dict(width=p.width, height=p.height, fx=p.fx, fy=p.fy, cx=p.ppx, cy=p.ppy,
                distortion=str(p.model), coeffs=list(p.coeffs))


DEFAULT_INTERVAL = 0.5


def validate_interval(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError("抽帧间隔请输入数字，例如 0.5") from None
    if not math.isfinite(value) or not 1 / 30 <= value <= 86400:
        raise ValueError("抽帧间隔应在 1/30 秒至 86400 秒之间")
    return value


class Sampler:
    """按彩色时间戳取样，固定时间网格避免逐帧累积误差。"""
    def __init__(self, interval):
        self.step = validate_interval(interval) * 1000
        self.target = None
        self.last = None

    def accept(self, timestamp):
        if self.last is None or timestamp < self.last or timestamp - self.last > 250:
            # 每个连续片段尽量避开启动时最暗的几帧。
            self.target = timestamp + min(250, self.step / 2)
        self.last = timestamp
        if timestamp + 500 / 30 < self.target:
            return False
        self.target += (1 + math.floor((timestamp + 500 / 30 - self.target) / self.step)) * self.step
        return True


def export(path, report=print, interval=DEFAULT_INTERVAL, *, separate=False):
    interval = validate_interval(interval)
    sampler = Sampler(interval)
    path = Path(path).resolve()
    base = path.parent if path.name == "recording.db3" else path.with_suffix("")
    folder = base / (f"samples_{interval*1000:g}ms" if separate else "frames")
    if folder.exists():
        raise FileExistsError(f"已有导出结果，未覆盖 {folder}")
    tmp = folder.with_suffix(folder.suffix + ".partial")
    tmp.mkdir(parents=True)
    for name in ("color", "depth_raw", "depth_aligned"):
        (tmp / name).mkdir()
    pipe = rs.pipeline(rs.context())
    cfg = rs.config()
    cfg.enable_device_from_file(os.path.relpath(path), False)
    cfg.enable_stream(rs.stream.color, 1280, 720, rs.format.bgr8, 30)
    cfg.enable_stream(rs.stream.depth, 848, 480, rs.format.z16, 30)
    profile = pipe.start(cfg)
    count = 0
    prev_c = prev_d = None
    try:
        playback = profile.get_device().as_playback()
        playback.set_real_time(False)
        align = rs.align(rs.stream.color)
        live = settings.load_live(base)
        with (tmp / "pairs.csv").open("w", newline="", encoding="utf-8") as file, \
                (tmp / "exposure.csv").open("w", newline="", encoding="utf-8") as readings:
            exposure = csv.writer(readings)
            exposure.writerow(["file"] + settings.HEADER + settings.READBACK)
            writer = csv.writer(file)
            writer.writerow(["file", "color_frame", "depth_frame", "color_ms", "depth_ms", "abs_delta_ms"])
            while True:
                ok, frames = pipe.try_wait_for_frames(1500)
                if not ok:
                    if playback.current_status() == rs.playback_status.stopped:
                        break
                    raise TimeoutError("录像回放超时")
                c, d = frames.get_color_frame(), frames.get_depth_frame()
                if not c or not d:
                    continue
                if c.get_frame_timestamp_domain() != d.get_frame_timestamp_domain():
                    raise ValueError("时间戳不在同一时钟域，无法确认配对")
                delta = abs(c.timestamp - d.timestamp)
                if delta > 500 / 30 or c.timestamp == prev_c or d.timestamp == prev_d:
                    continue
                prev_c, prev_d = c.timestamp, d.timestamp
                if not sampler.accept(c.timestamp):
                    continue
                if count % 30 == 0 and shutil.disk_usage(tmp).free < 5 * 2**30:
                    raise OSError("磁盘剩余不足 5 吉字节，停止导出")
                if not count:
                    ext = d.profile.get_extrinsics_to(c.profile)
                    meta = dict(interval_seconds=interval, depth_unit_m=d.get_units(), color=intrinsics(c), depth=intrinsics(d),
                                depth_to_color_rotation_column_major=list(ext.rotation),
                                depth_to_color_translation_m=list(ext.translation),
                                timestamp_domain=str(c.get_frame_timestamp_domain()))
                    config = base / "settings.json"
                    if config.exists():
                        meta["capture_settings"] = json.loads(config.read_text(encoding="utf-8"))
                    for key, frame in (("color", c), ("depth", d)):
                        meta[key].update(fps=frame.profile.fps(), format=str(frame.profile.format()))
                    (tmp / "camera.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
                name = f"{count+1:06}.png"
                aligned = align.process(frames).get_depth_frame()
                for sub, frame in (("color", c), ("depth_raw", d), ("depth_aligned", aligned)):
                    pixels = np.asanyarray(frame.get_data())
                    if sub != "color" and pixels.dtype != np.uint16:
                        raise ValueError("深度图不是 16 位")
                    data = cv2.imencode(".png", pixels, [cv2.IMWRITE_PNG_COMPRESSION, 1])[1]
                    (tmp / sub / name).write_bytes(data.tobytes())
                writer.writerow([name, c.frame_number, d.frame_number, c.timestamp, d.timestamp, delta])
                row = [name, c.timestamp, d.timestamp]
                sensor_values = []
                for table, frame in zip(live, (c, d)):
                    saved = table.get(round(frame.timestamp, 3), [None] * 7)
                    row.extend(v if v is not None else old
                               for v, old in zip(settings.metadata(frame), saved[:4]))
                    sensor_values.extend(saved[4:])
                exposure.writerow(row + sensor_values)
                count += 1
                if count % 100 == 0:
                    report(f"正在导出 {base.name}，已配对 {count} 组")
    finally:
        pipe.stop()
    if not count:
        raise ValueError("未找到符合时间差要求的画面对")
    tmp.rename(folder)
    report(f"已导出 {count} 组图像，位置 {folder}")
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="按秒间隔导出配对图像")
    parser.add_argument("source", type=Path)
    parser.add_argument("--interval", type=validate_interval, default=DEFAULT_INTERVAL)
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    os.chdir(source.parent)
    export(source, interval=args.interval, separate=True)
