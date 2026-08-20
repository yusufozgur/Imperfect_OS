"""A worked example of the driver next door: draw a frame and show it.

Everything the everyday path needs, once each and in order: bring the
panel up, make some colors, draw into the framebuffer, push it to the
glass. Then a small animation, because a moving picture proves the
refresh path works in a way a static one does not.

Run it on the board, having deployed the package:

    mpremote connect auto run src/display/usage.py

or from a REPL, or from the board's main.py:

    from display.usage import showcase
    showcase()

Nothing here is async. The driver is not either: `show()` blocks for the
13ms it takes to clock a frame out, and there is no interrupt to wait on
the way the keyboard has one. `src/showcase.py` is where a display and a
keyboard share the processor.
"""

import time

from display import vga1_16x16
from display.st7789 import cardputer


def draw_frame(screen, x: int) -> None:
    """Draw one frame of the animation, with the box at column `x`."""
    white = screen.color(255, 255, 255)
    grey = screen.color(90, 90, 90)
    red = screen.color(255, 40, 40)

    screen.fb.fill(0)
    screen.fb.rect(0, 0, screen.width, screen.height, grey)

    # The two text sizes, one above the other, so the difference between
    # them is visible rather than described. The 16x16 glyphs are real
    # glyphs from a font module, not the 8x8 ones scaled up: at 15
    # characters per 240-pixel line they are what a heading can afford,
    # and the 8x8 font is what a screenful of detail needs.
    screen.text16(8, 8, "Imperfect_OS", vga1_16x16, white)
    screen.text(8, 32, "{}x{} ST7789".format(screen.width, screen.height), grey)
    screen.fb.fill_rect(x, 70, 24, 24, red)


# The 8x8 font is 8 pixels wide, so a 240-pixel line holds 30 characters
# edge to edge -- but only 28 once the margin is taken off both sides.
# Wrapping at 30 puts the tail of a full line past the right edge, which
# is easy to miss because it only bites on lines that happen to be exactly
# full.
MARGIN = 8

SENTENCE = "A curious fox jumps over the lazy dog, then sits and waits."


def columns_for(screen) -> int:
    """How many 8x8 characters fit on one line, inside the margins."""
    return (screen.width - 2 * MARGIN) // 8


def wrap(text: str, columns: int) -> list:
    """Break `text` into lines of at most `columns` characters.

    Splits on spaces and never mid-word, which is all this needs: there
    is no hyphenation and no word here is longer than a line. A word that
    did exceed `columns` would get a line to itself and overrun it.
    """
    lines = []
    line = ""
    for word in text.split():
        if not line:
            line = word
        elif len(line) + 1 + len(word) <= columns:
            line += " " + word
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def sentence(text: str = SENTENCE) -> None:
    """Fill the screen with one wrapped sentence in the 8x8 font.

    This is the plain `text()` path: framebuf's built-in font, the one
    that comes with the firmware, with no font module involved. Compare
    it against the 16x16 heading in `draw_frame()` to see what the extra
    detail in a real 16x16 glyph buys, and what it costs in characters
    per line.
    """
    screen = cardputer()
    white = screen.color(230, 230, 230)
    grey = screen.color(90, 90, 90)

    screen.fb.fill(0)
    screen.fb.rect(0, 0, screen.width, screen.height, grey)

    columns = columns_for(screen)
    lines = wrap(text, columns)
    # 8 tall plus 4 of leading. Starting 12 down leaves the top border
    # clear rather than crowding it.
    for row, line in enumerate(lines):
        screen.text(MARGIN, 12 + row * 12, line, white)

    screen.text(MARGIN, screen.height - 16,
                "8x8, {} cols, {} lines".format(columns, len(lines)), grey)
    screen.show()
    print("drew {} lines: {}".format(len(lines), lines))


def showcase() -> None:
    """Bring the panel up and slide a box across it."""
    screen = cardputer()
    print("display up: {}x{}, {} byte framebuffer".format(
        screen.width, screen.height, len(screen.buf)))

    # Sixty frames, one box-width apart each time. If the box tears or
    # flickers, the SPI clock is too high for this board: pass a lower
    # `baudrate` to cardputer().
    start = time.ticks_ms()
    frames = 60
    for frame in range(frames):
        draw_frame(screen, 8 + frame * 3)
        screen.show()

    elapsed = time.ticks_diff(time.ticks_ms(), start)
    print("{} frames in {}ms ({}ms each)".format(
        frames, elapsed, elapsed // frames))

    screen.text(8, 110, "done", screen.color(120, 255, 120))
    screen.show()


if __name__ == '__main__':
    # Reached when this file is run directly rather than imported, which
    # is what `mpremote run` does. Importing it as `display.usage` leaves
    # this alone.
    showcase()
