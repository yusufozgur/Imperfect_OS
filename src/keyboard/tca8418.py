"""
Library for setting up tca8418 chip in cardputer adv as a keypad, and
communicating with it using an async api that makes use of the interrupt system.

We used async as ImperfectOS aims to be an async native OS.

We use interrupts as we hope to be as energy efficient as possible.
"""

from machine import Pin, SoftI2C
import asyncio

# -------------------------------------------------------- #
#                  TCA8418 Keypad Scanner                  #
# -------------------------------------------------------- #

# Datasheet: https://www.ti.com/lit/ds/symlink/tca8418.pdf or you can find in in
# this repo at datasheets/

# throw error if we read more than this amount, as this indicates FIFO cant be
# cleared should be more than 10, the maximum size of FIFO stack
MAX_READS: int = 50

# ------------ Registers and Register Settings ----------- #

# List of registers is at section 8.6.1 Table 9

# Configuration register
# Purpose of each bit 0-7 is written at section 8.6.2.1
REG_CFG = 0x01
# Interrupt status register
REG_INT_STAT: int = 0x02
# read this to take the oldest event off the list, when read it popped, returned and removed from stack
REG_KEY_EVENT_A: int = 0x04


# ------------------------- Code ------------------------- #


class Keyboard:
    def __init__(
        self,
        I2C_ADDRESS: int,
        PIN_SDA: int,  # data wire
        PIN_SCL: int,  # clock wire
        I2C_FREQ: int,
        PIN_INT: int,  # Interrupt wire, alerts that a new key event has arrived
    ):

        self._i2c_addr = I2C_ADDRESS
        self._i2c = SoftI2C(scl=Pin(PIN_SCL), sda=Pin(PIN_SDA), freq=I2C_FREQ)

        # interrupt pin
        # we connect it to an internal pull up  resistor, no signal is high, and
        # it gets set low when there is signal, interrupt activation
        self._int_pin = Pin(PIN_INT, Pin.IN, Pin.PULL_UP)

        # Single byte buffers are allocated here and reused, instead of repeated
        # allocations which clutter the memory
        self._write_buffer = bytearray(1)
        self._read_buffer = bytearray(1)

        self._async_interrupt_flag = asyncio.ThreadSafeFlag()

        self._chip_setup()

    # ----------------------- Main API ----------------------- #

    async def wait_keyevent(self) -> tuple[bool, int]:
        while True:
            keyevent = self._read(REG_KEY_EVENT_A)
            if keyevent:  # nonzero: real key event, zero: fifo is empty
                return self.separate_keyevent(keyevent)
            else:
                # FIFO empty. clear interrupt
                self.clear_interrupt()
                # check if an event arrived in while the interrupt is being reset
                keyevent = self._read(REG_KEY_EVENT_A)
                if keyevent:
                    return self.separate_keyevent(keyevent)

                await self._async_interrupt_flag.wait()

    # ------------------ chip communication ------------------ #
    def _write(self, register: int, value: int) -> None:
        """Put a byte into one of the chip's registers."""
        self._write_buffer[0] = value
        self._i2c.writeto_mem(self._i2c_addr, register, self._write_buffer)

    def _read(self, register: int) -> int:
        """Take a byte out of one of the chip's registers."""
        self._i2c.readfrom_mem_into(self._i2c_addr, register, self._read_buffer)
        return self._read_buffer[0]

    # ---------------------- Chip setup ---------------------- #

    def _chip_setup(self):
        """This chip requires setup, otherwise no event reports are made by the
        chip"""

        self._setup_keypad()
        self._setup_clear_FIFO()
        self._setup_interrupt_behaviour()

    def _setup_keypad(self):

        # ---------- Registers: Keypad vs GPIO selection --------- #
        # There are 18 GPIO pins in the chip. They can be used either as a
        # keypad matrix, resulting in a keypad of maximum 80 keys. Or they can
        # be used as GPI(General Purpose Input) buttons. One can also setup the
        # chip such that a combination of both keypad and GPI mods are used. See
        # the datasheet for more information.
        # Anyways, this flexibility means that we need to choose the role of
        # each pin during setup, so they would be either activated to be used as
        # part of the keyboard/keypad, eventually participating their key events
        # to FIFO, or deactivated and excluded from FIFO.

        # Set key mode: Key scan vs GPIO
        REG_KP_GPIO1: int = 0x1D  # row7-row0
        REG_KP_GPIO2: int = 0x1E  # col7-col0
        REG_KP_GPIO3: int = 0x1F  # col8,9
        # 0: gpio mode(default)
        # 1: key scan mode
        self._write(REG_KP_GPIO1, 0b1111_1111)  # rows0-7(all)
        self._write(REG_KP_GPIO2, 0b1111_1111)  # columns 0-7
        self._write(
            REG_KP_GPIO3, 0b0000_0000
        )  # columns 8 and 9 are not wired up on this board

        # Here we couldve set GPI_EM1 and GPI_EM2 to full 0s from an abundance
        # of caution, but I will trust the datasheet that setting their mode to
        # key scan will be enough.
        # But for columns 8,9, even though the default values for bits are 0, we
        # cannot be sure that the board doesnt have a previous configuration
        # from a previous firmware from before a soft boot, so we set them to 0
        # from an abundance of caution
        REG_GPI_EM3: int = 0x22  # columns 8-9: dont participate to FIFO as GPI events
        # 0: not part of FIFO for GPI
        self._write(REG_GPI_EM3, 0b0000_0000)

    def _setup_clear_FIFO(self):
        # Clear FIFO if it has old events from a soft reboot
        if self.FIFO_readable():
            self.clear_FIFO()
        self.clear_interrupt()

    def _setup_interrupt_behaviour(self):
        # Setup Configuration register
        # Specifically:
        # - bit 4 is set to 0, keeps interrupt asserted if there are still
        #   pending key presses in the queue, even if host tries to clear the
        #   interrupt
        # - bit 0 is set to 1, assert interrupt when a key event occurs
        self._write(REG_CFG, 0b0000_0001)

        # assert our assumption regarding interrupt wire set to high right now
        INT_IS_LOW: int = 0
        if self._int_pin.value() == INT_IS_LOW:
            assert False, """Interrupt must've read HIGH at this point, as we
                          already setup the chip, and even cleared FIFO and
                          cleared interrupts. This may mean the provided
                          interrupt pin is wrong."""

        # setup interrupt handleer: a falling edge will wake us up.
        def interrupt_handler(pin: Pin):
            # Interrupt handlers cannot do complex stuff like allocations, so
            # instead, we use a ThreadSafeFlag provided by micropython's async
            # system to memorize that an interrupt has been received.
            self._async_interrupt_flag.set()

        self._int_pin.irq(handler=interrupt_handler, trigger=Pin.IRQ_FALLING)

    # ---------------------- Public Api ---------------------- #

    def clear_interrupt(self):
        # clears all types of interrupts, unless FIFO queue still has elements
        self._write(REG_INT_STAT, 0b0001_1111)

    def FIFO_readable(self) -> bool:
        """Returns whether there are items in the FIFO stack ready to be read
        and popped."""
        REG_KEY_LCK_EC: int = (
            0x03  # hold the number of events stored in FIFO stack, can be between 0-10.
        )
        EVENT_COUNT_BITS: int = 0b0000_1111  # only the last 4 bits are relevant
        event_counts = self._read(REG_KEY_LCK_EC) & EVENT_COUNT_BITS
        # Although we count event counts, its recommended that we actually just
        # use it as a binary signal to whether keep reading or stop reading, as
        # if we count once and then stop at that count we might miss newer
        # events.
        return bool(event_counts)

    def clear_FIFO(self):
        counter = 0
        while keyevent := self._read(REG_KEY_EVENT_A):  # keyevent==0 means FIFO cleared
            assert counter < 50, (
                "FIFO cannot be cleared at startup, more than 50 events, there should be max 10"
            )
            counter += 1

    def stop(
        self,
    ):
        """Chip stop/exit"""
        # Detach interrupt
        self._int_pin.irq(handler=None)
        # Stop the chip from asserting the interrupt on key event
        self._write(REG_CFG, 0)
        # anything else? Like emptying the fifo? int_stat write?
        # I am not sure how important this stop call is considering that for
        # this OS we will create the keyboard object once and use that for the
        # lifetime of the OS

    # ------------------------- Utils ------------------------ #

    @staticmethod
    def separate_keyevent(keyevent: int) -> tuple[bool, int]:
        # 0: key release/up
        # 1: key press/down
        pressed = bool(0b1000_0000 & keyevent)
        key_id = 0b0111_1111 & keyevent
        return pressed, key_id
