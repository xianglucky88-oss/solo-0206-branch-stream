import re
from math import isfinite
from .errors import ParseError

DECIMAL = re.compile(
    r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')


def parse_length(token, *, exact=False, max_exponent=None):
    """Interpret a length token.

    In normal mode the value becomes a binary float, exactly as before.  In
    archive mode (``exact=True``) the spelling itself is retained and the
    value is converted to a lossless
    :class:`~branch_stream.exact.ExactNumber`; a ``float`` is never formed
    because that is what turns ``1e-400`` into zero.
    """
    if token.kind != 'word' or not DECIMAL.fullmatch(token.text):
        raise ParseError('invalid-length', token.start)
    if exact:
        from .exact import ExactNumber, ExactNumberError, MAX_EXPONENT
        limit = MAX_EXPONENT if max_exponent is None else max_exponent
        try:
            return ExactNumber.parse(token.text, max_exponent=limit)
        except ExactNumberError:
            raise ParseError('invalid-length', token.start) from None
    length = float(token.text)
    if not isfinite(length) or length < 0:
        raise ParseError('invalid-length', token.start)
    return length
