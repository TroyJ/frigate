import sys
import unittest
from unittest.mock import MagicMock, patch

# Mock complex imports before importing maintainer
sys.modules["frigate.comms.inter_process"] = MagicMock()
sys.modules["frigate.comms.detections_updater"] = MagicMock()
sys.modules["frigate.comms.recordings_updater"] = MagicMock()
sys.modules["frigate.config.camera.updater"] = MagicMock()

# Now import the class under test
from frigate.config import FrigateConfig  # noqa: E402
from frigate.record.maintainer import RecordingMaintainer  # noqa: E402


class TestMaintainer(unittest.IsolatedAsyncioTestCase):
    async def test_move_files_survives_bad_filename(self):
        config = MagicMock(spec=FrigateConfig)
        config.cameras = {}
        stop_event = MagicMock()

        maintainer = RecordingMaintainer(config, stop_event)

        # We need to mock end_time_cache to avoid key errors if logic proceeds
        maintainer.end_time_cache = {}

        # Mock filesystem
        # One bad file, one good file
        files = ["bad_filename.mp4", "camera@20210101000000+0000.mp4"]

        with patch("os.listdir", return_value=files):
            with patch("os.path.isfile", return_value=True):
                with patch(
                    "frigate.record.maintainer.psutil.process_iter", return_value=[]
                ):
                    with patch("frigate.record.maintainer.logger.warning") as warn:
                        # Mock validate_and_move_segment to avoid further logic
                        maintainer.validate_and_move_segment = MagicMock()

                        try:
                            await maintainer.move_files()
                        except ValueError as e:
                            if "not enough values to unpack" in str(e):
                                self.fail("move_files() crashed on bad filename!")
                            raise e
                        except Exception:
                            # Ignore other errors (like DB connection) as we only care about the unpack crash
                            pass

                        # The bad filename is encountered in multiple loops, but should only warn once.
                        matching = [
                            c
                            for c in warn.call_args_list
                            if c.args
                            and isinstance(c.args[0], str)
                            and "Skipping unexpected files in cache" in c.args[0]
                        ]
                        self.assertEqual(
                            1,
                            len(matching),
                            f"Expected a single warning for unexpected files, got {len(matching)}",
                        )

    async def test_move_segment_forgets_the_segment_once_moved(self):
        """A segment moved out of the cache must leave end_time_cache.

        Upstream kept the entry for ever on the success path: one entry per
        kept segment, an unbounded dict in the recording process."""
        import datetime

        from frigate.config import RetainModeEnum
        from frigate.record.maintainer import SegmentInfo

        config = MagicMock(spec=FrigateConfig)
        config.cameras = {}
        config.ffmpeg = MagicMock()
        config.ffmpeg.ffmpeg_path = "/usr/bin/true"
        maintainer = RecordingMaintainer(config, MagicMock())

        start = datetime.datetime(2026, 11, 28, 15, 0, 0, tzinfo=datetime.timezone.utc)
        end = start + datetime.timedelta(seconds=10)
        cache_path = "/tmp/cache/front@20261128150000+0000.mp4"
        maintainer.end_time_cache = {cache_path: (end, 10.0)}
        maintainer.segment_stats = MagicMock(return_value=SegmentInfo(1, 1, 1, 0))

        class _Copied:
            returncode = 0

            async def wait(self):
                return 0

        async def _fake_exec(*args, **kwargs):
            return _Copied()

        # the hour's folder exists, the destination file does not
        exists = lambda path: not str(path).endswith(".mp4")  # noqa: E731

        with (
            patch("frigate.record.maintainer.os.path.exists", side_effect=exists),
            patch(
                "frigate.record.maintainer.asyncio.create_subprocess_exec",
                side_effect=_fake_exec,
            ),
            patch("frigate.record.maintainer.os.path.getsize", return_value=1048576),
            patch("frigate.record.maintainer.os.remove") as removed,
        ):
            row = await maintainer.move_segment(
                "front", start, end, 10.0, cache_path, RetainModeEnum.all
            )

        self.assertIsNotNone(row, "the segment should have been kept")
        removed.assert_called_once_with(cache_path)
        self.assertNotIn(
            cache_path,
            maintainer.end_time_cache,
            "a moved segment left its entry in end_time_cache",
        )


if __name__ == "__main__":
    unittest.main()
