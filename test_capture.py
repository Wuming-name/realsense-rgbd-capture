from unittest.mock import MagicMock, patch
import unittest

import numpy as np
import capture


class CaptureTest(unittest.TestCase):
    def test_controls(self):
        color = np.zeros((720, 1280, 3), np.uint8)
        depth = np.full((480, 848), 650, np.uint16)
        pipe = MagicMock()
        dev = pipe.start.return_value.get_device.return_value
        dev.first_depth_sensor.return_value.get_depth_scale.return_value = .001
        frames = pipe.wait_for_frames.return_value
        frames.get_color_frame.return_value.get_data.return_value = color
        frames.get_depth_frame.return_value.get_data.return_value = depth
        with (
            patch.object(capture.rs, "pipeline", return_value=pipe),
            patch.object(capture.cv2, "imshow"),
            patch.object(capture.cv2, "getWindowProperty", return_value=1),
            patch.object(capture.cv2, "waitKey", side_effect=map(ord, "rpprsq")),
            patch.object(capture.shutil, "disk_usage") as usage,
        ):
            usage.return_value.free = 50 * 2**30
            self.assertEqual(capture.stream(), "record")
            self.assertEqual(capture.stream("example.bag"), "preview")
            self.assertEqual(capture.stream(), "quit")
        dev.as_recorder.return_value.pause.assert_called_once()
        dev.as_recorder.return_value.resume.assert_called_once()
        self.assertEqual(pipe.stop.call_count, 3)
        self.assertTrue((depth == 650).all())
        self.assertFalse(color.any())


if __name__ == "__main__":
    unittest.main()

