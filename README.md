# Imperfect_OS

MicroPython experiments for an ESP32 (`micropython-v1.28.0-esp32-ESP32_GENERIC`).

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
