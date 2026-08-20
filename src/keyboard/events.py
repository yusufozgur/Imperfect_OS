"""Pulling apart one event byte from the TCA8418.

The chip reports each key going down and coming up as a single byte. Reading
that byte needs no hardware and no imports, which is why it lives here on its
own: the decoder can be built and tested on a desktop without a keyboard
attached, and without pulling in `machine`.
"""


# --------------------------------------------------------------------------
# Understanding one event
# --------------------------------------------------------------------------
# Every event is a single byte holding two facts at once, which we pull apart
# with a bitwise AND (`&`): it keeps the bits we care about and zeroes the rest.
#
#      bit   7   6 5 4 3 2 1 0
#          +---+---------------+
#          | 1 | 0 0 0 1 1 0 1 |   top bit:  1 = pressed, 0 = released
#          +---+---------------+   other 7:  which key, numbered 1 to 80

PRESSED_BIT: int = 0b1000_0000  # only the top bit
KEY_NUMBER_BITS: int = 0b0111_1111  # everything but the top bit


def was_pressed(event: int) -> bool:
    """True if the key went down, False if it came back up."""
    return bool(event & PRESSED_BIT)


def key_number(event: int) -> int:
    """Which key the event is about, from 1 to 80."""
    return event & KEY_NUMBER_BITS

