def walk(root):
    pending = [((), root)]
    while pending:
        path, node = pending.pop()
        yield path, node
        pending.extend((path + (i,), child) for i, child in reversed(list(enumerate(node.children))))
