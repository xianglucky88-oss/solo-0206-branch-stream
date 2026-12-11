MARKS = {'(': 'open', ')': 'close', ',': 'comma', ':': 'colon', ';': 'end'}

def breaks_word(char):
    return char in MARKS or char in "[]'" or char.isspace()
