from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class Limits:
    depth: int = 256
    token: int = 4096
    nodes: int = 100000
    comment_depth: int = 32
    annotation_bytes: int = 65536

    def __post_init__(self):
        if min(self.depth, self.token, self.nodes,
               self.comment_depth, self.annotation_bytes) < 1:
            raise ValueError('limits must be positive')
