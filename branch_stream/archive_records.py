from dataclasses import dataclass

from .node import Node
from .position import Position


@dataclass(frozen=True, slots=True)
class ArchiveTree:
    """One accepted array element, delivered in array order."""
    ordinal: int
    root: Node
    rooted: bool | None
    start: Position
    end: Position
    raw_bytes: int


@dataclass(frozen=True, slots=True)
class ElementDiagnostic:
    """A rejected array element; later elements may still be delivered.

    scope is 'container' for element-level schema/budget failures and
    'tree' for failures inside the embedded Newick payload.  start is the
    original byte position of the element within the outer JSON input.
    """
    ordinal: int
    scope: str
    code: str
    start: Position
    end: Position
    raw_bytes: int
    inner_position: Position | None = None
