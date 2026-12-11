from .walk import walk

def depth(root):
    return max(len(path) for path, _ in walk(root))
