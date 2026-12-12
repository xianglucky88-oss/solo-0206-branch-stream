"""Read a delivered tree's raw bytes back from a local copy of the archive.

A :class:`Locator` is self-describing and JSON-serialisable.  It lists the gzip
members that contributed to one tree, each with the member's full compressed
byte interval and the decompressed slice needed from that member.  Readback
therefore touches only the listed members: the rest of the archive is never
decompressed, and nothing is held in memory beyond one block at a time.
"""

import json
import zlib
from dataclasses import dataclass

from .errors import ArchiveError


@dataclass(frozen=True, slots=True)
class Segment:
    """One member's contribution to a tree.

    ``compressed_start``/``compressed_end`` are absolute offsets in the archive
    (end exclusive, covering the complete gzip member).
    ``member_decompressed_start`` is the global decompressed offset where the
    whole member begins.  ``decompressed_start``/``decompressed_end`` are the
    global decompressed offsets of the slice this segment supplies.
    """

    member_index: int
    compressed_start: int
    compressed_end: int
    member_decompressed_start: int
    decompressed_start: int
    decompressed_end: int


@dataclass(frozen=True, slots=True)
class Locator:
    segments: tuple
    decompressed_start: int
    decompressed_end: int

    @property
    def size(self):
        return self.decompressed_end - self.decompressed_start

    def to_json(self):
        return locator_to_json(self)


def locator_to_json(locator):
    return json.dumps({
        'decompressed_start': locator.decompressed_start,
        'decompressed_end': locator.decompressed_end,
        'segments': [
            {'member_index': s.member_index,
             'compressed_start': s.compressed_start,
             'compressed_end': s.compressed_end,
             'decompressed_start': s.decompressed_start,
             'decompressed_end': s.decompressed_end}
            for s in locator.segments],
    }, sort_keys=True)


def locator_from_json(text):
    payload = json.loads(text)
    segments = []
    for item in payload['segments']:
        item = dict(item)
        # Tolerate locators written before the member origin was recorded:
        # fall back to the slice start, which equals the origin when the tree
        # begins at the member's first decompressed byte.
        item.setdefault('member_decompressed_start',
                        item['decompressed_start'])
        segments.append(Segment(**item))
    return Locator(
        decompressed_start=payload['decompressed_start'],
        decompressed_end=payload['decompressed_end'],
        segments=tuple(segments))


def _slice_member(archive, segment, block):
    """Decompress one fully listed member and yield only the needed slice."""
    archive.seek(segment.compressed_start)
    length = segment.compressed_end - segment.compressed_start
    remaining = length
    decomp = zlib.decompressobj(zlib.MAX_WBITS | 16)
    # Work in member-local decompressed coordinates: local 0 is the first byte
    # the member produced.  The wanted slice maps through the member's global
    # decompressed origin.
    origin = segment.member_decompressed_start
    local_lo = segment.decompressed_start - origin
    local_hi = segment.decompressed_end - origin
    local_pos = 0
    delivered = 0
    while remaining > 0:
        raw = archive.read(min(block, remaining))
        if not raw:
            raise ArchiveError(
                f'archive ended inside member {segment.member_index}: expected '
                f'{length} compressed bytes from offset '
                f'{segment.compressed_start}')
        remaining -= len(raw)
        plain = decomp.decompress(raw)
        if plain:
            piece_lo = max(0, local_lo - local_pos)
            piece_hi = min(len(plain), local_hi - local_pos)
            if piece_hi > piece_lo:
                yield plain[piece_lo:piece_hi]
                delivered += piece_hi - piece_lo
            local_pos += len(plain)
    tail = decomp.flush()
    if tail:
        piece_lo = max(0, local_lo - local_pos)
        piece_hi = min(len(tail), local_hi - local_pos)
        if piece_hi > piece_lo:
            yield tail[piece_lo:piece_hi]
            delivered += piece_hi - piece_lo
        local_pos += len(tail)
    if local_pos < local_hi:
        raise ArchiveError(
            f'member {segment.member_index} produced {local_pos} '
            f'decompressed bytes but locator needs {local_hi}')


def readback_tree(archive_path, locator, block=65536):
    """Yield the tree's original bytes using only its locator's members.

    ``archive_path`` is a local file containing the same bytes the reader was
    fed.  The function opens it read-only and streams it; changing nothing
    about how the archive was originally chunked.
    """
    with open(archive_path, 'rb') as archive:
        seen = 0
        for segment in locator.segments:
            for piece in _slice_member(archive, segment, block):
                seen += len(piece)
                yield piece
        if seen != locator.size:
            raise ArchiveError(
                f'readback produced {seen} bytes but locator records '
                f'{locator.size} bytes')
