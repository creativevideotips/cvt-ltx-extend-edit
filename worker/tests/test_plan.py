# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, You can obtain one at
# https://mozilla.org/MPL/2.0/.
"""Tests that need no model: python3 -m unittest discover -s worker/tests (numpy needed for the picture tests)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from ltxee import plan  # noqa: E402

try:
    import numpy as np

    from ltxee import frames
except ImportError:  # the plan tests still run with plain python3
    np = None


class PlanTests(unittest.TestCase):
    def test_context_is_one_plus_whole_latents(self):
        self.assertEqual(plan.context_frames(24, 1000), 25)
        self.assertEqual(plan.context_frames(23.976, 1000), 25)
        self.assertEqual(plan.context_frames(25, 1000), 25)
        self.assertEqual(plan.context_frames(29.97, 1000), 33)
        self.assertEqual(plan.context_frames(60, 1000), 65)
        self.assertEqual(plan.context_frames(24, 20), 17)  # a short clip gives what it has
        self.assertEqual(plan.context_frames(24, 5), 1)

    def test_new_frames(self):
        self.assertEqual(plan.new_frames(1.0, 24), 24)
        self.assertEqual(plan.new_frames(5.0, 24), 48)  # at most 2 seconds
        self.assertEqual(plan.new_frames(0.0, 24), 1)
        self.assertEqual(plan.generated_frames(24), 24)
        self.assertEqual(plan.generated_frames(30), 32)
        self.assertEqual(plan.generated_frames(1), 8)

    def test_fit(self):
        # UHD at half size, 24 fps, 2 seconds fits; at full size it never does
        self.assertEqual(plan.fit_context(3840, 2160, 25, 48, plan.HALF), 25)
        self.assertEqual(plan.fit_context(3840, 2160, 25, 48, plan.FULL), 0)
        # HD at full size, 1 second
        self.assertEqual(plan.fit_context(1920, 1080, 25, 24, plan.FULL), 25)
        # 60 fps UHD half, 2 seconds: the context is cut to fit, or there is no room at all
        self.assertEqual(plan.fit_context(3840, 2160, 65, 120, plan.HALF), 0)
        self.assertGreaterEqual(plan.fit_context(3840, 2160, 65, 64, plan.HALF), plan.MIN_CONTEXT)

    def test_names(self):
        self.assertEqual(plan.take_name("B002C009 261202-R33K", plan.TAIL, 1), "B002C009_261202_R33K_LTXext_tail_v001")
        names = ["A001_LTXext_tail_v001", "A001_LTXext_tail_v003", "A001_LTXext_head_v007", "B001_LTXext_tail_v009"]
        self.assertEqual(plan.next_version(names, "A001", plan.TAIL), 4)
        self.assertEqual(plan.next_version(names, "A001", plan.HEAD), 8)
        self.assertEqual(plan.next_version([], "A001", plan.TAIL), 1)
        self.assertEqual(plan.frame_digits(86400), 5)
        self.assertEqual(plan.frame_digits(120), 4)


@unittest.skipIf(np is None, "numpy is not available")
class PictureTests(unittest.TestCase):
    def test_round_trip_sizes(self):
        real = np.random.rand(25, 1081, 1919, 3).astype(np.float32)
        model_in, box = frames.for_model(real, 24, plan.HALF)
        self.assertEqual(model_in.shape, (49, 544, 960, 3))
        self.assertTrue(np.array_equal(model_in[25], model_in[24]))  # held last frame
        new = frames.from_model(model_in, 25, 20, box, 1081, 1919)
        self.assertEqual(new.shape, (20, 1081, 1919, 3))

    def test_full_size_crop_is_exact(self):
        real = np.random.rand(9, 100, 70, 3).astype(np.float32)
        model_in, box = frames.for_model(real, 8, plan.FULL)
        self.assertEqual(model_in.shape, (17, 128, 96, 3))
        out = model_in.copy()
        new = frames.from_model(out, 0, 9, box, 100, 70)
        self.assertTrue(np.allclose(new, real))

    def test_exr_round_trip(self):
        try:
            import OpenEXR  # noqa: F401
        except ImportError:
            self.skipTest("OpenEXR is not available")
        import tempfile

        rgb = np.random.rand(8, 12, 3).astype(np.float32)
        with tempfile.TemporaryDirectory() as d:
            path = frames.frame_path(d, "A001_LTXext_tail_v001", 86424, 86447)
            self.assertTrue(path.endswith("A001_LTXext_tail_v001.86424.exr"))
            frames.write_exr(path, rgb, {"LTXExtendEdit": "tail"})
            back = frames.read_exr(path)
            self.assertTrue(np.allclose(back, rgb, atol=1e-3))
            self.assertEqual(os.listdir(d), [os.path.basename(path)])


if __name__ == "__main__":
    unittest.main()
