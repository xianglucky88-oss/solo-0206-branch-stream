"""Serializable progress for a :class:`branch_stream.stream.Stream`.

A checkpoint contains only the parser state which is still relevant for
finishing the archive: bytes of a partially received UTF-8 character, the
lexer's unfinished token, open tree frames and the trees which have completed
but have not been drained yet.  Trees which already left the stream through
``drain`` are not retained, so the size of a checkpoint and the work needed to
resume from it do not grow with the amount of input which was already
confirmed by the caller.

The wire format is UTF-8 encoded JSON.  It is deliberately an opaque value for
callers; only ``Stream.checkpoint`` and ``Stream.restore`` (and their aliases)
need to understand it.
"""

import json

from .atom import Atom
from .comment import Comment
from .delivery import Delivery
from .draft import NodeDraft
from .errors import ParseError
from .frames import Frames
from .lexer import Lexer
from .limits import Limits
from .machine import TreeMachine
from .node import Node
from .position import Position
from .quoted import QuotedLabel
from .record import TreeRecord
from .utf8 import Utf8Input

FORMAT = 'branch-stream-checkpoint'
VERSION = 1


class CheckpointError(ValueError):
    """Raised when a saved checkpoint is malformed or from an unknown format."""


def _position(value):
    if value is None:
        return None
    if (not isinstance(value, (list, tuple)) or len(value) != 3
            or not all(isinstance(part, int) and not isinstance(part, bool)
                       for part in value)):
        raise CheckpointError('invalid position in checkpoint')
    return Position(*value)


def _encode_position(position):
    if position is None:
        return None
    return [position.byte, position.line, position.column]


def _encode_nodes(nodes):
    """Flatten a forest of immutable nodes into index-addressed records."""
    records = []
    roots = []
    stack = [(node, None) for node in reversed(nodes)]
    while stack:
        node, parent = stack.pop()
        index = len(records)
        records.append([node.label, node.length, []])
        if parent is None:
            roots.append(index)
        else:
            records[parent][2].append(index)
        for child in reversed(node.children):
            stack.append((child, index))
    return {'roots': roots, 'nodes': records}


def _decode_nodes(value):
    if not isinstance(value, dict):
        raise CheckpointError('invalid node table in checkpoint')
    records = value.get('nodes')
    roots = value.get('roots')
    if not isinstance(records, list) or not isinstance(roots, list):
        raise CheckpointError('invalid node table in checkpoint')
    built = [None] * len(records)
    for index in range(len(records) - 1, -1, -1):
        record = records[index]
        if (not isinstance(record, list) or len(record) != 3
                or not isinstance(record[2], list)):
            raise CheckpointError('invalid node record in checkpoint')
        label, length, children = record
        if label is not None and not isinstance(label, str):
            raise CheckpointError('invalid node label in checkpoint')
        if length is not None and not isinstance(length, (int, float)):
            raise CheckpointError('invalid node length in checkpoint')
        resolved = []
        for child in children:
            # Children are emitted after their parent in preorder, so this
            # check also rejects cycles and forward references.
            if (not isinstance(child, int) or isinstance(child, bool)
                    or child <= index or child >= len(records)):
                raise CheckpointError('invalid child reference in checkpoint')
            resolved.append(built[child])
        built[index] = Node(label, length, tuple(resolved))
    roots_out = []
    for root in roots:
        if (not isinstance(root, int) or isinstance(root, bool)
                or root < 0 or root >= len(records)):
            raise CheckpointError('invalid root reference in checkpoint')
        roots_out.append(built[root])
    return roots_out


def _encode_draft(draft):
    if draft is None:
        return None
    return {
        'mode': draft.mode,
        'children': _encode_nodes(draft.children),
        'label': draft.label,
        'length': draft.length,
    }


def _decode_draft(value):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise CheckpointError('invalid draft in checkpoint')
    mode = value.get('mode')
    label = value.get('label')
    length = value.get('length')
    if mode not in ('named', 'unnamed', 'length', 'complete'):
        raise CheckpointError('invalid draft mode in checkpoint')
    if label is not None and not isinstance(label, str):
        raise CheckpointError('invalid draft label in checkpoint')
    if length is not None and not isinstance(length, (int, float)):
        raise CheckpointError('invalid draft length in checkpoint')
    return NodeDraft(mode, tuple(_decode_nodes(value.get('children'))), label, length)


def encode(stream):
    """Return a bytes checkpoint for *stream*."""
    state = {
        'format': FORMAT,
        'version': VERSION,
        'limits': {
            'depth': stream.limits.depth,
            'token': stream.limits.token,
            'nodes': stream.limits.nodes,
            'comment_depth': stream.limits.comment_depth,
        },
        'finished': stream.finished,
        'error': (
            None if stream.error is None
            else {'code': stream.error.code,
                  'position': _encode_position(stream.error.position)}
        ),
        'input': {
            'position': _encode_position(stream.input.position),
            'pending': stream.input.decoder.getstate()[0].hex(),
            'flag': stream.input.decoder.getstate()[1],
        },
        'lexer': {
            'atom': {
                'start': _encode_position(stream.lexer.atom.start),
                'parts': ''.join(stream.lexer.atom.parts),
            },
            'comment': {
                'depth': stream.lexer.comments.depth,
                'start': _encode_position(stream.lexer.comments.start),
            },
            'quoted': (
                None if stream.lexer.quoted is None
                else {'pending': _encode_position(stream.lexer.quoted.pending)}
            ),
        },
        'machine': {
            'frames': [_encode_nodes(frame) for frame in stream.machine.frames.frames],
            'nodes': stream.machine.budget.nodes,
            'draft': _encode_draft(stream.machine.draft),
        },
        'delivery': {
            'results': [
                {
                    'ordinal': record.ordinal,
                    'root': _encode_nodes((record.root,)),
                    'start': _encode_position(record.start),
                    'end': _encode_position(record.end),
                }
                for record in stream.delivery.results
            ],
            'start': _encode_position(stream.delivery.start),
            'ordinal': stream.delivery.ordinal,
        },
    }
    return json.dumps(state, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


def decode(data):
    """Decode a checkpoint value.

    ``data`` may be bytes, a string containing JSON, or an already decoded
    mapping.  A structural error raises :class:`CheckpointError`.
    """
    if isinstance(data, (bytes, bytearray)):
        try:
            data = data.decode('utf-8')
        except UnicodeDecodeError as error:
            raise CheckpointError('checkpoint is not valid UTF-8') from error
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except (TypeError, ValueError) as error:
            raise CheckpointError('checkpoint is not valid JSON') from error
    if not isinstance(data, dict):
        raise CheckpointError('checkpoint must be a JSON object')
    if data.get('format') != FORMAT or data.get('version') != VERSION:
        raise CheckpointError('unsupported checkpoint format')
    return data


def _require_mapping(value, what):
    if not isinstance(value, dict):
        raise CheckpointError(f'invalid {what} in checkpoint')
    return value


def _require_count(value, what, *, minimum=0):
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise CheckpointError(f'invalid {what} in checkpoint')
    return value


def apply(stream, data):
    """Replace the parser state of *stream* with a decoded checkpoint."""
    state = decode(data)

    limits_data = _require_mapping(state.get('limits'), 'limits')
    try:
        saved_limits = Limits(
            depth=_require_count(limits_data.get('depth'), 'depth', minimum=1),
            token=_require_count(limits_data.get('token'), 'token', minimum=1),
            nodes=_require_count(limits_data.get('nodes'), 'nodes', minimum=1),
            comment_depth=_require_count(
                limits_data.get('comment_depth'), 'comment_depth', minimum=1),
        )
    except TypeError as error:
        raise CheckpointError('invalid limits in checkpoint') from error

    input_data = _require_mapping(state.get('input'), 'input')
    pending = input_data.get('pending')
    if not isinstance(pending, str):
        raise CheckpointError('invalid input state in checkpoint')
    try:
        pending_bytes = bytes.fromhex(pending)
    except ValueError as error:
        raise CheckpointError('invalid pending bytes in checkpoint') from error
    flag = _require_count(input_data.get('flag'), 'decoder flag')
    position = _position(input_data.get('position'))
    if position is None:
        raise CheckpointError('invalid input position in checkpoint')

    lexer_data = _require_mapping(state.get('lexer'), 'lexer')
    atom_data = _require_mapping(lexer_data.get('atom'), 'atom')
    parts = atom_data.get('parts')
    if not isinstance(parts, str):
        raise CheckpointError('invalid atom in checkpoint')
    atom = Atom(saved_limits.token)
    atom.start = _position(atom_data.get('start'))
    atom.parts = list(parts)

    comment_data = _require_mapping(lexer_data.get('comment'), 'comment')
    comment = Comment(saved_limits.comment_depth)
    comment.depth = _require_count(comment_data.get('depth'), 'comment depth')
    comment.start = _position(comment_data.get('start'))
    if (comment.depth == 0) != (comment.start is None):
        raise CheckpointError('inconsistent comment state in checkpoint')

    quoted_data = lexer_data.get('quoted')
    quoted = None
    if quoted_data is not None:
        quoted_data = _require_mapping(quoted_data, 'quoted label')
        quoted = QuotedLabel(atom)
        quoted.pending = _position(quoted_data.get('pending'))

    lexer = Lexer(saved_limits)
    lexer.atom = atom
    lexer.comments = comment
    lexer.quoted = quoted

    machine_data = _require_mapping(state.get('machine'), 'machine')
    frames_data = machine_data.get('frames')
    if not isinstance(frames_data, list):
        raise CheckpointError('invalid frames in checkpoint')
    frames = Frames(saved_limits.depth)
    frames.frames = [list(_decode_nodes(frame)) for frame in frames_data]
    if len(frames.frames) > saved_limits.depth:
        raise CheckpointError('frame depth exceeds limit in checkpoint')
    machine = TreeMachine(saved_limits)
    machine.frames = frames
    machine.budget.nodes = _require_count(machine_data.get('nodes'), 'node count')
    if machine.budget.nodes > saved_limits.nodes:
        raise CheckpointError('node count exceeds limit in checkpoint')
    machine.draft = _decode_draft(machine_data.get('draft'))

    delivery_data = _require_mapping(state.get('delivery'), 'delivery')
    results_data = delivery_data.get('results')
    if not isinstance(results_data, list):
        raise CheckpointError('invalid delivery results in checkpoint')
    results = []
    for item in results_data:
        item = _require_mapping(item, 'delivery result')
        ordinal = _require_count(item.get('ordinal'), 'tree ordinal', minimum=1)
        roots = _decode_nodes(item.get('root'))
        if len(roots) != 1:
            raise CheckpointError('invalid tree root in checkpoint')
        start = _position(item.get('start'))
        end = _position(item.get('end'))
        if start is None or end is None:
            raise CheckpointError('invalid tree position in checkpoint')
        results.append(TreeRecord(ordinal, roots[0], start, end))
    delivery = Delivery()
    delivery.results.extend(results)
    delivery.start = _position(delivery_data.get('start'))
    delivery.ordinal = _require_count(delivery_data.get('ordinal'), 'tree ordinal')
    for record in results:
        if record.ordinal > delivery.ordinal:
            raise CheckpointError('tree ordinal exceeds delivery ordinal')

    utf8 = Utf8Input()
    utf8.position = position
    try:
        utf8.decoder.setstate((pending_bytes, flag))
    except (TypeError, UnicodeDecodeError) as error:
        raise CheckpointError('invalid UTF-8 decoder state in checkpoint') from error

    finished = state.get('finished')
    if not isinstance(finished, bool):
        raise CheckpointError('invalid finished flag in checkpoint')
    error_data = state.get('error')
    error = None
    if error_data is not None:
        error_data = _require_mapping(error_data, 'error')
        code = error_data.get('code')
        if not isinstance(code, str) or not code:
            raise CheckpointError('invalid error code in checkpoint')
        error_position = _position(error_data.get('position'))
        if error_position is None:
            raise CheckpointError('invalid error position in checkpoint')
        error = ParseError(code, error_position)
    if finished and error is not None:
        raise CheckpointError('inconsistent stream state in checkpoint')
    stream.limits = saved_limits
    stream.input = utf8
    stream.lexer = lexer
    stream.machine = machine
    stream.delivery = delivery
    stream.error = error
    stream.closed = finished or error is not None
    stream.finished = finished
    return stream


def restore(data, *, limits=None, stream_type=None):
    """Build a new stream from *data*.

    ``limits`` may override the limits stored in the checkpoint; by default the
    original limits are restored so that limit errors keep their identity.
    """
    if stream_type is None:
        from .stream import Stream as stream_type
    if limits is None:
        stream = stream_type()
        apply(stream, data)
        return stream
    state = decode(data)
    state['limits'] = {
        'depth': limits.depth,
        'token': limits.token,
        'nodes': limits.nodes,
        'comment_depth': limits.comment_depth,
    }
    stream = stream_type(limits)
    apply(stream, state)
    return stream
