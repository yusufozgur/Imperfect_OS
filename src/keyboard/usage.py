"""A worked example of the rest of this package: print keys as they are typed.

It is here rather than off in an application because it doubles as the
package's documentation. Every part of the everyday path appears once, in the
order you would meet it: set up the chip, sleep until keys arrive, feed each
event to the decoder, and read the characters that come back out.

Run it on the board, having deployed the package:

    mpremote connect auto run src/keyboard/usage.py

or from a REPL, or from the board's main.py:

    import asyncio
    from keyboard.usage import showcase
    asyncio.run(showcase())
"""

import asyncio

from keyboard.chip import Keyboard
from keyboard.decoder import Decoder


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
    """Set up a keyboard and a decoder, and print until interrupted."""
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


if __name__ == '__main__':
    # Reached when this file is run directly rather than imported, which is
    # what `mpremote run` does. Importing it as `keyboard.usage` leaves this
    # alone, so main.py can call showcase() itself without it starting twice.
    asyncio.run(showcase())
