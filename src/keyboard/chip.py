"""Talk to the TCA8418 chip the keyboard is wired to.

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

This module deals only in key numbers. Turning key number 13 into the letter
"a" is `decoder.py`, next door, which is where the modifier keys are handled
too.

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
