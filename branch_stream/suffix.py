from .annotation import parse_annotation
from .errors import ParseError
from .length import parse_length
from .name import parse_name


def consume_suffix(draft, token):
    kind = token.kind
    if draft.mode == 'length':
        draft.length = parse_length(token)
        draft.mode = 'complete'
    elif kind in ('label', 'word') and draft.mode == 'unnamed':
        draft.label = parse_name(token)
        draft.mode = 'named'
    elif kind == 'annotation' and draft.mode in ('unnamed', 'named'):
        if draft.note is not None:
            raise ParseError('duplicate-annotation', token.start)
        draft.note = parse_annotation(token)
    elif kind == 'colon' and draft.mode in ('unnamed', 'named'):
        draft.mode = 'length'
    elif kind in ('comma', 'close', 'end'):
        return False
    else:
        raise ParseError('unexpected-token', token.start)
    return True
