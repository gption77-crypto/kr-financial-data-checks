from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from kr_financial_data_checks.integrity import (
    IntegrityError, read_verified_file, strict_json_object, verify_sha256,
)


class IntegrityTests(unittest.TestCase):
    def test_digest_and_case_insensitive_expected_hex(self):
        data = b"Synthetic report"
        expected = sha256(data).hexdigest()
        self.assertEqual(verify_sha256(data, expected.upper()), expected)

    def test_digest_mismatch_and_malformed_digest(self):
        with self.assertRaisesRegex(IntegrityError, "mismatch"):
            verify_sha256(b"changed", "0" * 64)
        with self.assertRaisesRegex(IntegrityError, "hexadecimal"):
            verify_sha256(b"changed", "not-a-digest")

    def test_bounded_read_and_basename(self):
        with TemporaryDirectory() as directory:
            item = Path(directory).resolve() / "example.txt"
            item.write_bytes(b"data")
            self.assertEqual(read_verified_file(item, max_bytes=4).name, item.name)
            self.assertEqual(read_verified_file(item).body, b"data")
            with self.assertRaisesRegex(IntegrityError, "size"):
                read_verified_file(item, max_bytes=3)
            with self.assertRaises(IntegrityError):
                read_verified_file(item.parent)

    def test_symlink_is_rejected_including_parent(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            target = root / "target"
            target.mkdir()
            (target / "data").write_bytes(b"sample")
            link = root / "link"
            file_link = root / "file_link"
            try:
                link.symlink_to(target, target_is_directory=True)
                file_link.symlink_to(target / "data")
            except (OSError, NotImplementedError):
                self.skipTest("symbolic links are unavailable on this runner")
            for path in (link / "data", file_link):
                with self.subTest(path=path.name), self.assertRaisesRegex(IntegrityError, "symbolic"):
                    read_verified_file(path)

    def test_json_object_accepts_bom_and_nested_values(self):
        self.assertEqual(strict_json_object(b'\xef\xbb\xbf{"total":1.25,"obj":{"count":2}}'),
                         {"total": 1.25, "obj": {"count": 2}})

    def test_json_rejects_nonfinite_duplicate_and_nonobject(self):
        for data in (b'{"amount":NaN}', b'{"amount":1e400}', b'{"a":{"x":1,"x":2}}', b'[]', b'\xfe'):
            with self.subTest(data=data), self.assertRaises(IntegrityError):
                strict_json_object(data)
