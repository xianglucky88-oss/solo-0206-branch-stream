"""Helpers for building gzip archives byte-by-byte in the archive tests."""

import struct
import zlib

MAGIC = b'\x1f\x8b'


def gzip_member(plain, *, mtime=0, name=None, comment=None, extra=None,
                fhcr=False, xfl=0, os_byte=255):
    """Build one RFC 1952 gzip member from plaintext without using gzip.py."""
    flags = 0
    if name is not None:
        flags |= 8
    if comment is not None:
        flags |= 16
    if extra is not None:
        flags |= 4
    if fhcr:
        flags |= 2
    header = bytearray(MAGIC)
    header += bytes((8, flags))
    header += struct.pack('<IBB', mtime, xfl, os_byte)
    if extra is not None:
        header += struct.pack('<H', len(extra)) + extra
    if name is not None:
        header += name + b'\x00'
    if comment is not None:
        header += comment + b'\x00'
    if fhcr:
        header += struct.pack('<H', zlib.crc32(bytes(header)) & 0xFFFF)
    compressor = zlib.compressobj(6, zlib.DEFLATED, -zlib.MAX_WBITS)
    payload = compressor.compress(plain) + compressor.flush()
    crc = zlib.crc32(plain) & 0xFFFFFFFF
    trailer = struct.pack('<II', crc, len(plain) & 0xFFFFFFFF)
    return bytes(header) + payload + trailer


def with_crc_corrupted(member):
    """Flip one bit inside the trailer's CRC32 field."""
    blob = bytearray(member)
    blob[-8] ^= 0x01
    return bytes(blob)


def with_size_corrupted(member):
    """Flip one bit inside the trailer's ISIZE field."""
    blob = bytearray(member)
    blob[-1] ^= 0x01
    return bytes(blob)


def with_deflate_corrupted(member, header_len=10):
    """Flip a bit in the middle of the DEFLATE payload."""
    blob = bytearray(member)
    target = (header_len + len(member) - 8) // 2
    blob[target] ^= 0xFF
    return bytes(blob)


def cut(member, n):
    """Truncate ``n`` bytes off the end (trailer/deflate truncation)."""
    return member[:len(member) - n]
