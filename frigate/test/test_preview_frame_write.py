"""Writing a preview frame must not keep its path string alive.

OpenCV 4.11's cv2.imwrite keeps a reference to the filename it is given, so a recorder that
wrote each frame with it leaked one path string per frame (about 8 MB a day on two cameras).
"""

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np

from frigate.config import RecordQualityEnum
from frigate.output import preview
from frigate.util.image import get_yuv_crop


class TestPreviewFrameWrite(unittest.TestCase):
    def setUp(self) -> None:
        width, height = 640, 360
        frame_shape_yuv = (height * 3 // 2, width)
        y, u1, u2, v1, v2 = get_yuv_crop(frame_shape_yuv, (0, 0, width, height))
        self.recorder = preview.PreviewRecorder.__new__(preview.PreviewRecorder)
        self.recorder.config = SimpleNamespace(
            name="back",
            record=SimpleNamespace(
                preview=SimpleNamespace(quality=RecordQualityEnum.medium)
            ),
        )
        self.recorder.out_height = 180
        self.recorder.out_width = 320
        self.recorder.channel_dims = {"y": y, "u1": u1, "u2": u2, "v1": v1, "v2": v2}
        self.frame = np.full(frame_shape_yuv, 128, np.uint8)
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_the_path_is_not_kept(self) -> None:
        # a fresh string object, made at run time so it is not shared with anything else
        path = os.path.join(self.tmp.name, "preview_back-" + str(1795201451.5) + ".webp")

        with patch.object(preview, "get_cache_image_name", return_value=path) as name:
            # the mock holds its own references to the path; count from after the first call
            self.recorder.write_frame_to_cache(1795201451.5, self.frame)
            before = sys.getrefcount(path)
            for _ in range(3):
                self.recorder.write_frame_to_cache(1795201451.5, self.frame)
            after = sys.getrefcount(path)

        self.assertEqual(name.call_count, 4)
        self.assertEqual(after, before, "each write kept a reference to its path")

    def test_the_frame_is_written(self) -> None:
        path = os.path.join(self.tmp.name, "preview_back-1795201451.5.webp")

        with patch.object(preview, "get_cache_image_name", return_value=path):
            self.recorder.write_frame_to_cache(1795201451.5, self.frame)

        with open(path, "rb") as f:
            data = f.read()

        self.assertEqual(data[:4], b"RIFF")
        self.assertEqual(data[8:12], b"WEBP")
        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        self.assertEqual(image.shape, (180, 320, 3))


if __name__ == "__main__":
    unittest.main()
