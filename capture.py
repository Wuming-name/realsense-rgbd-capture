"""Intel RealSense RGB-D recorder. Run from VS Code with Ctrl+Shift+B."""
import os
import shutil
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import pyrealsense2 as rs

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "image"
WINDOW = "RealSense RGB-D"
MIN_GIB = 5


def preview(color, depth, scale, status, fps, seconds, free):
    # Only the display copies are resized and annotated.
    h, w = depth.shape
    z = depth[h // 2, w // 2] * scale
    distance = f"{z:.3f} m" if z else "N/A"
    heat = cv2.applyColorMap(cv2.convertScaleAbs(depth, alpha=255 * scale / 2),
                             cv2.COLORMAP_TURBO)
    heat[depth == 0] = 0
    panes = []
    for frame in (color, heat):
        height = round(576 * frame.shape[0] / frame.shape[1])
        panes.append(cv2.resize(frame, (576, height)))
    height = max(p.shape[0] for p in panes)
    screen = np.full((height + 92, 1152, 3), (30, 24, 20), np.uint8)
    for x, pane in zip((0, 576), panes):
        screen[44:44 + len(pane), x:x + 576] = pane
    cv2.drawMarker(screen, (864, 44 + len(panes[1]) // 2), (255, 255, 255),
                   cv2.MARKER_CROSS, 18, 1)
    def label(text, x, y, ink=(240, 240, 240)):
        cv2.putText(screen, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX,
                    0.57, ink, 1, cv2.LINE_AA)
    label(status, 14, 28, (70, 80, 255) if status == "REC" else (110, 230, 240))
    label(f"{seconds:.1f}s   RGB {color.shape[1]}x{len(color)}   {fps:.1f} FPS", 140, 28)
    label(f"Depth {w}x{h}   Center Z {distance}   Free {free:.1f} GiB", 590, 28)
    label("R  Record / Resume       P  Pause       S  Finish clip       Q  Quit", 16, height + 74)
    return screen


def stream(filename=None):
    pipe = rs.pipeline()
    cfg = rs.config()
    cfg.enable_stream(rs.stream.color, 1280, 720, rs.format.bgr8, 30)
    cfg.enable_stream(rs.stream.depth, 848, 480, rs.format.z16, 30)
    if filename:
        cfg.enable_record_to_file(filename)
    profile = pipe.start(cfg)
    try:
        device = profile.get_device()
        print(device.get_info(rs.camera_info.name), filename or "Preview", flush=True)
        scale = device.first_depth_sensor().get_depth_scale()
        recorder = device.as_recorder() if filename else None
        state = "REC" if filename else "PREVIEW"
        tick = started = time.monotonic()
        elapsed = fps = count = 0
        free = shutil.disk_usage(OUTPUT).free / 2**30
        while True:
            frames = pipe.wait_for_frames(5000)
            rgb, depth = frames.get_color_frame(), frames.get_depth_frame()
            if not rgb or not depth:
                continue
            now = time.monotonic()
            count += 1
            if now - tick >= 0.5:
                fps = count / (now - tick)
                tick, count = now, 0
                free = shutil.disk_usage(OUTPUT).free / 2**30
            if free < MIN_GIB:
                if filename:
                    print("Low disk space. Closing clip.")
                    return "preview"
                state = "LOW DISK"
            elif not filename:
                state = "PREVIEW"
            duration = elapsed + (now - started if state == "REC" else 0)
            screen = preview(np.asanyarray(rgb.get_data()), np.asanyarray(depth.get_data()),
                             scale, state, fps, duration, free)
            cv2.imshow(WINDOW, screen)
            key = cv2.waitKey(1) & 255
            if key in (27, 81, 113) or cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
                return "quit"
            if key in (82, 114):
                if state == "PREVIEW":
                    return "record"
                if state == "PAUSED":
                    recorder.resume()
                    started = time.monotonic()
                    state = "REC"
            if key in (80, 112) and state == "REC":
                recorder.pause()
                elapsed += time.monotonic() - started
                state = "PAUSED"
            if key in (83, 115) and filename:
                return "preview"
    finally:
        pipe.stop()


def main():
    OUTPUT.mkdir(exist_ok=True)
    # Pass only ASCII relative paths to the SDK on Windows.
    os.chdir(OUTPUT)
    action = "preview"
    try:
        while action != "quit":
            name = datetime.now().strftime("rgbd_%Y%m%d_%H%M%S_%f.bag") if action == "record" else None
            action = stream(name)
            if name:
                print("Closed", OUTPUT / name, Path(name).stat().st_size, "bytes")
    finally:
        cv2.destroyAllWindows()


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, cv2.error) as error:
        raise SystemExit(f"采集失败，请检查 USB 3 连接、相机占用及磁盘空间。\n{error}")
