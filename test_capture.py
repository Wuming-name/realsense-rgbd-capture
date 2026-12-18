import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np

import capture as c
from export_rgbd import Sampler


class CaptureTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        self.enterContext(patch.object(c, "OUTPUT", self.out))
        self.space = self.enterContext(patch.object(c, "free_space", return_value=50))
        self.pipe = MagicMock()
        self.enterContext(patch.object(c.rs, "pipeline", return_value=self.pipe))
        self.cfg = self.enterContext(patch.object(c.rs, "config"))
        self.cfg.return_value.enable_record_to_file.side_effect = self.write
        dev = self.pipe.start.return_value.get_device.return_value
        dev.first_depth_sensor.return_value.get_depth_scale.return_value = .001
        self.recorder = dev.as_recorder.return_value
        frames = MagicMock()
        self.color = np.zeros((720, 1280, 3), np.uint8)
        self.depth = np.full((480, 848), 650, np.uint16)
        frames.get_color_frame.return_value.get_data.return_value = self.color
        frames.get_depth_frame.return_value.get_data.return_value = self.depth

        def read(timeout):
            time.sleep(.02)
            return True, frames

        self.pipe.try_wait_for_frames.side_effect = read

    def write(self, name):
        (self.out / name).write_bytes(b"test")

    def wait(self, condition):
        deadline = time.monotonic() + 5
        while not condition():
            self.root.update()
            time.sleep(.01)
            self.assertLess(time.monotonic(), deadline)

    def test_sdk_recording_suffix(self):
        # 直接调用已安装的 SDK，避免模拟对象掩盖格式不兼容。
        device = c.rs.software_device()
        sensor = device.add_sensor("Depth")
        stream = c.rs.video_stream()
        stream.type = c.rs.stream.depth
        stream.uid, stream.width, stream.height = 1, 64, 48
        stream.bpp, stream.fps, stream.fmt = 2, 30, c.rs.format.z16
        sensor.add_video_stream(stream)
        sensor.add_read_only_option(c.rs.option.depth_units, .001)
        path = self.out / ("probe" + c.RECORD_SUFFIX)
        recorder = c.rs.recorder(str(path), device)
        del recorder
        self.assertTrue(path.stat().st_size)

    def test_exposure_and_settings(self):
        import json
        device = self.pipe.start.return_value.get_device.return_value
        sensor = device.first_color_sensor.return_value
        opt = c.rs.option
        values = {opt.enable_auto_exposure: 1, opt.exposure: 140, opt.gain: 18}
        sensor.supports.side_effect = values.__contains__
        sensor.get_option.side_effect = values.__getitem__
        sensor.set_option.side_effect = values.__setitem__
        sensor.is_option_read_only.return_value = False
        bounds = sensor.get_option_range.return_value
        bounds.min, bounds.max, bounds.step = 1, 300, 1
        camera = c.Camera()
        camera.start()
        camera.handle(("exposure", 90))
        self.assertEqual(values[opt.enable_auto_exposure], 0)
        camera.handle(("exposure", 301))
        self.assertEqual(values[opt.exposure], 90)
        values[opt.enable_auto_exposure] = 1
        camera.handle("record")
        folder = camera.path.parent
        data = json.loads((folder / "settings.json").read_text())
        self.assertEqual(data["color"]["enable_auto_exposure"], 0)
        self.assertEqual(data["color"]["exposure"], 90)
        frames = MagicMock()
        for frame in (frames.get_color_frame(), frames.get_depth_frame()):
            frame.timestamp = 123.25
            frame.supports_frame_metadata.return_value = False
        frames.get_color_frame().get_data.return_value = self.color
        frames.get_depth_frame().get_data.return_value = self.depth
        self.pipe.try_wait_for_frames.side_effect = None
        self.pipe.try_wait_for_frames.return_value = True, frames
        camera.frame()
        camera.handle("stop")
        self.assertEqual(c.settings.load_live(folder)[0][123.25][4], "90")
        camera.handle(("exposure", None))
        self.assertEqual(values[opt.enable_auto_exposure], 1)
        camera.close()

    def test_sampling(self):
        for interval, expected in ((.5, 20), (1, 10), (.25, 40), (2, 5)):
            sampler = Sampler(interval)
            self.assertEqual(sum(sampler.accept(i * 1000 / 30) for i in range(300)), expected)
        for value in ("", "abc", -2, 0, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                Sampler(value)

    def test_buttons(self):
        exporter = self.enterContext(patch.object(c, "export"))
        self.write("old.bag")
        (self.out / "empty.bag").touch()
        self.root = c.tk.Tk()
        self.root.withdraw()
        a = c.App(self.root)
        try:
            self.wait(lambda: a.state == c.IDLE and hasattr(a.views[0], "picture"))
            self.assertIn("0.650 米", a.metrics["text"])
            self.assertIn("1 个", a.stats["text"])
            self.assertEqual(str(a.buttons["pause"]["state"]), "disabled")
            self.assertEqual(a.interval.get(), "0.5")
            a.interval.set("0")
            a.buttons["record"].invoke()
            self.assertFalse(a.busy)
            self.assertEqual(a.state, c.IDLE)
            a.interval.set("1.25")
            for key, state in [("record", c.REC), ("pause", c.PAUSE),
                               ("record", c.REC), ("stop", c.IDLE)]:
                a.buttons[key].invoke()
                self.assertTrue(a.busy)
                self.wait(lambda: not a.busy and a.state == state)
                if state == c.REC:
                    self.wait(lambda: a.camera.pairs > 0)
                if state == c.PAUSE:
                    self.assertEqual(a.buttons["record"]["text"], "继续录制")
                    self.assertEqual(a.saved, 0)
                    self.assertEqual(str(a.entry["state"]), "disabled")
            self.assertIn("已保存第 1 段", a.history.get("1.0", "end"))
            self.assertIn("2 个", a.stats["text"])
            self.assertEqual(len(list(self.out.glob("rgbd_*/recording.db3"))), 1)
            self.wait(lambda: not a.pending)
            exporter.assert_called_once_with(next(self.out.glob("rgbd_*/recording.db3")), unittest.mock.ANY, interval=1.25)
            self.recorder.pause.assert_called_once()
            self.recorder.resume.assert_called_once()
            self.assertFalse(self.color.any())
            self.assertTrue((self.depth == 650).all())
        finally:
            a.buttons["quit"].invoke()
            self.wait(lambda: a.camera.state == c.OFF)
            self.root.destroy()

    def test_low_space_and_empty_clip(self):
        camera = c.Camera()
        camera.start()
        self.space.return_value = 1
        camera.handle("record")
        self.assertEqual(camera.state, c.IDLE)
        self.space.return_value = 50
        camera.handle("record")
        camera.frame()
        camera.path.write_bytes(b"")
        camera.close()
        self.assertFalse(any(e[0] == "saved" for e in camera.events.queue))

    def test_close_saves_paused_clip(self):
        camera = c.Camera()
        camera.start(True)
        camera.frame()
        camera.handle("pause")
        camera.close()
        self.assertEqual(sum(e[0] == "saved" for e in camera.events.queue), 1)


if __name__ == "__main__":
    unittest.main()
