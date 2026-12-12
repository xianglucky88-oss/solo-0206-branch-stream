"""Byte-exact gzip member parser (RFC 1952) driven through a parse window.

The parser is a plain state machine over :class:`~branch_stream.gzarchive.spool.Window`,
so arbitrary input chunking produces identical events.  It parses each gzip
member itself rather than delegating to :mod:`gzip` because it must record the
*compressed* byte interval of every member; only the DEFLATE payload is handed
to :mod:`zlib`.

Events delivered to the owning reader via callbacks:

* ``on_header(member)``       – a gzip member header parsed cleanly
* ``on_decompressed(data)``   – plaintext from the verified stream (CRC updated)
* ``on_member_valid(member)`` – CRC32 and ISIZE both match
* ``on_member_failure(diag)`` – member unusable; the parser has reset itself

Bad magic is reported once per offending member slot and *not* consumed: the
owning reader scans for the next ``1f 8b`` signature and restarts there.
"""

import struct
import zlib

from .errors import FailureKind

GZIP_MAGIC = b'\x1f\x8b'
METHOD_DEFLATE = 8
FLAG_FHCRC, FLAG_FEXTRA, FLAG_FNAME, FLAG_FCOMMENT, FLAG_FRESERVED = 2, 4, 8, 16, 0xE0


class Member:
    """Bookkeeping for one gzip member while it is being parsed."""

    __slots__ = ('index', 'compressed_start', 'compressed_end',
                 'decompressed_start', 'decompressed_end', 'crc_expected',
                 'size_expected', 'crc_running', 'size_running')

    def __init__(self, index, compressed_start, decompressed_start):
        self.index = index
        self.compressed_start = compressed_start
        self.compressed_end = None
        self.decompressed_start = decompressed_start
        self.decompressed_end = decompressed_start
        self.crc_expected = None
        self.size_expected = None
        self.crc_running = 0
        self.size_running = 0


class MemberFailure(Exception):
    """Raised inside the state machine; the reader converts it to a diagnostic."""

    def __init__(self, kind, member_index, compressed_start,
                 compressed_at, detail=''):
        self.kind = kind
        self.member_index = member_index
        self.compressed_start = compressed_start
        self.compressed_at = compressed_at
        self.detail = detail
        super().__init__(f'{kind.value} in member {member_index} '
                         f'at compressed byte {compressed_at}: {detail}')


class GzipParser:
    MAGIC = 'magic'
    FIXED_HEADER = 'fixed-header'
    XLEN = 'xlen'
    XFLD = 'xfld'
    ZNAME = 'zname'
    ZCOMMENT = 'zcomment'
    HCRC = 'hcrc'
    DEFLATE = 'deflate'
    TRAILER = 'trailer'
    DONE = 'done'

    def __init__(self, on_header, on_decompressed, on_member_valid,
                 on_member_failure):
        self.on_header = on_header
        self.on_decompressed = on_decompressed
        self.on_member_valid = on_member_valid
        self.on_member_failure = on_member_failure
        self.state = self.MAGIC
        self.member = None
        self.next_member_index = 0
        self.global_decompressed = 0
        self._fixed = bytearray()      # the mandatory 10 header bytes
        self._flags = 0
        self._xlen = 0
        self._field = bytearray()      # current optional header field
        self._header_crc_input = bytearray()  # all bytes covered by FHCRC
        self._trailer = bytearray()
        self._decomp = None
        self.bad_magic_pending = False  # reported, waiting for reader resync

    # -- lifecycle -----------------------------------------------------------

    def _start_member(self, at):
        self.member = Member(self.next_member_index, at,
                             self.global_decompressed)
        self.next_member_index += 1
        self.state = self.FIXED_HEADER
        self.bad_magic_pending = False
        self._fixed = bytearray(GZIP_MAGIC)
        self._header_crc_input = bytearray(GZIP_MAGIC)
        self._field.clear()
        self._trailer.clear()
        self._xlen = 0
        self._flags = 0
        self._decomp = None

    def _fail(self, kind, at, detail=''):
        member = self.member
        index = member.index if member is not None else self.next_member_index
        start = member.compressed_start if member is not None else at
        failure = MemberFailure(kind, index, start, at, detail)
        self.on_member_failure(failure)
        self._reset_after_failure()
        return failure

    def _reset_after_failure(self):
        self.state = self.MAGIC
        self.member = None
        self._fixed = bytearray()
        self._header_crc_input = bytearray()
        self._field = bytearray()
        self._trailer = bytearray()
        self._decomp = None
        self._xlen = 0
        self._flags = 0
        self.bad_magic_pending = False

    def resync_at(self):
        """Reset after the reader skips to a new magic candidate."""
        self._reset_after_failure()

    # -- header --------------------------------------------------------------

    def _take(self, window):
        byte = window.take_byte()
        if self.state != self.DEFLATE and self.state != self.TRAILER:
            self._header_crc_input.append(byte)
        return byte

    def _enter_deflate(self, window):
        self._decomp = zlib.decompressobj(-zlib.MAX_WBITS)
        self.state = self.DEFLATE
        self.on_header(self.member)

    def _next_header_state(self):
        flags = self._flags
        if self.state == self.XFLD:
            if flags & FLAG_FNAME:
                self.state = self.ZNAME
            elif flags & FLAG_FCOMMENT:
                self.state = self.ZCOMMENT
            elif flags & FLAG_FHCRC:
                self.state = self.HCRC
            else:
                return True
        elif self.state == self.ZNAME:
            if flags & FLAG_FCOMMENT:
                self.state = self.ZCOMMENT
            elif flags & FLAG_FHCRC:
                self.state = self.HCRC
            else:
                return True
        elif self.state == self.ZCOMMENT:
            if flags & FLAG_FHCRC:
                self.state = self.HCRC
            else:
                return True
        return False

    def _pump(self, window):
        if self.state == self.MAGIC:
            if window.starts_with(GZIP_MAGIC):
                window.take(2)
                self._start_member(window.base - 2)
            elif window.buf and window.buf[0] != GZIP_MAGIC[0]:
                # The first byte cannot possibly start a signature: report and
                # leave the byte for the reader's resync scan.
                if not self.bad_magic_pending:
                    self.bad_magic_pending = True
                    self.member = Member(self.next_member_index, window.base,
                                         self.global_decompressed)
                    self.next_member_index += 1
                    self._fail(FailureKind.GZIP_BAD_MAGIC, window.base,
                               'gzip member must start with 1f 8b')
                return
            else:
                # Window holds only a possible first magic byte; more bytes
                # (or a definitive EOF) are needed before deciding anything.
                return

        if self.state == self.FIXED_HEADER:
            while len(self._fixed) < 10 and window.buf:
                self._fixed.append(self._take(window))
            if len(self._fixed) < 10:
                return
            method, flags = self._fixed[2], self._fixed[3]
            self._flags = flags
            if method != METHOD_DEFLATE:
                self._fail(FailureKind.GZIP_UNSUPPORTED_METHOD, window.base,
                           f'compression method {method} is not DEFLATE (8)')
                return
            if flags & FLAG_FRESERVED:
                self._fail(FailureKind.GZIP_BAD_FLAGS, window.base,
                           f'reserved header flag bits set: 0x{flags:02x}')
                return
            if flags & FLAG_FEXTRA:
                self.state, self._field = self.XLEN, bytearray()
            elif flags & FLAG_FNAME:
                self.state, self._field = self.ZNAME, bytearray()
            elif flags & FLAG_FCOMMENT:
                self.state, self._field = self.ZCOMMENT, bytearray()
            elif flags & FLAG_FHCRC:
                self.state, self._field = self.HCRC, bytearray()
            else:
                self._enter_deflate(window)

        # Optional header fields
        if self.state == self.XLEN:
            while len(self._field) < 2 and window.buf:
                self._field.append(self._take(window))
            if len(self._field) < 2:
                return
            self._xlen = struct.unpack('<H', bytes(self._field))[0]
            self.state, self._field = self.XFLD, bytearray()

        if self.state == self.XFLD:
            while len(self._field) < self._xlen and window.buf:
                self._field.append(self._take(window))
            if len(self._field) < self._xlen:
                return
            self._field.clear()
            if self._next_header_state():
                self._enter_deflate(window)

        if self.state in (self.ZNAME, self.ZCOMMENT):
            terminates = False
            while window.buf:
                byte = self._take(window)
                if byte == 0:
                    terminates = True
                    break
            if not terminates:
                return
            if self._next_header_state():
                self._enter_deflate(window)

        if self.state == self.HCRC:
            # The FHCRC bytes are the checksum, not part of the checksum input,
            # so consume them directly instead of through _take().
            while len(self._field) < 2 and window.buf:
                self._field.append(window.take_byte())
            if len(self._field) < 2:
                return
            expected = struct.unpack('<H', bytes(self._field))[0]
            actual = zlib.crc32(bytes(self._header_crc_input)) & 0xFFFF
            if expected != actual:
                self._fail(FailureKind.GZIP_BAD_HEADER_CRC, window.base,
                           f'FHCRC 0x{expected:04x} != 0x{actual:04x}')
                return
            self._enter_deflate(window)

        if self.state == self.DEFLATE:
            self._pump_deflate(window)
            return

        if self.state == self.TRAILER:
            self._pump_trailer(window)
            return

        if self.state == self.DONE:
            self.state = self.MAGIC

    def _pump_deflate(self, window):
        member = self.member
        data = bytes(window.buf)
        try:
            plain = self._decomp.decompress(data)
        except zlib.error as error:
            self._fail(FailureKind.GZIP_DEFLATE_INVALID, window.base,
                       f'invalid DEFLATE stream: {error}')
            return
        # At end of stream zlib parks every byte past the DEFLATE end marker
        # in unused_data (the gzip trailer and possibly the next member);
        # unconsumed_tail is only set when the caller's output limit stopped
        # decompression early, which never happens here.
        consumed = len(data) - len(self._decomp.unused_data) \
            - len(self._decomp.unconsumed_tail)
        if consumed:
            window.take(consumed)
        if plain:
            member.crc_running = zlib.crc32(plain, member.crc_running)
            member.size_running += len(plain)
            self.global_decompressed += len(plain)
            member.decompressed_end = self.global_decompressed
            self.on_decompressed(plain)
        if self._decomp.eof:
            tail = self._decomp.flush()
            if tail:
                member.crc_running = zlib.crc32(tail, member.crc_running)
                member.size_running += len(tail)
                self.global_decompressed += len(tail)
                member.decompressed_end = self.global_decompressed
                self.on_decompressed(tail)
            self.state, self._trailer = self.TRAILER, bytearray()

    def _pump_trailer(self, window):
        while len(self._trailer) < 8 and window.buf:
            self._trailer.append(window.take_byte())
        if len(self._trailer) < 8:
            return
        member = self.member
        member.crc_expected, member.size_expected = struct.unpack(
            '<II', bytes(self._trailer))
        member.compressed_end = window.base
        if member.crc_expected != member.crc_running:
            self._fail(FailureKind.GZIP_CRC_MISMATCH, window.base,
                       f'CRC32 0x{member.crc_expected:08x} != '
                       f'0x{member.crc_running:08x}')
            return
        if member.size_expected != member.size_running & 0xFFFFFFFF:
            self._fail(FailureKind.GZIP_SIZE_MISMATCH, window.base,
                       f'ISIZE {member.size_expected} != '
                       f'{member.size_running & 0xFFFFFFFF}')
            return
        self.state = self.DONE
        self.on_member_valid(member)

    def pump(self, window):
        """Drive the machine until the window empties or it stops advancing.

        Truncation is never decided here: a state waiting on more bytes may be
        refillable from the reader's spool.  The reader calls
        :meth:`finish_eof` only once both the window and the spool are empty,
        so a trailer sitting just behind a window boundary is not mistaken for
        a truncated member.
        """
        seen = -1
        while window.buf and len(window.buf) != seen:
            seen = len(window.buf)
            state_before = self.state
            self._pump(window)
            if self.bad_magic_pending:
                break
            if self.state == state_before == self.MAGIC:
                break

    def finish_eof(self, window):
        """Settle any member left open once no more compressed bytes exist."""
        if self.state == self.MAGIC:
            if window.buf and not (len(window.buf) == 1 and
                                   window.buf[0] == GZIP_MAGIC[0]):
                self.member = Member(self.next_member_index, window.base,
                                     self.global_decompressed)
                self.next_member_index += 1
                self._fail(FailureKind.GZIP_BAD_MAGIC, window.base,
                           'trailing bytes are not a gzip member')
            elif window.buf:
                self.member = Member(self.next_member_index, window.base,
                                     self.global_decompressed)
                self.next_member_index += 1
                self._fail(FailureKind.GZIP_HEADER_TRUNCATED, window.base,
                           'archive ended after the first magic byte')
            return
        if self.state in (self.FIXED_HEADER, self.XLEN, self.XFLD,
                          self.ZNAME, self.ZCOMMENT, self.HCRC):
            self._fail(FailureKind.GZIP_HEADER_TRUNCATED, window.base,
                       'archive ended inside the member header')
        elif self.state == self.DEFLATE:
            self._fail(FailureKind.GZIP_DEFLATE_INVALID, window.base,
                       'archive ended before the DEFLATE stream closed')
        elif self.state == self.TRAILER:
            self._fail(FailureKind.GZIP_TRAILER_TRUNCATED, window.base,
                       'archive ended inside the member trailer')
