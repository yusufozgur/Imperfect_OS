# st7789.py -- framebuffer-only ST7789 driver.
#
# Derived from:
#   https://github.com/devbis/st7789py_mpy    (original)
#   https://github.com/antirez/ST77xx-pure-MP (rewrite by Salvatore Sanfilippo)
#   us: modify it to only use the framebuffer path, and discard rest.
# Both MIT licensed; this reduction is MIT as well.
#
# Differences from upstream:
#   - The framebuffer is mandatory, not optional. All drawing goes through
#     framebuf's C primitives; nothing is drawn over SPI pixel by pixel.
#   - Direct-to-display primitives (pixel/hline/vline/rect/line/circle/
#     triangle/upscaled_text) are gone: framebuf provides equivalents.
#   - Mono framebuffer mode and the viper converter are gone.
#   - Colors are plain 16-bit ints everywhere (one format, not two).

import time
import framebuf
from micropython import const

# Commands. This driver is MOSI-only; we never read back from the display.
_NORON = b"\x13"
_INVOFF = b"\x20"
_INVON = b"\x21"
_DISPON = b"\x29"
_CASET = b"\x2a"
_RASET = b"\x2b"
_RAMWR = b"\x2c"
_MADCTL = b"\x36"

# MADCTL bits. MV swaps the row/column axes (landscape), MX/MY mirror,
# BGR flips the channel order for panels wired that way.
_MADCTL_MY = const(0x80)
_MADCTL_MX = const(0x40)
_MADCTL_MV = const(0x20)
_MADCTL_BGR = const(0x08)


# The panel bring-up sequence, as (command, data, delay_ms).
#
# Do not trim this down to SLPOUT/COLMOD/DISPON. Those four commands are
# enough to make the controller *accept* pixels, and not enough to make
# the glass *show* them: the power-control, VCOM and gate registers below
# are what actually put drive voltage on the panel. Leave them out and
# you get a lit backlight in front of a permanently black display, with
# every write apparently succeeding.
#
# Values are the st7789py_mpy defaults, which is what this panel was
# verified working with.
_INIT_CMDS = (
    (b"\x11", None, 120),                    # SLPOUT, exit sleep
    (b"\x13", None, 0),                      # NORON, normal display mode
    (b"\xb6", b"\x0a\x82", 0),               # display function control
    (b"\x3a", b"\x55", 10),                  # COLMOD, 16bpp RGB565
    (b"\xb2", b"\x0c\x0c\x00\x33\x33", 0),   # porch control
    (b"\xb7", b"\x35", 0),                   # gate control
    (b"\xbb", b"\x28", 0),                   # VCOMS
    (b"\xc0", b"\x0c", 0),                   # power control 1
    (b"\xc2", b"\x01\xff", 0),               # power control 2
    (b"\xc3", b"\x10", 0),                   # power control 3
    (b"\xc4", b"\x20", 0),                   # power control 4
    (b"\xc6", b"\x0f", 0),                   # VCOM control 1
    (b"\xd0", b"\xa4\xa1", 0),               # power control A
    (b"\xe0", b"\xd0\x00\x02\x07\x0a\x28\x32\x44\x42\x06\x0e\x12\x14\x17", 0),
    (b"\xe1", b"\xd0\x00\x02\x07\x0a\x28\x31\x54\x47\x0e\x1c\x17\x1b\x1e", 0),
    (b"\x21", None, 0),                     # INVON, this panel is IPS
    (b"\x29", None, 120),                   # DISPON
)


class ST7789:
    """An ST7789 panel backed by a full in-RAM RGB565 framebuffer.

    Drawing never touches the SPI bus. You draw into `self.fb`, which is
    a stock `framebuf.FrameBuffer` with all its primitives implemented in
    C, then call `show()` (or `show_rows()`) to transfer the result in a
    single SPI write. This is the opposite tradeoff from the upstream
    driver, which writes straight to display memory to save RAM: here we
    spend `width * height * 2` bytes to make drawing effectively free.

    For a 240x135 panel that buffer is 64,800 bytes, which fits
    comfortably in ESP32-S3 internal SRAM.

    Attributes:
        width: Logical display width in pixels, after rotation.
        height: Logical display height in pixels, after rotation.
        fb: The framebuffer. Draw on this directly.
        buf: The bytes behind `fb`. You rarely need it.
        xstart: Column offset from panel memory to visible area.
        ystart: Row offset from panel memory to visible area.
    """

    def __init__(
        self,
        spi,
        width: int,
        height: int,
        dc,
        cs,
        reset=None,
    ) -> None:
        """Allocate the framebuffer and record the hardware interfaces.

        This does not talk to the display; call `init()` for that. The
        framebuffer is allocated here, as early as possible, because a
        64KB contiguous block gets harder to obtain once the heap has
        fragmented.

        Args:
            spi: A configured `machine.SPI` instance. The display is
                write-only, so MISO is unused.
            width: Logical width in pixels, matching the rotation you
                will pass to `init()`. For a 240x135 panel in landscape
                this is 240.
            height: Logical height in pixels. 135 in the same example.
            reset: `machine.Pin` for hardware reset, or None if the
                panel's reset line is tied high.
            dc: `machine.Pin` for data/command select. Required.
            cs: `machine.Pin` for chip select, or None if the display is
                the only device on the bus.

        Raises:
            MemoryError: If `width * height * 2` bytes are not available.
        """
        self.width = width
        self.height = height
        self.spi = spi
        self.reset = reset
        self.dc = dc
        self.cs = cs
        self.xstart = 0
        self.ystart = 0

        self.buf = bytearray(width * height * 2)
        self.fb = framebuf.FrameBuffer(self.buf, width, height, framebuf.RGB565)

        # Scratch objects for text16(), allocated once. Reusing them
        # keeps the text path free of allocations, which matters when
        # you are drawing every frame.
        self._glyph = bytearray(32)
        self._glyphfb = framebuf.FrameBuffer(self._glyph, 16, 16, framebuf.MONO_HLSB)
        self._palbuf = bytearray(4)
        self._pal = framebuf.FrameBuffer(self._palbuf, 2, 1, framebuf.RGB565)

    # ------------------------------------------------------------------
    # Color
    # ------------------------------------------------------------------

    @staticmethod
    def color(r: int = 0, g: int = 0, b: int = 0) -> int:
        """Pack 8-bit RGB into the 16-bit value this driver uses.

        Every color argument in this class is a value returned from
        here. There is deliberately only one color format, unlike
        upstream, which had one for framebuffer calls and another for
        direct writes.

        The returned value has its bytes swapped relative to plain
        RGB565. This is not a bug: `framebuf` stores RGB565 words in
        native little-endian order, while the ST7789 reads them
        big-endian off the wire. Swapping at color-construction time
        means `show()` can hand the buffer to SPI untouched, with no
        per-frame conversion. If you ever see red and blue behaving
        oddly, look here first.

        Args:
            r: Red, 0-255. The low 3 bits are discarded.
            g: Green, 0-255. The low 2 bits are discarded.
            b: Blue, 0-255. The low 3 bits are discarded.

        Returns:
            A 16-bit int suitable for any color argument in this class
            and for direct `self.fb` calls.
        """
        c = (r & 0xF8) << 8 | (g & 0xFC) << 3 | b >> 3
        return ((c & 0xFF) << 8) | (c >> 8)

    # ------------------------------------------------------------------
    # Low level
    # ------------------------------------------------------------------

    def write(self, command=None, data=None) -> None:
        """Send a command byte and/or a data payload over SPI.

        The DC pin distinguishes the two: low while the command byte
        goes out, high for data. Both arguments are optional, so this
        serves as command-only, data-only, or command-then-data.

        CS is asserted on entry and released only when the transaction
        carried data. That asymmetry is deliberate: a command-only write
        leaves CS low so the payload that follows it lands inside the
        same selection. RAMWR depends on this -- `set_window()` issues it
        with no data and then hands the framebuffer to a second call, and
        the panel abandons the write if CS rises in between.

        Args:
            command: A bytes object holding the command byte, or None.
            data: Payload bytes, or None. A zero-length payload is
                skipped rather than issuing an empty SPI transaction.
        """
        if self.cs:
            self.cs.off()
        if command is not None:
            self.dc.off()
            self.spi.write(command)
        if data is not None:
            self.dc.on()
            if len(data):
                self.spi.write(data)
            if self.cs:
                self.cs.on()

    def set_window(self, x0: int, y0: int, x1: int, y1: int) -> None:
        """Select the destination rectangle for the next pixel write.

        Sets the column and row address ranges, then issues RAMWR so
        that subsequent data bytes land in the chosen rectangle. The
        panel auto-increments, so a single write can fill the whole
        window.

        `xstart`/`ystart` are added automatically: the ST7789's memory
        is laid out for a 240x320 panel, and smaller displays show a
        sub-rectangle of it.

        Args:
            x0: Left column, inclusive, in logical coordinates.
            y0: Top row, inclusive.
            x1: Right column, inclusive. Must be >= x0.
            y1: Bottom row, inclusive. Must be >= y0.

        Note:
            No bounds or ordering checks are performed; this is on the
            hot path. Callers within this class guarantee valid input.
        """
        xs, ys = self.xstart, self.ystart
        x0 += xs
        x1 += xs
        y0 += ys
        y1 += ys
        # CASET/RASET each take two big-endian 16-bit coordinates. The
        # high bytes are not always zero: in landscape the column range
        # runs to xstart + 239, which overflows a single byte.
        self.write(_CASET, bytes((x0 >> 8, x0 & 0xFF, x1 >> 8, x1 & 0xFF)))
        self.write(_RASET, bytes((y0 >> 8, y0 & 0xFF, y1 >> 8, y1 & 0xFF)))
        self.write(_RAMWR)

    def hard_reset(self) -> None:
        """Pulse the reset line, if one was supplied.

        The reset pulse is bracketed by CS: low across the pulse, high
        again afterwards, so the panel starts from a deselected state
        rather than mid-transaction.

        Does nothing to the reset line when `reset` is None, which is
        correct for panels whose reset pin is tied high. Blocks for
        roughly 140ms.
        """
        if self.cs:
            self.cs.off()
        if self.reset:
            self.reset.on()
            time.sleep_ms(10)
            self.reset.off()
            time.sleep_ms(10)
            self.reset.on()
            time.sleep_ms(120)
        if self.cs:
            self.cs.on()

    def init(
        self,
        landscape: bool = False,
        mirror_x: bool = False,
        mirror_y: bool = False,
        is_bgr: bool = False,
        inversion: bool = False,
        xstart: int | None = None,
        ystart: int | None = None,
    ) -> None:
        """Reset and configure the panel, then blank it.

        Must be called once before drawing. Blocks for roughly half a
        second. Finishes by clearing the framebuffer, showing it, and
        turning the display on, so there is no flash of uninitialized
        memory.

        Getting the orientation right is usually trial and error: pick
        `landscape` to match the width/height you constructed with, then
        adjust the mirror flags until the image is the right way up, and
        `xstart`/`ystart` until it sits square in the panel with no
        wrapped edge. If red and blue are swapped, set `is_bgr`. If the
        whole image looks like a photographic negative, toggle
        `inversion` -- many IPS panels need it on.

        Args:
            landscape: Swap the row and column axes (MADCTL MV). Set
                this when you constructed with width > height on a
                natively portrait panel.
            mirror_x: Mirror horizontally (MADCTL MX).
            mirror_y: Mirror vertically (MADCTL MY).
            is_bgr: Panel expects blue-green-red channel order.
            inversion: Enable the panel's color inversion mode.
            xstart: Column offset into panel memory. None leaves the
                current value, which defaults to 0.
            ystart: Row offset into panel memory. None leaves the
                current value.
        """
        if xstart is not None:
            self.xstart = xstart
        if ystart is not None:
            self.ystart = ystart

        self.hard_reset()

        # SLPOUT, COLMOD and the panel power/VCOM/gamma registers, in the
        # order the controller wants them.
        #
        # Sent twice. Once is not always enough: this panel intermittently
        # comes up having swallowed the first pass, leaving the backlight
        # on and the glass black. Upstream carries the same repetition,
        # with the same one-line explanation. A second pass costs about
        # 260ms at startup and nothing thereafter.
        for _ in range(2):
            for command, data, delay in _INIT_CMDS:
                self.write(command, data)
                if delay:
                    time.sleep_ms(delay)

        madctl = 0
        if landscape:
            madctl |= _MADCTL_MV
        if mirror_x:
            madctl |= _MADCTL_MX
        if mirror_y:
            madctl |= _MADCTL_MY
        if is_bgr:
            madctl |= _MADCTL_BGR
        self.write(_MADCTL, bytes([madctl]))

        self.write(_INVON if inversion else _INVOFF)
        time.sleep_ms(10)
        self.write(_NORON)
        time.sleep_ms(10)

        self.fb.fill(0)
        self.show()
        self.write(_DISPON)
        time.sleep_ms(100)

    # ------------------------------------------------------------------
    # Presenting the framebuffer
    # ------------------------------------------------------------------

    def show(self) -> None:
        """Transfer the entire framebuffer to the display.

        One window setup and one SPI write. Cost is bandwidth-bound:
        `width * height * 2` bytes, so about 13ms for a 240x135 panel at
        40MHz, or 8ms at 62.5MHz. Call once per frame, after all
        drawing.
        """
        self.set_window(0, 0, self.width - 1, self.height - 1)
        self.write(None, self.buf)

    def show_rows(self, y0: int, y1: int) -> None:
        """Transfer only rows `y0` through `y1` inclusive.

        Rows are contiguous in the framebuffer, so a horizontal band is
        a plain memoryview slice with no copying. This is the cheap way
        to update part of the screen: refreshing one 16-pixel text line
        on a 240-wide display moves 7.7KB instead of 64.8KB.

        There is no column-limited equivalent, because a sub-rectangle
        is not contiguous and would need a per-row loop, giving up most
        of the benefit.

        Args:
            y0: First row to send. Clamped to 0.
            y1: Last row to send, inclusive. Clamped to height - 1.

        Returns:
            None. Returns early without touching the bus if the range is
            empty after clamping.
        """
        if y0 < 0:
            y0 = 0
        if y1 >= self.height:
            y1 = self.height - 1
        if y1 < y0:
            return
        stride = self.width * 2
        self.set_window(0, y0, self.width - 1, y1)
        self.write(None, memoryview(self.buf)[y0 * stride : (y1 + 1) * stride])

    # ------------------------------------------------------------------
    # Text
    # ------------------------------------------------------------------

    def text(
        self, x: int, y: int, txt: str, fgcolor: int, bgcolor: int | None = None
    ) -> None:
        """Draw 8x8 text using framebuf's built-in font.

        Nothing reaches the display until you call `show()`.

        Args:
            x: Left edge of the first character.
            y: Top edge of the text.
            txt: The string to draw. Only ASCII is supported by the
                builtin font.
            fgcolor: Glyph color, from `color()`.
            bgcolor: Background color, or None to draw the glyphs over
                whatever is already in the framebuffer.
        """
        if bgcolor is not None:
            self.fb.fill_rect(x, y, 8 * len(txt), 8, bgcolor)
        self.fb.text(txt, x, y, fgcolor)

    def text16(
        self, x: int, y: int, txt: str, font, fgcolor: int, bgcolor: int | None = None
    ) -> None:
        """Draw 16x16 text from a bitmap font module.

        These are real 16x16 glyphs, not the 8x8 builtin scaled up, so
        they carry genuine extra detail. Rendering goes through
        `framebuf.blit` with a two-entry palette, which means the
        mono-to-color expansion runs in C rather than a Python loop --
        roughly a millisecond for a full line of text.

        Characters outside the font's range are skipped, but still
        advance the cursor, so column alignment survives.

        Args:
            x: Left edge of the first character.
            y: Top edge of the text.
            txt: The string to draw.
            font: A font module in the russhughes st7789_mpy bitmap
                layout: a `FONT` bytes object, `FIRST` and `LAST`
                character codes, 32 bytes per glyph, 2 bytes per row,
                most significant bit leftmost.
            fgcolor: Glyph color, from `color()`.
            bgcolor: Background color, or None for transparency, which
                leaves existing framebuffer content visible behind the
                glyphs.

        Note:
            Requires a MicroPython build whose `framebuf.blit` accepts a
            palette argument. If yours raises TypeError, expand the
            glyph by hand instead.
        """
        first, last, data = font.FIRST, font.LAST, font.FONT
        glyph, gfb, pal = self._glyph, self._glyphfb, self._pal

        pal.pixel(1, 0, fgcolor)
        if bgcolor is None:
            key = 0  # colorkey: skip background pixels entirely
        else:
            key = -1  # no transparency
            pal.pixel(0, 0, bgcolor)

        for ch in txt:
            c = ord(ch)
            # LAST is inclusive: vga1_16x16 declares 0x20 to 0x7f and
            # ships 96 glyphs, so an exclusive bound would drop the last
            # one.
            if first <= c <= last:
                off = (c - first) * 32
                glyph[:] = data[off : off + 32]
                self.fb.blit(gfb, x, y, key, pal)
            x += 16

    # ------------------------------------------------------------------
    # Images
    # ------------------------------------------------------------------

    def image(self, x: int, y: int, filename: str) -> None:
        """Load a raw RGB565 image file into the framebuffer.

        Reads one row at a time into a small scratch buffer, so memory
        use does not scale with image size. Rows falling outside the
        display are skipped and rows overhanging the right edge are
        truncated, so a misplaced image clips rather than corrupting the
        buffer.

        Call `show()` afterwards to make it visible.

        Args:
            x: Left edge of the image.
            y: Top edge of the image.
            filename: Path to a `.565` file: a four-byte big-endian
                width and height header, then `width * height` 16-bit
                pixels. Upstream's `pngto565` tool produces these.

        Returns:
            None. Prints a warning and returns if the file cannot be
            opened, on the theory that a missing decoration should not
            take down the application.
        """
        try:
            f = open(filename, "rb")
        except OSError:
            print("image: cannot open", filename)
            return
        try:
            hdr = f.read(4)
            w = (hdr[0] << 8) | hdr[1]
            h = (hdr[2] << 8) | hdr[3]
            row = bytearray(w * 2)
            stride = self.width * 2
            mv = memoryview(self.buf)
            for j in range(h):
                if f.readinto(row) == 0:
                    break
                dy = y + j
                if dy < 0 or dy >= self.height:
                    continue
                start = dy * stride + x * 2
                n = min(w * 2, stride - x * 2)
                if n > 0:
                    mv[start : start + n] = row[:n]
        finally:
            f.close()


# ----------------------------------------------------------------------
# Wiring
# ----------------------------------------------------------------------
# Everything below is about one board rather than about the chip. The
# class above works with any ST7789 on any pins; `cardputer()` is the one
# set of numbers this project runs on, kept here so there is a single
# file to copy when the driver moves to another project.
#
# M5Stack Cardputer-Adv: a 240x135 ST7789V2 mounted landscape. The panel
# sits in the middle of the controller's 240x320 memory, which is what
# XSTART/YSTART correct for. If the image is off by a few pixels, or a
# strip of the far edge has wrapped around to the near one, these two
# numbers are what to nudge.

WIDTH: int = 240
HEIGHT: int = 135

PIN_SCK: int = 36  # SPI clock
PIN_MOSI: int = 35  # SPI data, board to panel; the panel never answers
PIN_DC: int = 34  # data/command select
PIN_CS: int = 37  # chip select
PIN_RST: int = 33  # panel reset; active low
PIN_BL: int = 38  # backlight; high is on. None if yours is tied on.

# 40MHz is a full frame in about 13ms and is what every Cardputer panel
# manages. Faster works on some boards and produces sparkling pixels on
# others, so it is not the default.
BAUDRATE: int = 40_000_000

# The offsets into the controller's memory for this panel in landscape.
XSTART: int = 40
YSTART: int = 53


def cardputer(baudrate: int = BAUDRATE, backlight: bool = True) -> ST7789:
    """Build and initialize the Cardputer-Adv's panel, ready to draw on.

    The one call an application should need. It sets up the SPI bus,
    allocates the framebuffer, sends the init sequence, and leaves the
    screen black with the backlight on.

    Args:
        baudrate: SPI clock in Hz. Lower it if the image shows stray
            pixels.
        backlight: Drive PIN_BL high. Pass False to bring the panel up
            dark and turn it on yourself later.

    Returns:
        An initialized `ST7789`. Draw on its `fb`, then call `show()`.
    """
    from machine import Pin, SPI

    if backlight:
        Pin(PIN_BL, Pin.OUT).on()

    # SPI mode 0 (polarity=0, phase=0), which is what M5GFX configures for
    # this panel. Mode 2 clocks the data out on the wrong edge and the
    # display simply ignores everything.
    spi = SPI(
        1, baudrate=baudrate, polarity=0, phase=0, sck=Pin(PIN_SCK), mosi=Pin(PIN_MOSI)
    )

    display = ST7789(
        spi,
        WIDTH,
        HEIGHT,
        reset=Pin(PIN_RST, Pin.OUT),
        dc=Pin(PIN_DC, Pin.OUT),
        cs=Pin(PIN_CS, Pin.OUT),
    )

    # `inversion` is on because this is an IPS panel: without it every
    # color comes out as its opposite.
    display.init(
        landscape=True, mirror_x=True, is_bgr=True, inversion=True, xstart=XSTART, ystart=YSTART
    )
    return display
