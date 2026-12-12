from dataclasses import dataclass
from .exact import ExactNumber
from .node import Node


@dataclass(slots=True)
class NodeDraft:
    mode: str
    children: tuple = ()
    label: str | None = None
    length: float | None = None
    exact_length: ExactNumber | None = None
    length_text: str | None = None

    def freeze(self):
        return Node(self.label, self.length, self.children,
                    self.exact_length, self.length_text)
