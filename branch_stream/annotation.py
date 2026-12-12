from math import isfinite
from .punctuation import breaks_word

def format_label(label):
    if label is None:
        return ''
    if not label or '_' in label or any(breaks_word(c) for c in label):
        return "'" + label.replace("'", "''") + "'"
    return label

def format_length(length):
    if length is None:
        return ''
    from .exact import ExactNumber
    if isinstance(length, ExactNumber):
        return ':' + str(length)
    if not isfinite(length) or length < 0:
        raise ValueError('invalid branch length')
    return ':' + repr(float(length))
