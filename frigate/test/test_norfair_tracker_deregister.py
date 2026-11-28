"""A tracked object that leaves must leave none of its state in the tracker."""

import unittest
from unittest.mock import MagicMock

import numpy as np

from frigate.config import FrigateConfig
from frigate.track.norfair_tracker import NorfairTracker


class TestDeregisterForgetsTheObject(unittest.TestCase):
    def setUp(self) -> None:
        config = FrigateConfig(
            mqtt={"host": "mqtt"},
            cameras={
                "back": {
                    "ffmpeg": {
                        "inputs": [
                            {"path": "rtsp://10.0.0.1:554/video", "roles": ["detect"]}
                        ]
                    },
                    "detect": {"height": 1080, "width": 1920, "fps": 5},
                }
            },
        )
        self.tracker = NorfairTracker(config.cameras["back"], MagicMock())

    def register_one(self, track_id: str) -> str:
        obj = {
            "label": "person",
            "frame_time": 1795201451.5,
            "box": (100, 100, 200, 300),
            "score": 0.8,
        }
        self.tracker.register(track_id, obj)
        id = obj["id"]
        classifier = self.tracker.stationary_classifier
        classifier.anchor_crops[id] = np.zeros((96, 96))
        classifier.anchor_boxes[id] = (100, 100, 200, 300)
        classifier.changed_counts[id] = 0
        classifier.shift_histories[id] = []
        return id

    def test_deregister_leaves_no_entry_for_the_object(self):
        id = self.register_one("7")
        self.assertIn(id, self.tracker.positions)
        self.assertIn(id, self.tracker.stationary_box_history)

        self.tracker.deregister(id, "7")

        classifier = self.tracker.stationary_classifier
        for name, per_object in {
            "tracked_objects": self.tracker.tracked_objects,
            "disappeared": self.tracker.disappeared,
            "track_id_map": self.tracker.track_id_map,
            "positions": self.tracker.positions,
            "stationary_box_history": self.tracker.stationary_box_history,
            "anchor_crops": classifier.anchor_crops,
            "anchor_boxes": classifier.anchor_boxes,
            "changed_counts": classifier.changed_counts,
            "shift_histories": classifier.shift_histories,
        }.items():
            with self.subTest(dict=name):
                self.assertNotIn(id, per_object)
                self.assertNotIn("7", per_object)

    def test_many_objects_in_and_out_leave_the_dicts_empty(self):
        for n in range(200):
            id = self.register_one(str(n))
            self.tracker.deregister(id, str(n))

        self.assertEqual({}, self.tracker.positions)
        self.assertEqual({}, self.tracker.stationary_box_history)
        self.assertEqual({}, self.tracker.stationary_classifier.shift_histories)


if __name__ == "__main__":
    unittest.main()
