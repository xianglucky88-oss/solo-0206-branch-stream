from .annotation import format_label, format_length

def _format_exact_length(item):
    text = item.length_text
    if text is not None:
        return ':' + text
    exact = item.exact_length
    if exact is not None:
        return ':' + str(exact)
    return format_length(item.length)

def newick(root):
    todo = [root]
    while todo:
        item = todo.pop()
        if isinstance(item, str):
            yield item
            continue
        if not item.children and item.label is None:
            raise ValueError('an unnamed leaf cannot be serialized')
        suffix = format_label(item.label) + _format_exact_length(item)
        if item.children:
            yield '('
            todo.append(')' + suffix)
            for i, child in reversed(list(enumerate(item.children))):
                todo.append(child)
                if i:
                    todo.append(',')
        else:
            yield suffix
    yield ';'
