import unittest

from src.image.stability import hashes_similar


class HashSimilarityTest(unittest.TestCase):
    def test_threshold_is_inclusive(self):
        self.assertTrue(hashes_similar(0b0000, 0b0011, threshold=2))
        self.assertFalse(hashes_similar(0b0000, 0b0011, threshold=1))
        self.assertTrue(hashes_similar(0b0000, 0b0001))


if __name__ == "__main__":
    unittest.main()
