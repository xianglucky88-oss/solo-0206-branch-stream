from collections import defaultdict
from .leaves import leaves

def name_index(root):
    result = defaultdict(list)
    for path, name in leaves(root):
        result[name].append(path)
    return {name: tuple(paths) for name, paths in result.items()}
