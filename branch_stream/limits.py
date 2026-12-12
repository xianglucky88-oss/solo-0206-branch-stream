from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class Limits:
    depth: int = 256
    token: int = 4096
    nodes: int = 100000
    comment_depth: int = 32
    json_depth: int = 64
    element_bytes: int = 4 * 1024 * 1024
    memory: int = 64 * 1024 * 1024

    def __post_init__(self):
        if min(self.depth, self.token, self.nodes, self.comment_depth,
               self.json_depth, self.element_bytes, self.memory) < 1:
            raise ValueError('limits must be positive')
