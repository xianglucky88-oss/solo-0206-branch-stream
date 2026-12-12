from .errors import ParseError
from .length import parse_length
from .name import parse_name


def consume_suffix(draft, token, *, exact=False, max_exponent=None):
    if draft.mode == 'length':
        if exact:
            draft.exact_length = parse_length(
                token, exact=True, max_exponent=max_exponent)
            draft.length_text = token.text
        else:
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
