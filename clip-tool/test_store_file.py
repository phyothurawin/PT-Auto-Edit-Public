import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from shot_index import store_file


class StoreFileTests(unittest.TestCase):
    def test_replace_waits_for_an_open_reader(self):
        # Windows rejects the atomic replace while another process (the setup
        # status poll) has the file open without delete sharing.
        with TemporaryDirectory() as folder:
            path = Path(folder) / "stage.json"
            store_file(path, b"old")
            reader = open(path, "rb")
            timer = threading.Timer(.2, reader.close)
            timer.start()
            try:
                store_file(path, b"new")
            finally:
                timer.cancel()
                reader.close()
            self.assertEqual(path.read_bytes(), b"new")


if __name__ == "__main__":
    unittest.main()
