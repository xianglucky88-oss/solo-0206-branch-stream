from dataclasses import dataclass

DEFAULT_EXPONENT = 1_000_000_000
DEFAULT_NUMBER_BYTES = 4096


@dataclass(frozen=True, slots=True, init=False)
class Limits:
    """Resource caps for one :class:`~branch_stream.stream.Stream`.

    The first four fields bound the tree shape and are checked in every
    mode.  ``exponent`` and ``number_bytes`` are archive-mode caps:

    * ``exponent`` -- largest accepted absolute exponent in a length
      (the specification requires at least ``10**9``),
    * ``number_bytes`` -- largest accepted spelling of one length, in bytes.

    ``max_exponent``, ``number_limit``, ``max_number_bytes`` and
    ``length_bytes`` are accepted as aliases for those two fields.  ``exact``
    and ``archive`` are convenience switches equivalent to passing
    ``exact=True`` to the stream; they do not change the caps.
    """

    depth: int = 256
    token: int = 4096
    nodes: int = 100000
    comment_depth: int = 32
    exponent: int = DEFAULT_EXPONENT
    number_bytes: int = DEFAULT_NUMBER_BYTES
    exact: bool = False
    archive: bool = False

    def __init__(self, depth=256, token=4096, nodes=100000,
                 comment_depth=32, exponent=DEFAULT_EXPONENT,
                 number_bytes=DEFAULT_NUMBER_BYTES, *, max_exponent=None,
                 number_limit=None, max_number_bytes=None, length_bytes=None,
                 exact=False, archive=False):
        if max_exponent is not None:
            if exponent != DEFAULT_EXPONENT:
                raise TypeError('give only one of exponent and max_exponent')
            exponent = max_exponent
        if number_bytes != DEFAULT_NUMBER_BYTES:
            if any(alias is not None for alias in
                   (number_limit, max_number_bytes, length_bytes)):
                raise TypeError('give only one number-size limit')
        else:
            for alias in (number_limit, max_number_bytes, length_bytes):
                if alias is not None:
                    number_bytes = alias
                    break
        values = {
            'depth': depth, 'token': token, 'nodes': nodes,
            'comment_depth': comment_depth, 'exponent': exponent,
            'number_bytes': number_bytes, 'exact': bool(exact),
            'archive': bool(archive),
        }
        for name, value in values.items():
            object.__setattr__(self, name, value)
        if min(depth, token, nodes, comment_depth, exponent,
               number_bytes) < 1:
            raise ValueError('limits must be positive')

    @property
    def max_exponent(self):
        return self.exponent

    @property
    def number_limit(self):
        return self.number_bytes
