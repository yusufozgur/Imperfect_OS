# Imperfect_OS

MicroPython experiments for an ESP32 (`micropython-v1.28.0-esp32-ESP32_GENERIC`).

## Getting the code onto the board

The board needs MicroPython on it before any of this project will run. Two ways
to get it there:

- **Flash the firmware directly.** Grab the
  `micropython-v1.28.0-esp32-ESP32_GENERIC` build and write it to the ESP32 with
  `esptool`, so MicroPython is what the board boots.
- **Flash the `.bin` through the bmorcelli launcher.** If the board is already
  running the launcher, MicroPython can be installed as a `.bin` payload and
  started from the launcher menu instead of replacing it.

Either way the end state is the same: a board sitting at a MicroPython REPL over
serial.

Only once that is true does `deploy.py` become useful — it does not flash
anything. It sends this project's own files from `src/` to the MicroPython
filesystem over the serial port (`main.py` to the root, everything else to
`/lib`):

```sh
uv run deploy.py
```

It hard resets the board when it is done, so the code you just copied is what
runs. Pass `--no-reset` to keep whatever is running alive.

## Type stubs

`typings/` holds editor-only MicroPython stubs and is git-ignored. Recreate it with:

```sh
uv pip install --target typings micropython-esp32-stubs==1.28.0.*
```

This pulls in `micropython-stdlib-stubs` as a dependency (currently
`micropython_esp32_stubs-1.28.0.post4` + `micropython_stdlib_stubs-1.28.0.post6`).
Match the version to the firmware running on the board.

## REPL

Drop into the board's REPL with:

```sh
uv run mpremote repl
```

## What is on the board

- `src/keyboard/` — the TCA8418 keyboard, wires up to characters.
- `src/display/` — the 240x135 ST7789 panel. `st7789.py` is deliberately one
  file: it is a fork of
  [antirez/ST77xx-pure-MP](https://github.com/antirez/ST77xx-pure-MP) (MIT),
  reduced to a framebuffer-only driver, with the Cardputer's pins at the
  bottom.
- `src/showcase.py` — both at once: type, and it appears on the panel. This is
  what `main.py` starts.

Each package also has a `usage.py` that exercises it alone:

```sh
uv run mpremote connect auto run src/display/usage.py
```
