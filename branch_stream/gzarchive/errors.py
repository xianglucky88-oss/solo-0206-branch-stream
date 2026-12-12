"""Exception types and failure classification for the gzip/Newick archive."""

from enum import Enum


class FailureKind(str, Enum):
    """Stable, machine-readable failure categories.

    Categories whose name starts with ``GZIP_`` describe a broken or truncated
    gzip member.  ``NEWICK_TRUNCATED`` describes a stream that ended while a
    Newick tree was still open, after every gzip member had validated.
    """

    GZIP_BAD_MAGIC = 'gzip-bad-magic'
    GZIP_UNSUPPORTED_METHOD = 'gzip-unsupported-method'
    GZIP_BAD_FLAGS = 'gzip-bad-flags'
    GZIP_HEADER_TRUNCATED = 'gzip-header-truncated'
    GZIP_BAD_HEADER_CRC = 'gzip-bad-header-crc'
    GZIP_DEFLATE_INVALID = 'gzip-deflate-invalid'
    GZIP_TRAILER_TRUNCATED = 'gzip-trailer-truncated'
    GZIP_CRC_MISMATCH = 'gzip-crc-mismatch'
    GZIP_SIZE_MISMATCH = 'gzip-size-mismatch'
    NEWICK_TRUNCATED = 'newick-truncated'

    @property
    def is_gzip_failure(self):
        return self is not FailureKind.NEWICK_TRUNCATED

    @property
    def is_truncation(self):
        return self in (
            FailureKind.GZIP_HEADER_TRUNCATED,
            FailureKind.GZIP_TRAILER_TRUNCATED,
            FailureKind.NEWICK_TRUNCATED,
        )


class ArchiveError(RuntimeError):
    """Base class for reader failures.

    Hard failures never pass silently: a member failure is also recorded as a
    :class:`~branch_stream.gzarchive.reader.MemberDiagnostic` and parsing
    resynchronises, whereas construction or budget problems raise.
    """


class BudgetExceeded(ArchiveError):
    """Raised when the RAM budget cannot hold a basic processing unit.

    Large data that can be streamed is instead spooled to temporary storage;
    this exception means even a single atomic unit (a refill window, a gzip
    header or a trailer) cannot fit, so no amount of temporary storage helps.
    """
