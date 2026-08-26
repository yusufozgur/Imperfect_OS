import asyncio
from keyboard.cardputer_adv import get_decoder, get_keyboard
from display.cardputer_adv import cardputer_adv_display
import gc


async def main():
    keyboard = get_keyboard()
    decoder = get_decoder()
    display = cardputer_adv_display()
    WHITE = display.color(230, 230, 230)
    BLACK = display.color(0, 0, 0)
    while True:
        pressed, keyid = await keyboard.wait_keyevent()
        mapped = decoder.map_key(pressed=pressed, keyid=keyid)

        print(f"{pressed=} {keyid=} {mapped=}")
        display.fb.fill(0)
        display.text(0, 0, f"Key event:", WHITE, BLACK)
        display.text(0, 8 * 1, f"{pressed=}", WHITE, BLACK)
        display.text(0, 8 * 2, f"{keyid=}", WHITE, BLACK)
        display.text(0, 8 * 3, f"{mapped=}", WHITE, BLACK)
        display.show()


asyncio.run(main())
