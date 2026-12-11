from .walk import walk

def leaves(root):
    return tuple((path, node.label) for path, node in walk(root) if not node.children)
