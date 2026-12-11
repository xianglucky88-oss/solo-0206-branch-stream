from dataclasses import dataclass
from .position import Position

@dataclass(frozen=True, slots=True)
class Token:
    kind: str
    text: str
    start: Position
