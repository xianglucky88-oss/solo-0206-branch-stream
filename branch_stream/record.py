from dataclasses import dataclass
from .node import Node
from .position import Position

@dataclass(frozen=True, slots=True)
class TreeRecord:
    ordinal: int
    root: Node
    start: Position
    end: Position
