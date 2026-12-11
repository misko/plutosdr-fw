import unittest

from iq_span import KEPT, RATE, REFILL, locate


class IntervalTests(unittest.TestCase):
    def setUp(self):
        self.blocks = []
        for i in range(KEPT + 1):
            first = 3000 + i * REFILL
            self.blocks.append(dict(buffer_sequence=i, samples=REFILL, sample_rate_hz=RATE,
                                    stream_id=2, first_sample_sequence=first, end_sample_sequence=first + REFILL))

    def test_leading_and_trailing_padding_across_counter_epoch(self):
        lift = 28 * (1 << 32)
        for shift in (0, 1):
            kept = self.blocks[shift:KEPT + shift]
            pad = self.blocks[0 if shift else KEPT]
            for offset in (0, REFILL // 2, REFILL):
                self.assertEqual(locate(kept, pad, shift, kept[0]["first_sample_sequence"] + lift + offset),
                                 (offset, lift))

    def test_pad_is_checked(self):
        self.blocks[-1]["first_sample_sequence"] += 1
        with self.assertRaisesRegex(ValueError, "Gap"):
            locate(self.blocks[:-1], self.blocks[-1], 0, 3000)

    def test_science_must_fit(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            locate(self.blocks[:-1], self.blocks[-1], 0, 3000 + REFILL + 1)
