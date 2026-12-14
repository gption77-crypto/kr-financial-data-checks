"""Bounded local reads and strict, offline integrity checks."""

from dataclasses import dataclass
from hashlib import sha256
from hmac import compare_digest
import json
import math
import os
from pathlib import Path
import re
from stat import S_ISREG
from typing import Any

MAX_FILE_BYTES = 8 * 1024 * 1024
_SHA256 = re.compile(r"[0-9a-fA-F]{64}")


class IntegrityError(ValueError):
    """A file could not be read or verified under this package's contract."""


@dataclass(frozen=True, slots=True)
class VerifiedFile:
    """A bounded byte snapshot, its SHA-256 and a basename."""

    name: str
    body: bytes
    sha256: str


def verify_sha256(body: bytes, expected: str | None = None) -> str:
    """Compute the digest and optionally compare it with a caller-supplied digest."""
    actual = sha256(body).hexdigest()
    if expected is not None:
        if not isinstance(expected, str) or not _SHA256.fullmatch(expected):
            raise IntegrityError("expected SHA-256 must contain 64 hexadecimal digits")
        if not compare_digest(actual, expected.lower()):
            raise IntegrityError("SHA-256 mismatch")
    return actual


def read_verified_file(
    path: str | Path,
    *,
    expected_sha256: str | None = None,
    max_bytes: int = MAX_FILE_BYTES,
) -> VerifiedFile:
    """Read a regular file within a byte limit and optionally verify its SHA-256."""
    if type(max_bytes) is not int or not 1 <= max_bytes <= MAX_FILE_BYTES:
        raise IntegrityError("max_bytes must be between 1 and the package file limit")
    file = Path(path).absolute()
    try:
        if any(part.is_symlink() for part in (file, *file.parents)):
            raise IntegrityError("symbolic links are outside the file contract")

        def open_regular(name: str, flags: int) -> int:
            return os.open(name, flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))

        if not file.is_file():
            raise IntegrityError("input must be a regular file")
        with open(file, "rb", opener=open_regular) as stream:
            info = os.fstat(stream.fileno())
            if not S_ISREG(info.st_mode) or not 1 <= info.st_size <= max_bytes:
                raise IntegrityError("file size or type is outside the input contract")
            body = stream.read(max_bytes + 1)
            final = os.fstat(stream.fileno())
            if (len(body) != info.st_size or len(body) > max_bytes
                    or (final.st_size, final.st_mtime_ns, final.st_ctime_ns)
                    != (info.st_size, info.st_mtime_ns, info.st_ctime_ns)):
                raise IntegrityError("file changed while reading")
    except OSError:
        raise IntegrityError("cannot read the local file") from None
    return VerifiedFile(file.name, body, verify_sha256(body, expected_sha256))


def strict_json_object(body: bytes) -> dict[str, Any]:
    """Decode a bounded UTF-8 JSON object with unique keys and finite numbers."""
    if not isinstance(body, bytes) or not 1 <= len(body) <= MAX_FILE_BYTES:
        raise IntegrityError("JSON byte size is outside the input contract")

    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result = {}
        for key, value in pairs:
            if key in result:
                raise IntegrityError("duplicate JSON key")
            result[key] = value
        return result

    def unexpected_constant(_: str) -> Any:
        raise IntegrityError("non-finite JSON number")

    def finite_float(text: str) -> float:
        number = float(text)
        if not math.isfinite(number):
            raise IntegrityError("non-finite JSON number")
        return number

    try:
        result = json.loads(body.decode("utf-8-sig"), object_pairs_hook=unique_object,
                            parse_constant=unexpected_constant, parse_float=finite_float)
    except IntegrityError:
        raise
    except (ValueError, RecursionError, OverflowError):
        raise IntegrityError("invalid JSON object") from None
    if not isinstance(result, dict):
        raise IntegrityError("expected a JSON object")
    return result
