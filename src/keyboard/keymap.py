"""Which key number means which character, and what the modifiers do.

This is the file to fork for a different board. It is data rather than logic:
a keymap, the names of the modifier keys, and how each modifier behaves. The
code that reads it all lives in `decoder.py`.
"""


# --------------------------------------------------------------------------
# The modifier keys
# --------------------------------------------------------------------------
# Turning "key 13 went down" into "the letter a" needs one thing the chip
# cannot tell us: which modifier keys were being held at that moment.
#
# Modifiers set state instead of producing a character. Each one is named
# after the layer it selects in DEFAULT_KEYMAP below.

FN: str = 'fn'
CTRL: str = 'ctrl'
OPT: str = 'opt'
ALT: str = 'alt'
CAPS: str = 'caps'

# Which key number is which modifier. Caps is here like any other; what makes
# it different is its default mode, further down.
MODIFIER_KEYS: dict = {
    3: FN,
    4: CTRL,
    7: CAPS,
    8: OPT,
    14: ALT,
}


# --------------------------------------------------------------------------
# How a modifier behaves while it is held, and after
# --------------------------------------------------------------------------
# Three behaviours, because "sticky" turns out to mean two different things
# and neither of them is what ctrl normally does.

HOLD: str = 'hold'  # active only while physically down. What ctrl does everywhere.
ONESHOT: str = 'oneshot'  # press and release, and it applies to the next key only.
LOCK: str = 'lock'  # press to turn on, press again to turn off. What caps does.

# ONESHOT is the accessibility sense of "sticky keys": it exists so a modifier
# combination can be typed one finger at a time. LOCK is the caps lock sense.
# Passing modifier_modes={FN: ONESHOT} to Decoder makes fn one-handed too.

DEFAULT_MODIFIER_MODES: dict = {
    CAPS: LOCK,
    # everything else falls back to HOLD
}


# --------------------------------------------------------------------------
# DEFAULT_KEYMAP: key number -> (base, fn, caps, ctrl, opt, alt)
# --------------------------------------------------------------------------
# Six entries per key, one per layer. `None` means "this layer has nothing to
# say for this key, use the base character", which is what ctrl, opt and alt
# say almost everywhere: ctrl-c is not a different character, it is the letter
# c with ctrl held, and the app decides what that means. The columns are there
# so that any key can be given its own answer later without reshaping this
# table or the code that reads it.
#
# The TCA8418 scans by column, so key numbers are not sequential along a row.
# The rows below are the physical layout; the numbers were captured by
# pressing each key and reading the FIFO.
#
# On this keyboard fn does the job shift does elsewhere, which is why the fn
# column holds capitals and the symbols printed above the digits.

LAYER_BASE: int = 0
LAYER_FN: int = 1
LAYER_CAPS: int = 2
LAYER_CTRL: int = 3
LAYER_OPT: int = 4
LAYER_ALT: int = 5

# When several modifiers are held at once, the first of these with something
# to say for that key wins. Caps comes last so an explicitly held modifier
# always beats a lock the typist may have forgotten about.
LAYER_ORDER: tuple = (
    (FN, LAYER_FN),
    (CTRL, LAYER_CTRL),
    (OPT, LAYER_OPT),
    (ALT, LAYER_ALT),
    (CAPS, LAYER_CAPS),
)

DEFAULT_KEYMAP: dict = {
    # row 1 -- base ---- fn ---- caps -- ctrl -- opt --- alt ---
    1:  ('KEY_ESC',     'KEY_ESC',    None,   None,   None,   None),
    5:  ('1',           '!',          None,   None,   None,   None),
    11: ('2',           '@',          None,   None,   None,   None),
    15: ('3',           '#',          None,   None,   None,   None),
    21: ('4',           '$',          None,   None,   None,   None),
    25: ('5',           '%',          None,   None,   None,   None),
    31: ('6',           '^',          None,   None,   None,   None),
    35: ('7',           '&',          None,   None,   None,   None),
    41: ('8',           '*',          None,   None,   None,   None),
    45: ('9',           '(',          None,   None,   None,   None),
    51: ('0',           ')',          None,   None,   None,   None),
    55: ('-',           '_',          None,   None,   None,   None),
    61: ('=',           '+',          None,   None,   None,   None),
    65: ('\x08',        '\x08',       None,   None,   None,   None),  # del

    # row 2 --------------------------------------------------------------
    2:  ('KEY_TAB',     'KEY_TAB',    None,   None,   None,   None),
    6:  ('q',           'Q',          'Q',    None,   None,   None),
    12: ('w',           'W',          'W',    None,   None,   None),
    16: ('e',           'E',          'E',    None,   None,   None),
    22: ('r',           'R',          'R',    None,   None,   None),
    26: ('t',           'T',          'T',    None,   None,   None),
    32: ('y',           'Y',          'Y',    None,   None,   None),
    36: ('u',           'U',          'U',    None,   None,   None),
    42: ('i',           'I',          'I',    None,   None,   None),
    46: ('o',           'O',          'O',    None,   None,   None),
    52: ('p',           'P',          'P',    None,   None,   None),
    56: ('[',           '{',          None,   None,   None,   None),
    62: (']',           '}',          None,   None,   None,   None),
    66: ('\\',          '|',          None,   None,   None,   None),

    # row 3 --------------------------------------------------------------
    13: ('a',           'A',          'A',    None,   None,   None),
    17: ('s',           'S',          'S',    None,   None,   None),
    23: ('d',           'D',          'D',    None,   None,   None),
    27: ('f',           'F',          'F',    None,   None,   None),
    33: ('g',           'G',          'G',    None,   None,   None),
    37: ('h',           'H',          'H',    None,   None,   None),
    43: ('j',           'J',          'J',    None,   None,   None),
    47: ('k',           'K',          'K',    None,   None,   None),
    53: ('l',           'L',          'L',    None,   None,   None),
    57: ('KEY_UP',      ';',          None,   None,   None,   None),
    63: ("'",           '"',          None,   None,   None,   None),
    67: ('\n',          '\n',         None,   None,   None,   None),  # enter

    # row 4 --------------------------------------------------------------
    18: ('z',           'Z',          'Z',    None,   None,   None),
    24: ('x',           'X',          'X',    None,   None,   None),
    28: ('c',           'C',          'C',    None,   None,   None),
    34: ('v',           'V',          'V',    None,   None,   None),
    38: ('b',           'B',          'B',    None,   None,   None),
    44: ('n',           'N',          'N',    None,   None,   None),
    48: ('m',           'M',          'M',    None,   None,   None),
    54: ('KEY_LEFT',    ',',          None,   None,   None,   None),
    58: ('KEY_DOWN',    '.',          None,   None,   None,   None),
    64: ('KEY_RIGHT',   '/',          None,   None,   None,   None),
    68: (' ',           ' ',          None,   None,   None,   None),  # space
}
