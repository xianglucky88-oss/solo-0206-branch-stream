from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class Position:
    byte: int = 0
    line: int = 1
    column: int = 1

    def advance(self, char):
        if char == '\n':
            return Position(self.byte + 1, self.line + 1, 1)
        return Position(self.byte + len(char.encode('utf-8')), self.line, self.column + 1)
