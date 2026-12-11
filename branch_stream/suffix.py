from .errors import ParseError
from .length import parse_length
from .name import parse_name

def consume_suffix(draft, token):
    if draft.mode == 'length':
        draft.length = parse_length(token)
        draft.mode = 'complete'
    elif token.kind in ('label', 'word') and draft.mode == 'unnamed':
        draft.label = parse_name(token)
        draft.mode = 'named'
    elif token.kind == 'colon' and draft.mode in ('unnamed', 'named'):
        draft.mode = 'length'
    elif token.kind in ('comma', 'close', 'end'):
        return False
    else:
        raise ParseError('unexpected-token', token.start)
    return True
