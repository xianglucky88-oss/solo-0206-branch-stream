from dataclasses import dataclass
from .exact import ExactNumber


@dataclass(frozen=True, slots=True)
class Node:
    """One node of a tree.

    ``length`` is the conventional binary floating-point branch length.  In
    archive mode it is left as ``None`` and the lossless pair
    ``exact_length`` / ``length_text`` is used instead, so that tiny values
    are not read as zero and the original spelling survives.
    """

    label: str | None
    length: float | None = None
    children: tuple['Node', ...] = ()
    exact_length: ExactNumber | None = None
    length_text: str | None = None
