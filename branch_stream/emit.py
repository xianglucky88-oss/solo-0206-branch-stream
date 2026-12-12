from .annotation import format_annotation, format_label, format_length

def newick(root):
    todo = [root]
    while todo:
        item = todo.pop()
        if isinstance(item, str):
            yield item
            continue
        if not item.children and item.label is None:
            raise ValueError('an unnamed leaf cannot be serialized')
        suffix = format_label(item.label)
        if item.note is not None:
            suffix += format_annotation(item.note)
        suffix += format_length(item.length)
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
