#!/usr/bin/env python3
"""Copy src/ to the MicroPython board, directory structure and all.

    src/main.py            ->  :main.py
    src/showcase.py        ->  :lib/showcase.py
    src/keyboard/chip.py   ->  :lib/keyboard/chip.py

main.py goes to the root because that is the one path MicroPython cares
about: it is what the board runs at power-on. Everything else goes to /lib,
which is already on the board's sys.path, so `import keyboard` needs no
fiddling with it.

Run it with the board plugged in and nothing else talking to the serial port:

    uv run deploy.py

The board is hard reset at the end, because copying files does not disturb the
program already running: without the reset the old code keeps going and the
deploy appears to have done nothing. Pass --no-reset to leave it alone.
"""

import subprocess
import sys
from pathlib import Path

# Where the code lives here, and where it goes there.
SOURCE = Path("./src")
DEVICE_LIB = "lib"
DEVICE_ENTRY_POINT = "main.py"

# What is worth copying. Anything else under src/ is for us, not the board.
SUFFIXES = ('.py', '.mpy')

# Build leftovers that look like source but are not.
SKIP_DIRS = frozenset(('__pycache__', '.git', '.mypy_cache', '.ruff_cache'))


# --------------------------------------------------------------------------
# Working out what goes where
# --------------------------------------------------------------------------
# All of this is arithmetic on paths. Nothing here touches the serial port, so
# it can be read, and tested, without a board anywhere near it.

def module_name(filename: str) -> str:
    """What `import` would call this file or directory.

        keyboard.py  ->  keyboard
        keyboard     ->  keyboard
    """
    for suffix in SUFFIXES:
        if filename.endswith(suffix):
            return filename[:-len(suffix)]
    return filename


def files_to_copy(root: Path) -> list:
    """Every file under root worth sending, sorted so the log reads in order.

    Where a module has been precompiled, the .mpy wins and its .py stays home.
    Sending both would leave the board silently preferring one of them and you
    guessing which. Nothing here runs mpy-cross; that is a job you do yourself.
    """
    found = []
    for path in sorted(root.rglob('*')):
        relative = path.relative_to(root)
        if not path.is_file() or path.suffix not in SUFFIXES:
            continue
        if any(part.startswith('.') for part in relative.parts):
            continue
        if SKIP_DIRS.intersection(relative.parts):
            continue
        found.append(path)

    precompiled = {path.with_suffix('') for path in found if path.suffix == '.mpy'}
    return [
        path for path in found
        if path.suffix != '.py' or path.with_suffix('') not in precompiled
    ]


def device_path(source: Path, root: Path) -> str:
    """Where one file belongs on the board."""
    relative = source.relative_to(root).as_posix()

    # The entry point, and only the one at the top of src/, goes to the root.
    if module_name(relative) == module_name(DEVICE_ENTRY_POINT):
        return relative

    return '{}/{}'.format(DEVICE_LIB, relative)


def plan_copies(root: Path) -> list:
    """Every (file here, path there) pair this deploy will copy."""
    return [(source, device_path(source, root)) for source in files_to_copy(root)]


def directories_needed(targets: list) -> list:
    """Every directory those targets need, parents first.

    Sorted by depth, so :lib is asked for before :lib/keyboard.
    """
    needed = set()
    for target in targets:
        parent = Path(target).parent
        while parent != Path('.'):
            needed.add(parent.as_posix())
            parent = parent.parent
    return sorted(needed, key=lambda directory: (directory.count('/'), directory))


# --------------------------------------------------------------------------
# Talking to the board
# --------------------------------------------------------------------------
# Three ways to run mpremote, because the three callers want different things
# from a failure: one wants to stop, one wants the output, one does not care.

def run(*args: str) -> None:
    """Run mpremote, letting it print as it goes. Stop the deploy if it fails."""
    finished = _mpremote(args, capture=False)
    if finished.returncode != 0:
        sys.exit(finished.returncode)


def run_quietly(*args: str) -> None:
    """Run mpremote and shrug off a failure, output and all."""
    _mpremote(args, capture=True)


def read_from_board(*args: str) -> str:
    """Run mpremote and hand back what it printed."""
    finished = _mpremote(args, capture=True)
    if finished.returncode != 0:
        print(finished.stderr, end='', file=sys.stderr)
        sys.exit(finished.returncode)
    return finished.stdout


def _mpremote(args: tuple, capture: bool):
    """The one place the command line is actually assembled."""
    try:
        return subprocess.run(
            ['mpremote', 'connect', 'auto'] + list(args),
            capture_output=capture,
            text=True,
        )
    except FileNotFoundError:
        sys.exit("error: mpremote not found on PATH (pip install mpremote)")


# --------------------------------------------------------------------------
# Refusing to deploy underneath a shadow
# --------------------------------------------------------------------------
# sys.path on this board is ['', '.frozen', '/lib'], and that empty string is
# the root directory, searched first. So a leftover /keyboard.py wins over
# everything we are about to write into /lib/keyboard: the board keeps running
# the old copy while every copy below reports success. It is a miserable thing
# to debug and it costs one `ls` to rule out, so we rule it out before writing
# anything rather than after.

def board_root_entries() -> dict:
    """What is sitting at the board's root, as {module name: filename}.

    `mpremote fs ls :` prints a header echoing the command and then one entry
    per line, as a size and a name, with directories marked by a trailing
    slash. Lines not shaped like that are skipped rather than guessed at, so a
    changed output format costs us this check and not the whole deploy.

    Keeping the filename alongside the module name is what lets a clash be
    reported as the file to delete rather than as the module it provides.
    """
    entries = {}
    for line in read_from_board('fs', 'ls', ':').splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0].isdigit():
            entries[module_name(parts[1].rstrip('/'))] = parts[1]
    return entries


def removal_command(filename: str) -> str:
    """The mpremote line that gets rid of one root entry.

    Directories need the recursive flag, and the trailing slash from the
    listing is how we know which ones those are.
    """
    recursive = ' -r' if filename.endswith('/') else ''
    return 'mpremote connect auto fs rm{} :{}'.format(recursive, filename.rstrip('/'))


def refuse_if_shadowed(targets: list) -> None:
    """Stop, with instructions, if the board's root would shadow this deploy."""
    installing = {
        module_name(Path(target).relative_to(DEVICE_LIB).parts[0])
        for target in targets
        if target.startswith(DEVICE_LIB + '/')
    }
    if not installing:
        return

    at_root = board_root_entries()

    # Our own entry point belongs at the root and shadows nothing.
    at_root.pop(module_name(DEVICE_ENTRY_POINT), None)

    clashing = sorted(installing.intersection(at_root))
    if not clashing:
        return

    names = ', '.join(at_root[name].rstrip('/') for name in clashing)
    removals = '\n'.join('    ' + removal_command(at_root[name]) for name in clashing)
    sys.exit(
        "error: the board's root already holds {}.\n"
        "\n"
        "sys.path searches the root before /{}, so `import {}` would find the\n"
        "old copy there and the board would go on running it while every copy\n"
        "below reported success. Remove {} and deploy again:\n"
        "\n{}\n".format(
            names, DEVICE_LIB, clashing[0],
            'them' if len(clashing) > 1 else 'it',
            removals,
        )
    )


# --------------------------------------------------------------------------
# Starting the new code
# --------------------------------------------------------------------------
# Copying files does not disturb what the board is running. mpremote gets its
# work done by interrupting into the raw REPL, and the program that was
# running is left stopped where it stood, with its pins configured, its
# interrupt handlers attached and its old code still in memory. Nothing there
# is the code we just copied. Without the reset below a deploy looks like it
# worked and changes nothing, which is the same shape of afternoon as the
# shadowed-import check above exists to prevent.
#
# A hard reset rather than the soft one. A soft reset re-runs main.py but
# leaves the peripherals exactly as the old program left them: the keyboard
# chip still holding its alert wire down, an I2C transaction half finished, the
# display's pins still driven. Those are the states that produce a board which
# works from a cold boot and not after a deploy, which is a miserable thing to
# chase. Starting from power-on state every time costs a second and rules it
# out.

def restart_board() -> None:
    """Hard reset the board, so it boots into what we just copied.

    Failure is shrugged off rather than stopping the deploy. The board is gone
    the instant it takes the command, so mpremote quite often reports the
    disconnection it caused itself, and treating that as a broken deploy would
    be wrong. The files are already there by this point either way.
    """
    print("resetting the board")
    run_quietly('reset')


# --------------------------------------------------------------------------
# Doing it
# --------------------------------------------------------------------------

def main() -> None:
    if not SOURCE.is_dir():
        sys.exit("error: {} not found".format(SOURCE))

    copies = plan_copies(SOURCE)
    if not copies:
        sys.exit("error: no .py or .mpy files under {}".format(SOURCE))

    targets = [target for _, target in copies]
    refuse_if_shadowed(targets)

    # Directories first. One that already exists makes mkdir fail, which is
    # not worth stopping for, and is the whole reason run_quietly exists.
    for directory in directories_needed(targets):
        run_quietly('fs', 'mkdir', ':' + directory)

    # Then the files, in a single mpremote run. Chaining with `+` keeps this
    # to one connection instead of knocking on the serial port once per file,
    # which is most of the time a deploy takes.
    chained = []
    for source, target in copies:
        print("{} -> :{}".format(source, target))
        chained += ['fs', 'cp', str(source), ':' + target, '+']
    run(*chained[:-1])  # a trailing `+` would leave mpremote waiting for more

    print("copied {} file{}".format(len(copies), '' if len(copies) == 1 else 's'))

    if '--no-reset' in sys.argv:
        print("board left as it is; reset it yourself to run the new code")
    else:
        restart_board()


if __name__ == "__main__":
    main()
