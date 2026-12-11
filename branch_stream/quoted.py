class QuotedLabel:
    def __init__(self, atom):
        self.atom = atom
        self.pending = None

    def consume(self, char, at):
        if self.pending is not None:
            quote, self.pending = self.pending, None
            if char != "'":
                return self.atom.take('label')
            self.atom.append(char, quote)
        elif char == "'":
            self.pending = at
        else:
            self.atom.append(char, at)
        return None
