import asyncio
from keyboard.tca8418 import Keypad
from display.cardputer_adv import cardputer_adv_display


async def main():
    keyboard = Keypad(
        I2C_ADDRESS=0x34,
        PIN_SDA=8,
        PIN_SCL=9,
        I2C_FREQ=400_000,
        PIN_INT=11,
    )
    display = cardputer_adv_display()
    white = display.color(230, 230, 230)
    while True:
        pressed, keyid = await keyboard.wait_keyevent()
        print(f"{pressed=} {keyid=}")
        display.text(0, 0, f"Key event: {pressed=} {keyid=}", white)
        display.show()


asyncio.run(main())
