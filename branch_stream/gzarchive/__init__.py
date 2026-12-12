"""Streaming reader for archives made of concatenated gzip members carrying Newick.

A tree is delivered only when it is complete (terminated by ``;``) *and* every
gzip member its decompressed bytes came from has passed its own checksum
validation.  Every delivery carries the original decompressed byte interval and
a compressed locator that can fetch the tree's raw bytes back from a local copy
of the archive without decompressing unrelated members.

Input chunk boundaries never affect deliveries, readback content or
diagnostics: all parsing is driven by a byte-oriented state machine.
"""

from .errors import ArchiveError, BudgetExceeded, FailureKind
from .reader import ArchivedTree, ArchiveReader, Diagnostic, MemberDiagnostic
from .readback import Locator, readback_tree, locator_to_json, locator_from_json
from .spool import MIN_BUDGET

__all__ = [
    'ArchiveReader', 'ArchivedTree', 'Diagnostic', 'MemberDiagnostic',
    'ArchiveError', 'BudgetExceeded', 'FailureKind',
    'Locator', 'readback_tree', 'locator_to_json', 'locator_from_json',
    'MIN_BUDGET',
]
