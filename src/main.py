"""What the board runs at power-on.

Deliberately thin. MicroPython runs `/main.py` and nothing else, so this file
is the one path that cannot move; keeping it to an import and a call means
whatever it starts can be swapped without touching the board's entry point.
"""

import asyncio

from keyboard.usage import showcase

asyncio.run(showcase())
