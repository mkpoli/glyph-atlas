import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from answers import stale_publications


class TestStalePublications(unittest.TestCase):
    def test_keeps_latest_n_and_current_pub_and_ignores_non_timestamp_entries(self):
        names = [
            "20261219T000000Z/",
            "20261220T000000Z/",
            "20261221T000000Z/",
            "20261221T120000Z/",
            "20261222T010000Z/",
            "20261222T020000Z/",
            "20261222T030000Z/",
            "not-a-pub/",
            "pointer.json",
        ]
        stale = stale_publications(names, current_pub="20261222T030000Z", keep=3)
        self.assertEqual(
            stale,
            ["20261221T120000Z", "20261221T000000Z", "20261220T000000Z", "20261219T000000Z"],
        )

    def test_never_deletes_older_active_pointer_pub(self):
        names = [
            "20261219T000000Z/",
            "20261220T000000Z/",
            "20261221T000000Z/",
            "20261222T000000Z/",
        ]
        stale = stale_publications(names, current_pub="20261219T000000Z", keep=2)
        self.assertEqual(stale, ["20261220T000000Z"])

    def test_empty_when_within_keep_limit(self):
        names = ["20261222T010000Z/", "20261222T020000Z/"]
        self.assertEqual(stale_publications(names, current_pub="20261222T020000Z", keep=5), [])


if __name__ == "__main__":
    unittest.main()
