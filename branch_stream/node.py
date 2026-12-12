from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class Node:
    label: str | None
    length: float | None = None
    children: tuple['Node', ...] = ()
    note: dict | None = None
