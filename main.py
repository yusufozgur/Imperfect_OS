"""Read a keyboard attached to a TCA8418 chip and print every key press.

How this works, in short:

The TCA8418 is a small chip that sits between the physical keyboard and the
ESP32. It watches all the keys by itself and remembers what happened in a
short list (up to 10 items, oldest first). It also has a spare wire, the
alert wire, that it tugs on the moment something lands in that list. We wire
that up, so instead of asking "anything new?" on a timer we simply sleep
until the chip wakes us.

Sleeping rather than polling means we touch the I2C bus only when someone is
actually typing, and it leaves the processor free for other jobs. Those other
jobs are why everything here is async: `asyncio` lets a display refresh or a
radio share the same processor while we wait.

We only print raw numbers here. Turning key number 13 into the letter "a" is
a separate job for another day.

When this goes wrong
--------------------

Waiting for a wire is less forgiving than asking on a timer, and every way it
breaks looks the same from the outside: a keyboard that has gone quiet. The
four causes, and how each is handled:

1. If PIN_INT is not the alert wire. Then the wire we watch never dips, and we
   wait forever on the very first key. Caught at startup in `_set_up_chip`,
   which refuses to continue if the wire is not resting high.

2. T`If the chip is still holding the wire down from an event we never read. It
   cannot dip a wire that is already low, so no further key would ever reach
   us. `_set_up_chip` empties the list and lowers the flags before switching
   the alert on, so we always begin from rest.

3. If A key lands in the gap between our last read and lowering the flags. There
   is no fresh dip for it, so nothing wakes us and it sits in the list behind
   every key typed afterwards. `wait_for_events` handles this by always
   reading before it sleeps, never the other way round.

4. If the handler in `_on_alert` tries to do too much. Interrupt handlers cannot
   claim memory, so anything beyond raising a flag risks failing at a moment
   when nothing can usefully report the failure. It stays one line.

A note on MicroPython: it has no async generators, so `wait_for_events` hands
back a list rather than yielding events one at a time. Writing it the natural
way compiles without complaint and then fails at the `async for`.

There is a fifth we do not handle: if the chip stops tugging the wire for a
reason outside this list, nothing here ever notices. A polling loop would have
no such state to get stuck in. A timeout on the wait, falling back to a plain
read, would close that off if this ever needs to be dependable rather than
merely correct.

Datasheet: https://www.ti.com/lit/ds/symlink/tca8418.pdf
"""

import asyncio

from machine import Pin, SoftI2C


# --------------------------------------------------------------------------
# Wiring
# --------------------------------------------------------------------------
# We talk to the chip over I2C, a two-wire bus that several devices can share.
# Each device has an address so everyone knows who is being spoken to. This
# chip's address is always 0x34 and cannot be changed.
ADDR: int = 0x34

# Which ESP32 pins the two I2C wires go to. These match the M5Stack Cardputer
# ADV; change them if your board is wired differently.
PIN_SDA: int = 8  # data wire
PIN_SCL: int = 9  # clock wire
I2C_FREQ: int = 400_000  # 400 kHz, the fastest speed this chip supports

# The third wire: the chip's alert/Interrupt wire, which it pulls down to say "a
# key was pressed!". The Cardputer ADV wires it to GPIO 11. `Keyboard` checks
# this at startup rather than letting a wrong number turn into a program that
# waits forever for a key that already arrived.
PIN_INT: int = 11

# The chip cannot drive the alert wire high again, only let go of it, so the
# ESP32 has to hold it high itself. That is what a pull-up resistor does, and
# it means the wire rests high and dips low to get our attention.
INT_IS_LOW: int = 0


# --------------------------------------------------------------------------
# Registers: the chip's numbered mailboxes
# --------------------------------------------------------------------------
# The chip is a row of numbered mailboxes called registers: write a byte into
# one to make the chip do something, read one to find out what it knows.

REG_CONFIG: int = 0x01  # what to watch for, and how to report it
REG_FLAGS: int = 0x02  # "why am I trying to get your attention?"
REG_EVENT_COUNT: int = 0x03  # how many key events are waiting
REG_EVENT: int = 0x04  # read this to take the oldest event off the list

REG_ROWS_ARE_KEYPAD: int = 0x1D  # which pins are keyboard rows
REG_COLS_ARE_KEYPAD: int = 0x1E  # which pins are keyboard columns 0-7
REG_EXTRA_COLS_ARE_KEYPAD: int = 0x1F  # which pins are keyboard columns 8-9

REG_ROWS_REPORT_GPIO: int = 0x20  # should leftover row pins report changes too?
REG_COLS_REPORT_GPIO: int = 0x21  # same question for columns 0-7
REG_EXTRA_COLS_REPORT_GPIO: int = 0x22  # same question for columns 8-9


# --------------------------------------------------------------------------
# The values we write into those registers
# --------------------------------------------------------------------------
# Most of these are bitmasks: one bit per pin, per flag, or per setting.

# The config register: we turn on exactly one bit, the one that tells the chip
# to tug the alert wire whenever a key event joins the list.
#
#   bit  name             turning it on would...             what we do
#   ---  ---------------  ---------------------------------  ----------------------
#   7    auto-increment   read several registers in one go   off: we read one at a time
#   6    GPI event mode   add pin changes to the event list  off: only key presses
#   5    overflow mode    when full, drop newest not oldest  off: our list never fills
#   4    interrupt style  hold the alert wire down until     off: see below
#                         the flags are cleared, rather
#                         than releasing and tugging again
#   3    alert: overflow  alert when the list fills up       off
#   2    alert: lock      alert on the keypad-lock feature   off: we don't use it
#   1    alert: pins      alert when a spare pin changes     off: only key presses
#   0    alert: keypress  alert when a key event arrives     ON: this is the point
#
# Bit 4 stays off on purpose. With it off, a key that arrives while we are
# busy reading makes the chip let go of the wire and tug it again, which is a
# fresh nudge we can notice. With it on, the wire would stay down the whole
# time and that second key would never nudge us at all.
CONFIG_ALERT_ON_KEYPRESS: int = 0b0000_0001

# The chip has 18 pins, each either part of the keyboard grid or a
# general-purpose pin. It starts up with every pin general-purpose, watching
# nothing at all, so these writes are what actually switch the keyboard on.
# One bit per pin, and a 1 means "this one is part of the keyboard".
ALL_ROWS: int = 0b1111_1111  # all 8 rows
ALL_COLS: int = 0b1111_1111  # all 8 of columns 0-7
NO_EXTRA_COLS: int = 0b0000_0000  # columns 8 and 9 are not wired up on this board

# Leftover general-purpose pins can report their changes into the very list we
# read key presses from, where they would look like phantom presses. Zero says
# "no thanks".
REPORT_NOTHING: int = 0b0000_0000

# The chip raises five little flags to explain why it wants attention, and
# writing a 1 to a flag is how you lower it again. Lowering them is also what
# makes the chip let go of the alert wire.
CLEAR_ALL_FLAGS: int = 0b0001_1111

# Only the bottom four bits of the event-count register are the count. The
# rest belong to a keypad-locking feature we don't use.
EVENT_COUNT_BITS: int = 0b0000_1111

# The chip can only remember 10 events, so a loop that reads more than that
# has gone wrong somewhere and should give up rather than spin forever.
MAX_READS: int = 12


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


class WrongAlertPin(Exception):
    """PIN_INT is not the wire the chip is actually tugging on."""


class Keyboard:
    """Sets up the TCA8418 chip and hands back key events."""

    def __init__(self, addr: int = ADDR) -> None:
        self.addr = addr

        # The Cardputer ADV always wires the keyboard to the same pins, so the
        # bus is set up here rather than being handed in from outside.
        self.i2c = SoftI2C(scl=Pin(PIN_SCL), sda=Pin(PIN_SDA), freq=I2C_FREQ)
        self.int_pin = Pin(PIN_INT, Pin.IN, Pin.PULL_UP)

        # A one-byte scratch buffer, reused for every write. A fresh one per
        # write would slowly clutter the ESP32's small memory.
        self._one_byte = bytearray(1)

        # How the interrupt hands control back to ordinary code. A plain
        # `asyncio.Event` is the obvious choice and the wrong one: setting it
        # from an interrupt can corrupt asyncio's bookkeeping. ThreadSafeFlag
        # exists for exactly this, and is the only asyncio object documented
        # as safe to touch from an interrupt.
        self._alerted = asyncio.ThreadSafeFlag()

        self._set_up_chip()

    # -- talking to the chip ------------------------------------------------

    def _write(self, register: int, value: int) -> None:
        """Put a byte into one of the chip's registers."""
        self._one_byte[0] = value
        self.i2c.writeto_mem(self.addr, register, self._one_byte)

    def _read(self, register: int) -> int:
        """Take a byte out of one of the chip's registers."""
        return self.i2c.readfrom_mem(self.addr, register, 1)[0]

    # -- getting started ----------------------------------------------------

    def _set_up_chip(self) -> None:
        """Prepare the chip. Skip this and it reports nothing, forever."""
        # Step 1: say which pins make up the keyboard grid.
        self._write(REG_ROWS_ARE_KEYPAD, ALL_ROWS)
        self._write(REG_COLS_ARE_KEYPAD, ALL_COLS)
        self._write(REG_EXTRA_COLS_ARE_KEYPAD, NO_EXTRA_COLS)

        # Step 2: keep leftover pins quiet so they don't add entries to the
        # list we are about to read.
        self._write(REG_ROWS_REPORT_GPIO, REPORT_NOTHING)
        self._write(REG_COLS_REPORT_GPIO, REPORT_NOTHING)
        self._write(REG_EXTRA_COLS_REPORT_GPIO, REPORT_NOTHING)

        # Step 3: throw away anything already waiting, which also lowers the
        # flags and makes the chip let go of the alert wire. The chip keeps
        # running when the ESP32 restarts, so it may still hold older key
        # presses, and we want the wire resting high before we check it.
        self.discard_old_events()

        # Step 4: ask the chip to start tugging the alert wire.
        self._write(REG_CONFIG, CONFIG_ALERT_ON_KEYPRESS)

        # Step 5: make sure PIN_INT is the wire the chip is holding. With
        # nothing waiting, it should be resting high. If it reads low, the pin
        # number is almost certainly wrong and every later wait would simply
        # never end, which is a miserable thing to debug.
        if self.int_pin.value() == INT_IS_LOW:
            raise WrongAlertPin(
                "pin {} is low with no key events waiting; it is probably not "
                "the chip's alert wire. Check PIN_INT against the board "
                "schematic.".format(PIN_INT)
            )

        # Step 6: from here on, a falling edge on that wire wakes us up.
        self.int_pin.irq(handler=self._on_alert, trigger=Pin.IRQ_FALLING)

    def stop(self) -> None:
        """Detach the interrupt and ask the chip to stop tugging the wire."""
        self.int_pin.irq(handler=None)
        self._write(REG_CONFIG, 0)

    # -- the interrupt ------------------------------------------------------

    def _on_alert(self, pin: Pin) -> None:
        """Runs the instant the wire goes low, interrupting whatever ran.

        This has to stay tiny. Interrupt handlers cannot claim new memory, so
        no lists, no strings, no `print`, and certainly no I2C, which is slow
        and needs the bus to itself. All we do is raise a flag; the real work
        happens back in `wait_for_events` a moment later.
        """
        self._alerted.set()

    # -- everyday use -------------------------------------------------------

    def events_waiting(self) -> int:
        """How many events the chip is holding for us, 0 to 10."""
        return self._read(REG_EVENT_COUNT) & EVENT_COUNT_BITS

    def read_events(self) -> list:
        """Collect every waiting event, oldest first, as a list of bytes.

        Each read takes one event off the chip's list and slides the next one
        up. Once the list is empty the chip returns 0, and that is our cue to
        stop reading.
        """
        events = []
        for _ in range(MAX_READS):
            event = self._read(REG_EVENT)
            if event == 0:
                break  # nothing left
            events.append(event)

        self._write(REG_FLAGS, CLEAR_ALL_FLAGS)
        return events

    def discard_old_events(self) -> None:
        """Empty the chip's list without looking at what was in it."""
        while self.events_waiting():
            self._read(REG_EVENT)
        self._write(REG_FLAGS, CLEAR_ALL_FLAGS)

    async def wait_for_events(self) -> list:
        """Sleep until keys arrive, then hand over every one of them.

        Use it like this:

            while True:
                for event in await keyboard.wait_for_events():
                    ...

        Reading comes first and sleeping second, which is what keeps us from
        dozing off with keys still waiting. A key that lands in the gap between
        our last read and lowering the flags never makes the wire dip again, so
        no interrupt would ever arrive for it; because we always read before we
        wait, we find it on the next time round instead of leaving it stuck
        behind every key typed afterwards.
        """
        while True:
            events = self.read_events()
            if events:
                return events
            await self._alerted.wait()


# --------------------------------------------------------------------------
# From key numbers to characters
# --------------------------------------------------------------------------
# Everything above deals in key numbers. This half turns "key 13 went down"
# into "the letter a", which needs one more thing the chip cannot tell us:
# which modifier keys are being held at that moment.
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


class KeyPress:
    """One key, already turned into a character, with its modifiers.

    `key` is what the layers resolved to. `mods` is every modifier that was
    active at the time, including the one the character came from, so an app
    can tell ctrl-c from c without consulting the keymap itself.

    A plain class rather than a namedtuple: MicroPython has `collections`, but
    not on every build, and this costs less.
    """

    def __init__(
        self,
        keycode: int,
        key: str | None,
        mods: frozenset,
        pressed: bool,
    ) -> None:
        self.keycode = keycode
        self.key = key
        self.mods = mods
        self.pressed = pressed

    def held(self, mod: str) -> bool:
        """True if that modifier was active for this key."""
        return mod in self.mods

    def __repr__(self) -> str:
        return "KeyPress({!r}, mods={}, {})".format(
            self.key,
            sorted(self.mods) if self.mods else "none",
            "down" if self.pressed else "up",
        )


class Decoder:
    """Turns raw chip events into characters, remembering modifier state.

    The chip reports each key going down and coming up and nothing else; which
    modifiers were held is ours to keep track of, which is the whole job here.

        decoder = Decoder()
        for event in await keyboard.wait_for_events():
            press = decoder.feed(event)
            if press is not None and press.pressed:
                print(press.key)

    `feed` returns None for a modifier key, because pressing fn is not typing
    anything; it only changes what the next key means.
    """

    def __init__(
        self,
        keymap: dict = DEFAULT_KEYMAP,
        modifier_modes: dict | None = None,
    ) -> None:
        self.keymap = keymap

        # Copied rather than used directly, so a caller passing a dict of their
        # own does not have the defaults quietly leak into it, and so the
        # module-level default cannot be edited by accident.
        self.modes = dict(DEFAULT_MODIFIER_MODES)
        if modifier_modes:
            self.modes.update(modifier_modes)

        # Every modifier currently in force, whatever the reason: physically
        # held, locked on, or armed for one key.
        self._active = set()

        # ONESHOT modifiers waiting for their key. Kept apart from `_active`
        # because they are cleared by the next ordinary key press rather than
        # by anything the typist does to the modifier itself.
        self._armed = set()

        # Physically-down oneshot modifiers, so that holding one and typing
        # behaves like an ordinary hold instead of arming and disarming.
        self._held_oneshot = set()

    # -- modifier bookkeeping ---------------------------------------------

    def mode(self, mod: str) -> str:
        """How this modifier behaves. HOLD unless configured otherwise."""
        return self.modes.get(mod, HOLD)

    def _modifier_event(self, mod: str, pressed: bool) -> None:
        """Update state for a modifier going down or coming up."""
        mode = self.mode(mod)

        if mode == LOCK:
            # Only the press does anything; the release is what makes a lock a
            # lock rather than a hold.
            if pressed:
                if mod in self._active:
                    self._active.discard(mod)
                else:
                    self._active.add(mod)
            return

        if mode == ONESHOT:
            if pressed:
                # Arm it, but also note it is down: if the typist holds it and
                # types, the release below should not leave it armed as well.
                self._active.add(mod)
                self._armed.add(mod)
                self._held_oneshot.add(mod)
            else:
                self._held_oneshot.discard(mod)
                if mod not in self._armed:
                    # It was used while held, so releasing ends it outright.
                    self._active.discard(mod)
            return

        # HOLD: active for exactly as long as the key is down.
        if pressed:
            self._active.add(mod)
        else:
            self._active.discard(mod)

    def _spend_armed(self) -> None:
        """Clear the oneshot modifiers that this key press has just used up."""
        for mod in self._armed:
            if mod not in self._held_oneshot:
                self._active.discard(mod)
        self._armed.clear()

    def active(self) -> frozenset:
        """Every modifier in force right now, as a frozenset."""
        return frozenset(self._active)

    # -- resolving a character --------------------------------------------

    def resolve(self, keycode: int, mods: frozenset) -> str | None:
        """Which character this key means with those modifiers held.

        Walks LAYER_ORDER and takes the first active layer that has something
        to say for this key, falling back to the base character. Returns None
        for a key number missing from the keymap, which is what an unmapped
        key on a differently wired board looks like.
        """
        layers = self.keymap.get(keycode)
        if layers is None:
            return None

        # Caps and fn are the one pair that combine rather than compete. Fn
        # does the job shift does elsewhere, and shift undoes caps: with caps
        # locked on, fn-q is a lowercase q, the same as it is on any keyboard
        # with a real shift key. The layer columns can only pick a winner
        # between two modifiers, never blend them, so this case is spelled out
        # here instead. A non-empty caps column is how we tell the keys this
        # applies to (the letters) from the ones it does not: caps never
        # touched the digits, so fn-1 stays an exclamation mark.
        if CAPS in mods and FN in mods and layers[LAYER_CAPS] is not None:
            return layers[LAYER_BASE]

        for mod, index in LAYER_ORDER:
            if mod in mods and layers[index] is not None:
                return layers[index]

        return layers[LAYER_BASE]

    # -- everyday use ------------------------------------------------------

    def feed(self, event: int) -> 'KeyPress | None':
        """Turn one raw event into a KeyPress, or None if it was a modifier."""
        keycode = key_number(event)
        pressed = was_pressed(event)

        mod = MODIFIER_KEYS.get(keycode)
        if mod is not None:
            self._modifier_event(mod, pressed)
            return None

        # Snapshot the modifiers before spending any oneshots, so the KeyPress
        # reports what was in force for this key rather than what is left.
        mods = frozenset(self._active)
        key = self.resolve(keycode, mods)

        if pressed:
            self._spend_armed()

        return KeyPress(keycode, key, mods, pressed)

    def feed_all(self, events: list) -> list:
        """Every KeyPress in a batch of events, modifiers already applied."""
        presses = []
        for event in events:
            press = self.feed(event)
            if press is not None:
                presses.append(press)
        return presses


async def show_keys(keyboard: Keyboard, decoder: Decoder) -> None:
    """Print every key press as it arrives, with its modifiers."""
    print("ready, start typing (ctrl-c to stop)")

    while True:
        for event in await keyboard.wait_for_events():
            press = decoder.feed(event)

            if press is None:
                # A modifier. Nothing was typed, but showing the state makes
                # it obvious whether caps latched and whether a oneshot armed.
                print("modifiers now:", sorted(decoder.active()) or "none")
                continue

            if not press.pressed:
                continue  # only report keys going down

            print("key {} -> {!r}{}".format(
                press.keycode,
                press.key,
                "  with " + "+".join(sorted(press.mods)) if press.mods else "",
            ))


async def showcase() -> None:
    keyboard = Keyboard()
    decoder = Decoder()

    # If 0x34 is missing from this list the chip is not answering and nothing
    # above worked. Check the wiring first.
    print("devices found on the bus:", [hex(a) for a in keyboard.i2c.scan()])

    try:
        # One task today, but this is where a display or a radio would join,
        # and they would all share the processor while the keyboard waits.
        await show_keys(keyboard, decoder)
    finally:
        # Leave the interrupt detached, or a key pressed after we stop would
        # still fire a handler belonging to a program that no longer exists.
        keyboard.stop()


if __name__ == "__main__":
    asyncio.run(showcase())
