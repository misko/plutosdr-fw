import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.v068.qualify import unique_cabled_blocks


class CabledEvidenceTests(unittest.TestCase):
    def test_repeated_dma_content_is_rejected_per_receiver(self):
        noise = np.random.default_rng(17).integers(-64, 64, (1_000_000, 4), dtype=np.int16)
        self.assertEqual(unique_cabled_blocks(noise), 100)
        for lane in (0, 2):
            with self.subTest(lane=lane):
                copied = noise.copy()
                copied[200_000:400_000, lane:lane+2] = copied[:200_000, lane:lane+2]
                with self.assertRaisesRegex(ValueError, "identical"):
                    unique_cabled_blocks(copied)
