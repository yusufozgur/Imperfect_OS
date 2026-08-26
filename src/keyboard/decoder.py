from ucollections import OrderedDict
from micropython import const

# Instead of error prone str literals, we use const variables, this way its more
# efficient as const are inlined by compiler and it is less error prone as we
# cannot mistype thanks to static analysis tools
MODIFIER_DOWN = const(0)
MODIFIER_UP = const(1)
NON_MODIFIER_DOWN = const(2)
NON_MODIFIER_UP = const(3)

MOMENTARY = const(4)
ACTIVE = const(5)
INACTIVE = const(6)

STICKY = const(7)
ACTIVE_DOWN_UNUSED = const(8)  # held, nothing typed yet
ACTIVE_DOWN_USED = const(9)  # held, already modified something
ACTIVE_UP_ARMED = const(10)  # released, armed for exactly one key

TOGGLED = const(11)
ACTIVE_STILL_DOWN = const(12)
ACTIVE_WENT_UP = const(13)
ACTIVE_DOWN_SECOND_TIME = const(14)

# {behaviour:{(current,event):next}}
# if (current,event) not found in keys, default to keeping current
MODIFIER_STATE_TRANSITIONS = {
    MOMENTARY: {
        (INACTIVE, MODIFIER_DOWN): ACTIVE,
        (ACTIVE, MODIFIER_UP): INACTIVE,
    },
    STICKY: {
        (INACTIVE, MODIFIER_DOWN): ACTIVE_DOWN_UNUSED,
        (ACTIVE_DOWN_UNUSED, NON_MODIFIER_DOWN): ACTIVE_DOWN_USED,
        (ACTIVE_DOWN_UNUSED, MODIFIER_UP): ACTIVE_UP_ARMED,
        (ACTIVE_DOWN_USED, MODIFIER_UP): INACTIVE,
        (ACTIVE_UP_ARMED, NON_MODIFIER_DOWN): INACTIVE,
        # Second tap cancels. Do NOT send this to ACTIVE_DOWN_UNUSED: tapping
        # would re-arm forever and the modifier could never be cleared.
        (ACTIVE_UP_ARMED, MODIFIER_DOWN): ACTIVE_DOWN_USED,
    },
    TOGGLED: {
        (INACTIVE, MODIFIER_DOWN): ACTIVE_STILL_DOWN,
        (ACTIVE_STILL_DOWN, MODIFIER_UP): ACTIVE_WENT_UP,
        (ACTIVE_WENT_UP, MODIFIER_DOWN): ACTIVE_DOWN_SECOND_TIME,
        (ACTIVE_DOWN_SECOND_TIME, MODIFIER_UP): INACTIVE,
    },
}

# there is one inactive used by all three behaviours, but many actives, lets
# have a list of actives so we can use it later
ALL_ACTIVES = [
    ACTIVE_DOWN_UNUSED,
    ACTIVE_DOWN_USED,
    ACTIVE_UP_ARMED,
    ACTIVE,
    ACTIVE_STILL_DOWN,
    ACTIVE_WENT_UP,
    ACTIVE_DOWN_SECOND_TIME,
]


class Decoder:
    """
    Specific keyboard chips inherit this class for integer key
    id to key value mapping.

    We expect the keyboard to signal each key as integer ids.

    An important consideration is handling the modifier keys. Here, we consider
    each modifier key as a different layer, and do not consider combinations of
    modifier keys.
    """

    # Example:
    # {
    #   5: {frozenset(): "1", frozenset((FN,)): "!"},
    #   11: {frozenset(): "2", frozenset((FN,)): "@"},
    # }
    # top level key is the key id
    # sub-level keys are the set of active modifiers
    # this allows for versatile declaration of mapping with combination of
    # modifiers.
    keymap: dict[int, dict[frozenset, str]]

    # Example:
    # OrderedDict(
    #   (
    #     (3, (FN, STICKY)),
    #     (4, (CTRL, STICKY)),
    #     (7, (CAPS, TOGGLED)),
    #     (14, (ALT, STICKY)),
    #   )
    # )
    # Justification for frozenset based dicts and addition of sticky beheaviour:
    # - the cardputer adv keyboard normally does not allow multiple key presses
    #   at once, so things like ctrl+alt+del are not possible, but if all
    #   modifier keys are either sticky or toggled, this is possible on software
    #   level.
    modifier_keys: OrderedDict[
        int,  # key id for the modifier key
        tuple[
            str,  # value of the key
            # behaviour of the modifier key
            # MOMENTARY,  modifier is only active when key kept down, inactive once up
            # STICKY, like momentary, but if no key pressed between key down and key up, then modifier is still active for the next key, and only the next key
            # TOGGLED, Like caps lock in classic keyboards. Key down activates
            # it, next key up and key down are skipped, then key up deactivates
            # it.
            int,
        ],
    ]

    modifier_keys_current_state: dict

    modifier_keys_currently_active: set

    def __init__(self, keymap: dict, modifier_keys: OrderedDict):
        """
        Set the keymap that is going to be used to decode the raw key values from
        the key events.
        """
        self.keymap = keymap
        self.modifier_keys = modifier_keys
        self.modifier_keys_current_state = dict()
        self.modifier_keys_currently_active = set()

        # let default state where every modifier key will start be INACTIVE
        for keyid, (value, behaviour) in self.modifier_keys.items():
            self.modifier_keys_current_state[keyid] = INACTIVE

    def map_key(self, pressed: bool, keyid: int) -> str | None:
        """
        If a modifier key is passed, update decoder memory according to modifier
        keys behaviour. Then None is returned.

        If a normal key is passed, and if its a key release, None is returned.

        If a normal key is passed, and if its a key press, a str value is return
        if mapping exists, otherwise None is returned.
        """

        if keyid in self.modifier_keys:
            if pressed:
                self._state_machine_modifier_event(event=MODIFIER_DOWN, keyid=keyid)
            else:
                self._state_machine_modifier_event(event=MODIFIER_UP, keyid=keyid)
            return None
        else:  # non modifier key event
            if pressed:
                self._state_machine_nonmodifier_event(
                    event=NON_MODIFIER_DOWN, nonmod_keyid=keyid
                )
                key_entry = self.keymap[keyid]
                active_modifiers = frozenset(self.modifier_keys_currently_active)
                if active_modifiers in key_entry:
                    mapping = key_entry[active_modifiers]
                    return mapping
                else:
                    return None
            else:
                self._state_machine_nonmodifier_event(
                    event=NON_MODIFIER_UP, nonmod_keyid=keyid
                )
                return None

    def _state_machine_modifier_event(self, event, keyid):
        value, behaviour = self.modifier_keys[keyid]
        state = self.modifier_keys_current_state[keyid]
        self.modifier_keys_current_state[keyid] = MODIFIER_STATE_TRANSITIONS[
            behaviour
        ].get((state, event), state)

        self._update_currently_active_modifier_keys()

    def _state_machine_nonmodifier_event(self, event, nonmod_keyid):
        # Whereas modifier event only concerns transition for that modifier key,
        # non modifier event concern all active modifier keys

        for mod_keyid, (value, behaviour) in self.modifier_keys.items():
            state = self.modifier_keys_current_state[mod_keyid]
            if state in ALL_ACTIVES:
                self.modifier_keys_current_state[mod_keyid] = (
                    MODIFIER_STATE_TRANSITIONS[behaviour].get((state, event), state)
                )
        self._update_currently_active_modifier_keys()

    def _update_currently_active_modifier_keys(self):
        self.modifier_keys_currently_active = set()
        for keyid, (value, behaviour) in self.modifier_keys.items():
            if self.modifier_keys_current_state[keyid] in ALL_ACTIVES:
                self.modifier_keys_currently_active.add(value)
        print(self.modifier_keys_currently_active)
