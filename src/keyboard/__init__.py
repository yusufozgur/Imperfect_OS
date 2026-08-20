"""A keyboard on a TCA8418, from wires up to characters.

Four modules, in the order the data flows through them:

    events.py   one event byte, pulled apart. No imports at all.
    chip.py     the I2C driver. Sleeps until a key arrives.
    keymap.py   which key number means what. Fork this for another board.
    decoder.py  key numbers plus modifier state, out come characters.

and one more that is not part of the path the data takes:

    usage.py    a worked example. Run it to watch the keyboard working.

Import from the module you want, not from the package:

    from keyboard.chip import Keyboard
    from keyboard.decoder import Decoder

    keyboard = Keyboard()
    decoder = Decoder()
    while True:
        for event in await keyboard.wait_for_events():
            press = decoder.feed(event)
            if press is not None and press.pressed:
                print(press.key)

This file stays empty of imports on purpose. Re-exporting `Keyboard` here
would be a nicer-looking `from keyboard import Keyboard`, but every import of
any part of the package would then run `chip.py`, and `chip.py` imports
`machine`. That would cost the decoder its one useful property: that it is
pure arithmetic over key numbers, and can be run and tested on a desktop with
no board attached. It would also mean the driver's memory being claimed on a
board that only wanted to look at a keymap.
"""
