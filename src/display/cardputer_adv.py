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

from display.st7789 import ST7789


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


def cardputer_adv_display(baudrate: int = BAUDRATE, backlight: bool = True) -> ST7789:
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
        landscape=True,
        mirror_x=True,
        is_bgr=True,
        inversion=True,
        xstart=XSTART,
        ystart=YSTART,
    )
    return display
