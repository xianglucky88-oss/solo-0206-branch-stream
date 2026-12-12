from .forest import parse_forest


def parse_one(data, *, limits=None, exact=False):
    work = parse_forest((data,), limits=limits, exact=exact)
    first = next(work, None)
    if first is None or next(work, None) is not None:
        raise ValueError('expected exactly one tree')
    return first.root
