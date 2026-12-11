class ParseError(ValueError):
    def __init__(self, code, position):
        self.code = code
        self.position = position
        super().__init__(f'{code} at byte {position.byte} ({position.line}:{position.column})')
