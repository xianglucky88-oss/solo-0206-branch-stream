from math import fsum
from .walk import walk

def branch_totals(root):
    lengths = tuple(node.length for path, node in walk(root) if path)
    return fsum(value for value in lengths if value is not None), lengths.count(None)
