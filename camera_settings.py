"""RealSense 参数快照及逐帧读数。不支持的字段留空。"""
import csv
import json
import math


import pyrealsense2 as rs

OPTIONS = ("enable_auto_exposure exposure gain enable_auto_white_balance white_balance "
           "brightness contrast saturation sharpness gamma hue backlight_compensation "
           "power_line_frequency auto_exposure_priority emitter_enabled laser_power "
           "visual_preset depth_units").split()
FIELDS = ("actual_exposure", "gain_level", "white_balance", "auto_exposure")


def read(sensor, name):
    try:
        opt = getattr(rs.option, name)
        if sensor.supports(opt):
            value = sensor.get_option(opt)
            if isinstance(value, (float, int)) and math.isfinite(value):
                return value
    except (AttributeError, RuntimeError, ValueError):
        pass


def limits(sensor):
    try:
        if read(sensor, "exposure") is not None and read(sensor, "enable_auto_exposure") is not None:
            r = sensor.get_option_range(rs.option.exposure)
            if not sensor.is_option_read_only(rs.option.exposure):
                return r.min, r.max, r.step or 1
    except (AttributeError, RuntimeError, ValueError):
        pass


def configure(sensor, value):
    lo, hi, step = limits(sensor) or (0, -1, 1)
    if hi < lo:
        raise ValueError("当前相机不支持调节彩色曝光")
    if value is not None:
        if not lo <= value <= hi:
            raise ValueError(f"曝光范围为 {lo:g}～{hi:g}")
        value = lo + round((value - lo) / step) * step
    previous = read(sensor, "enable_auto_exposure")
    try:
        sensor.set_option(rs.option.enable_auto_exposure, int(value is None))
        if value is not None:
            sensor.set_option(rs.option.exposure, value)
        if read(sensor, "enable_auto_exposure") != int(value is None):
            raise ValueError("曝光模式未生效")
        actual = read(sensor, "exposure")
        if value is not None and (actual is None or abs(actual - value) > step / 2):
            raise ValueError("无法确认手动曝光值")
        return None if value is None else actual
    except Exception:
        if previous is not None:
            sensor.set_option(rs.option.enable_auto_exposure, previous)
        raise


def metadata(frame):
    values = []
    for name in FIELDS:
        key = getattr(rs.frame_metadata_value, name)
        try:
            val = frame.get_frame_metadata(key) if frame.supports_frame_metadata(key) else None
            values.append(val if isinstance(val, int) else None)
        except RuntimeError:
            values.append(None)
    return values


def snapshot(folder, device, sensors, interval):
    info = {}
    for name in ("name", "serial_number", "firmware_version"):
        k = getattr(rs.camera_info, name)
        try:
            if device.supports(k):
                info[name] = str(device.get_info(k))
        except RuntimeError:
            pass
    data = dict(device=info, interval_seconds=interval, exposure_range=limits(sensors[0]))
    for name, sensor in zip(("color", "depth"), sensors):
        data[name] = {k: v for k in OPTIONS if (v := read(sensor, k)) is not None}
    (folder / "settings.json").write_text(json.dumps(data, indent=2), encoding="utf-8")


STREAMS = ("color", "depth")
HEADER = [s + "_ms" for s in STREAMS] + [s + "_" + k for s in STREAMS for k in FIELDS]


DYNAMIC = ("exposure", "gain", "white_balance")
READBACK = [s + "_sensor_" + k for s in STREAMS for k in DYNAMIC]


def load_live(base):
    path = base / "exposure.csv"
    values = [{}, {}]
    if path.exists():
        with path.open(encoding="utf-8", newline="") as f:
            for row in csv.reader(f):
                if len(row) != len(HEADER + READBACK) or row == HEADER + READBACK:
                    continue
                for i in range(2):
                    values[i][round(float(row[i]), 3)] = row[2+4*i:6+4*i] + row[10+3*i:13+3*i]
    return values
