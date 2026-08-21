from typing import Literal

from ucollections import OrderedDict

MOMENTARY = "momentary"
STICKY = "sticky"
TOGGLED = "toggled"
MODIFIER_STATES = {
    MOMENTARY: ["active", "inactive"],
    # double key press hold: note, if it is active_somekeywaspressed, and a key
    # down for the sticky is received again, you should not go back to
    # active_nokeywaspressed as it will cause a bug
    STICKY: [
        "active_nokeywaspressed",
        "active_somekeywaspressed",
        "inactive",
    ],
    TOGGLED: [
        "active_still_down",
        "active_went_up",
        "active_down_second_time",
        "inactive",
    ],
}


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
            Literal[  # behaviour of the modifier key
                "momentary",  # modifier is only active when key kept down, inactive once up
                "sticky",  # like momentary, but if no key pressed between key down and key up, then modifier is still active for the next key, and only the next key
                "toggled",  # Like caps lock in classic keyboards. Key down activates it, next key up and key down are skipped, then key up deactivates it.
            ],
        ],
    ]

    def set_keymap(self, keymap: dict, modifier_keys: OrderedDict):
        """
        Set the keymap that is going to be used to decode the raw key values from
        the key events.
        """
        self.keymap = keymap
        self.modifier_keys = modifier_keys

    def process_key_event(self, pressed: bool, keyid: int):
        """
        This method is called by the chip specific class inheriting this Decoder class.
        """

        if keyid in self.modifier_keys:
            self._process_modifier_key(pressed=pressed, keyid=keyid)
        else:
            if pressed:
                self._signal_a_non_modifier_key_press_to_sticky_keys()
            self._process__non_modifier_key(pressed=pressed, keyid=keyid)

    def _process_modifier_key(self, pressed: bool, keyid: int):
        pass

    def _signal_a_non_modifier_key_press_to_sticky_keys(self):
        pass

    def _process__non_modifier_key(self, pressed: bool, keyid: int):
        pass
