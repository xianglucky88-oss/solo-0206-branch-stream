from .errors import ParseError


class MemoryBudget:
    """Shared byte budget for in-flight parsing and undelivered results."""

    def __init__(self, limit):
        self.limit = limit
        self.used = 0

    def spend(self, amount, at):
        self.used += amount
        if self.used > self.limit:
            raise ParseError('memory-limit', at)

    def release(self, amount):
        self.used -= amount
