from dataclasses import dataclass
from .node import Node

@dataclass(slots=True)
class NodeDraft:
    mode: str
    children: tuple = ()
    label: str | None = None
    length: float | None = None
    note: dict | None = None

    def freeze(self):
        return Node(self.label, self.length, self.children, self.note)
