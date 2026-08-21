from ucollections import OrderedDict

# -------------------------------------------------------- #
#                Cardputer adv specific data               #
# -------------------------------------------------------- #

# ----------- Wiring: Cardputer ADV and tca8418 ---------- #

I2C_ADDRESS = 0x34
PIN_SDA = 8
PIN_SCL = 9
I2C_FREQ = 400_000
PIN_INT = 11

# ------------------- Keymap constants ------------------- #
FN = "fn"
CTRL = "ctrl"
CAPS = "caps"
OPT = "opt"
ALT = "alt"

MOMENTARY = "momentary"
STICKY = "sticky"
TOGGLED = "toggled"

MODIFIER_KEYS = OrderedDict(
    (
        (3, (FN, STICKY)),
        (4, (CTRL, STICKY)),
        (7, (CAPS, TOGGLED)),
        (8, (OPT, STICKY)),
        (14, (ALT, STICKY)),
    )
)

BASE = frozenset()
_FN = frozenset((FN,))
_CAPS = frozenset((CAPS,))

DEFAULT_KEYMAP: dict[int, dict[frozenset, str]] = {
    # row 1 --------------------------------------------------------------
    1: {BASE: "KEY_ESC"},
    5: {BASE: "1", _FN: "!"},
    11: {BASE: "2", _FN: "@"},
    15: {BASE: "3", _FN: "#"},
    21: {BASE: "4", _FN: "$"},
    25: {BASE: "5", _FN: "%"},
    31: {BASE: "6", _FN: "^"},
    35: {BASE: "7", _FN: "&"},
    41: {BASE: "8", _FN: "*"},
    45: {BASE: "9", _FN: "("},
    51: {BASE: "0", _FN: ")"},
    55: {BASE: "-", _FN: "_"},
    61: {BASE: "=", _FN: "+"},
    65: {BASE: "\x08", _FN: "\x08"},  # del
    # row 2 --------------------------------------------------------------
    2: {BASE: "KEY_TAB", _FN: "KEY_TAB"},
    6: {BASE: "q", _FN: "Q", _CAPS: "Q"},
    12: {BASE: "w", _FN: "W", _CAPS: "W"},
    16: {BASE: "e", _FN: "E", _CAPS: "E"},
    22: {BASE: "r", _FN: "R", _CAPS: "R"},
    26: {BASE: "t", _FN: "T", _CAPS: "T"},
    32: {BASE: "y", _FN: "Y", _CAPS: "Y"},
    36: {BASE: "u", _FN: "U", _CAPS: "U"},
    42: {BASE: "i", _FN: "I", _CAPS: "I"},
    46: {BASE: "o", _FN: "O", _CAPS: "O"},
    52: {BASE: "p", _FN: "P", _CAPS: "P"},
    56: {BASE: "[", _FN: "{"},
    62: {BASE: "]", _FN: "}"},
    66: {BASE: "\\", _FN: "|"},
    # row 3 --------------------------------------------------------------
    13: {BASE: "a", _FN: "A", _CAPS: "A"},
    17: {BASE: "s", _FN: "S", _CAPS: "S"},
    23: {BASE: "d", _FN: "D", _CAPS: "D"},
    27: {BASE: "f", _FN: "F", _CAPS: "F"},
    33: {BASE: "g", _FN: "G", _CAPS: "G"},
    37: {BASE: "h", _FN: "H", _CAPS: "H"},
    43: {BASE: "j", _FN: "J", _CAPS: "J"},
    47: {BASE: "k", _FN: "K", _CAPS: "K"},
    53: {BASE: "l", _FN: "L", _CAPS: "L"},
    57: {BASE: "KEY_UP", _FN: ";"},
    63: {BASE: "'", _FN: '"'},
    67: {BASE: "\n", _FN: "\n"},  # enter
    # row 4 --------------------------------------------------------------
    18: {BASE: "z", _FN: "Z", _CAPS: "Z"},
    24: {BASE: "x", _FN: "X", _CAPS: "X"},
    28: {BASE: "c", _FN: "C", _CAPS: "C"},
    34: {BASE: "v", _FN: "V", _CAPS: "V"},
    38: {BASE: "b", _FN: "B", _CAPS: "B"},
    44: {BASE: "n", _FN: "N", _CAPS: "N"},
    48: {BASE: "m", _FN: "M", _CAPS: "M"},
    54: {BASE: "KEY_LEFT", _FN: ","},
    58: {BASE: "KEY_DOWN", _FN: "."},
    64: {BASE: "KEY_RIGHT", _FN: "/"},
    68: {BASE: " ", _FN: " "},  # space
}

# -------------------------------------------------------- #
#                           Code                           #
# -------------------------------------------------------- #


def get_keyboard():
    """
    Constructs a keyboard class specific to the hardware(tca8418) and wiring of
    the keyboard found in cardputer adv.

    Implement similar constructor functions if this OS is implemented to other hardware.

    Recommended to construct it once in main.py of micropython and pass it down
    the stack where needed.
    """

    # it might be more idiomatic to define default keymap as an uppercase module
    # variable at the top, but if I do that it will be kept in memory the whole
    # lifetime of the device, even if another keymap is set for the keyboard. So
    # I define it in here as a local variable, so if user changes

    # How to handle different apps different keymaps
    # best seems like module variable keymap
    # and decoder as an argument or attr
    # so decoder can be changed if needed
    #
    # orr, set keymap can return a different self copy
    # idkkk?
    # orrr the user can handle their own decoding??
