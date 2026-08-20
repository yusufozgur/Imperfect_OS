"""Turning key numbers into characters, modifiers and all.

The chip reports each key going down and coming up and nothing else; which
modifiers were held at the time is ours to keep track of, and that is most of
what this file does.

Nothing here touches the hardware, so it can be imported and tested on a
desktop without a keyboard attached.
"""

from .events import key_number, was_pressed
from .keymap import (
    CAPS,
    DEFAULT_KEYMAP,
    DEFAULT_MODIFIER_MODES,
    FN,
    HOLD,
    LAYER_BASE,
    LAYER_CAPS,
    LAYER_ORDER,
    LOCK,
    MODIFIER_KEYS,
    ONESHOT,
)


class KeyPress:
    """One key, already turned into a character, with its modifiers.

    `key` is what the layers resolved to. `mods` is every modifier that was
    active at the time, including the one the character came from, so an app
    can tell ctrl-c from c without consulting the keymap itself.

    A plain class rather than a namedtuple: MicroPython has `collections`, but
    not on every build, and this costs less.
    """

    def __init__(
        self,
        keycode: int,
        key: str | None,
        mods: frozenset,
        pressed: bool,
    ) -> None:
        self.keycode = keycode
        self.key = key
        self.mods = mods
        self.pressed = pressed

    def held(self, mod: str) -> bool:
        """True if that modifier was active for this key."""
        return mod in self.mods

    def __repr__(self) -> str:
        return "KeyPress({!r}, mods={}, {})".format(
            self.key,
            sorted(self.mods) if self.mods else "none",
            "down" if self.pressed else "up",
        )


class Decoder:
    """Turns raw chip events into characters, remembering modifier state.

    The chip reports each key going down and coming up and nothing else; which
    modifiers were held is ours to keep track of, which is the whole job here.

        decoder = Decoder()
        for event in await keyboard.wait_for_events():
            press = decoder.feed(event)
            if press is not None and press.pressed:
                print(press.key)

    `feed` returns None for a modifier key, because pressing fn is not typing
    anything; it only changes what the next key means.

    Both arguments default to the module-level tables, and each one given is
    the complete table for that decoder: `Decoder(modifier_modes={})` is a
    decoder where every modifier, caps included, is held rather than latched.
    """

    def __init__(
        self,
        keymap: dict = DEFAULT_KEYMAP,
        modifier_modes: dict = DEFAULT_MODIFIER_MODES,
    ) -> None:
        self.keymap = keymap

        # `modifier_modes` is the whole configuration: every modifier left out
        # of it is a plain HOLD, so what the call site names is what you get.
        # To keep caps locking while changing something else, say both:
        #
        #     modes = dict(DEFAULT_MODIFIER_MODES)
        #     modes[FN] = ONESHOT
        #     Decoder(modifier_modes=modes)
        #
        # Copied because otherwise every default-built decoder would share the
        # one module-level dict, and a later edit to self.modes would reach
        # across and reconfigure all of them.
        self.modes = dict(modifier_modes)

        # Every modifier currently in force, whatever the reason: physically
        # held, locked on, or armed for one key.
        self._active = set()

        # ONESHOT modifiers waiting for their key. Kept apart from `_active`
        # because they are cleared by the next ordinary key press rather than
        # by anything the typist does to the modifier itself.
        self._armed = set()

        # Physically-down oneshot modifiers, so that holding one and typing
        # behaves like an ordinary hold instead of arming and disarming.
        self._held_oneshot = set()

    # -- modifier bookkeeping ---------------------------------------------

    def mode(self, mod: str) -> str:
        """How this modifier behaves. HOLD unless configured otherwise."""
        return self.modes.get(mod, HOLD)

    def _modifier_event(self, mod: str, pressed: bool) -> None:
        """Update state for a modifier going down or coming up."""
        mode = self.mode(mod)

        if mode == LOCK:
            # Only the press does anything; the release is what makes a lock a
            # lock rather than a hold.
            if pressed:
                if mod in self._active:
                    self._active.discard(mod)
                else:
                    self._active.add(mod)
            return

        if mode == ONESHOT:
            if pressed:
                # Arm it, but also note it is down: if the typist holds it and
                # types, the release below should not leave it armed as well.
                self._active.add(mod)
                self._armed.add(mod)
                self._held_oneshot.add(mod)
            else:
                self._held_oneshot.discard(mod)
                if mod not in self._armed:
                    # It was used while held, so releasing ends it outright.
                    self._active.discard(mod)
            return

        # HOLD: active for exactly as long as the key is down.
        if pressed:
            self._active.add(mod)
        else:
            self._active.discard(mod)

    def _spend_armed(self) -> None:
        """Clear the oneshot modifiers that this key press has just used up."""
        for mod in self._armed:
            if mod not in self._held_oneshot:
                self._active.discard(mod)
        self._armed.clear()

    def active(self) -> frozenset:
        """Every modifier in force right now, as a frozenset."""
        return frozenset(self._active)

    # -- resolving a character --------------------------------------------

    def resolve(self, keycode: int, mods: frozenset) -> str | None:
        """Which character this key means with those modifiers held.

        Walks LAYER_ORDER and takes the first active layer that has something
        to say for this key, falling back to the base character. Returns None
        for a key number missing from the keymap, which is what an unmapped
        key on a differently wired board looks like.
        """
        layers = self.keymap.get(keycode)
        if layers is None:
            return None

        # Caps and fn are the one pair that combine rather than compete. Fn
        # does the job shift does elsewhere, and shift undoes caps: with caps
        # locked on, fn-q is a lowercase q, the same as it is on any keyboard
        # with a real shift key. The layer columns can only pick a winner
        # between two modifiers, never blend them, so this case is spelled out
        # here instead. A non-empty caps column is how we tell the keys this
        # applies to (the letters) from the ones it does not: caps never
        # touched the digits, so fn-1 stays an exclamation mark.
        if CAPS in mods and FN in mods and layers[LAYER_CAPS] is not None:
            return layers[LAYER_BASE]

        for mod, index in LAYER_ORDER:
            if mod in mods and layers[index] is not None:
                return layers[index]

        return layers[LAYER_BASE]

    # -- everyday use ------------------------------------------------------

    def feed(self, event: int) -> 'KeyPress | None':
        """Turn one raw event into a KeyPress, or None if it was a modifier."""
        keycode = key_number(event)
        pressed = was_pressed(event)

        mod = MODIFIER_KEYS.get(keycode)
        if mod is not None:
            self._modifier_event(mod, pressed)
            return None

        # Snapshot the modifiers before spending any oneshots, so the KeyPress
        # reports what was in force for this key rather than what is left.
        mods = frozenset(self._active)
        key = self.resolve(keycode, mods)

        if pressed:
            self._spend_armed()

        return KeyPress(keycode, key, mods, pressed)

    def feed_all(self, events: list) -> list:
        """Every KeyPress in a batch of events, modifiers already applied."""
        presses = []
        for event in events:
            press = self.feed(event)
            if press is not None:
                presses.append(press)
        return presses

