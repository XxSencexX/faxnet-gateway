import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class FaxNetTests(unittest.TestCase):
    def test_create_job_queues_and_persists_payload(self):
        import faxnet
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(faxnet, "ROOT", Path(directory)), patch.object(faxnet, "DB", Path(directory) / "test.sqlite3"), patch.object(faxnet, "deliver"):
                result = faxnet.create_job({"destination": "+1", "filename": "a.txt", "content_base64": base64.b64encode(b"hello").decode()})
                connection = faxnet.db()
                row = connection.execute("SELECT destination, payload, status FROM jobs WHERE id = ?", (result["id"],)).fetchone()
                self.assertEqual(row["destination"], "+1")
                self.assertEqual(row["payload"], b"hello")
                self.assertEqual(row["status"], "queued")
                connection.close()

    def test_invalid_payload_is_rejected(self):
        import faxnet
        with self.assertRaises(ValueError):
            faxnet.create_job({"destination": "+1", "content_base64": "not base64"})


if __name__ == "__main__":
    unittest.main()

