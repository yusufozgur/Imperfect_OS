"""The screen, from SPI bytes up to text on the glass.

Three modules:

    st7789.py       the driver, and the Cardputer's wiring. One file on
                    purpose: it is a fork of someone else's code, and a
                    fork is far easier to carry forward, and to hand
                    back, when it is one file to diff rather than a
                    package to unpick.
    vga1_16x16.py   a 16x16 bitmap font, vendored from st7789_mpy under
                    its upstream name and untouched, so refreshing it is
                    a copy rather than a merge. Only `text16()` reads it;
                    `text()` uses the 8x8 font built into the firmware.
    usage.py        a worked example. Run it to see the panel light up.

Import from the module, not from the package:

    from display.st7789 import cardputer

    screen = cardputer()
    RED = screen.color(255, 0, 0)
    screen.text(10, 10, "hello", RED)
    screen.show()

Nothing is re-exported here, for the same reason `keyboard/__init__.py`
re-exports nothing: `st7789.py` allocates a 65KB framebuffer and reaches
for `machine`, and neither should happen merely because something
somewhere said `import display`.
"""
