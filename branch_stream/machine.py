from .budget import NodeBudget
from .draft import NodeDraft
from .errors import ParseError
from .frames import Frames
from .name import parse_name
from .suffix import consume_suffix


class TreeMachine:
    def __init__(self, limits, *, exact=False, max_exponent=None):
        self.frames = Frames(limits.depth)
        self.budget = NodeBudget(limits.nodes)
        self.draft = None
        self.exact = exact
        self.max_exponent = max_exponent

    def consume(self, token):
        if self.draft is None:
            if token.kind == 'open':
                self.frames.open(token.start)
                self.budget.spend(token.start)
            elif token.kind in ('word', 'label'):
                self.budget.spend(token.start)
                self.draft = NodeDraft('named', label=parse_name(token))
            else:
                raise ParseError('expected-node', token.start)
            return None
        if consume_suffix(self.draft, token, exact=self.exact,
                          max_exponent=self.max_exponent):
            return None
        node = self.draft.freeze()
        if token.kind == 'comma':
            self.frames.add(node, token.start)
            self.draft = None
        elif token.kind == 'close':
            children = self.frames.close(node, token.start)
            self.draft = NodeDraft('unnamed', children)
        elif not self.frames:
            self.draft = None
            self.budget.reset()
            return node
        else:
            raise ParseError('unclosed-branch', token.start)
        return None

    def finish(self, at):
        if self.draft is not None or self.frames:
            raise ParseError('incomplete-tree', at)
