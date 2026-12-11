def parse_name(token):
    return token.text if token.kind == 'label' else token.text.replace('_', ' ')
