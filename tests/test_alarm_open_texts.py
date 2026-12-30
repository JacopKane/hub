"""The words an alarm's Open button shows.

Open will bring the chat an alarm names to the front, or show the alarm in full when that chat has no tab hub can
find. This scenario pins those words first, so they can be read before the logic: the line for a tab that came up,
the two lines that say why the alarm shows in full, what each level means, the words that dismiss it, and the
mod's Close option and transcript toast.
"""
import os
import re
import sys

from conftest import DASH, PLUGIN
from steps import and_, given, then

LIB = os.path.join(PLUGIN, "lib")
REGISTER = os.path.join(PLUGIN, "mod", "register.tsx")
VALUE = re.compile(r"\{([a-z_]+)\}")


def alarms_module():
    sys.path.insert(0, LIB) if LIB not in sys.path else None
    from hub import alarms
    return alarms


def test_open_texts_name_the_chat_say_what_each_level_means_and_fill_only_the_values_open_passes():
    with given("the alarms module and the mod's register file"):
        alarms = alarms_module()
        with open(REGISTER, encoding="utf-8") as handle:
            register = handle.read()
    with then("each level an alarm can have gets one sentence that says what it means"):
        assert set(alarms.MEANINGS) == set(alarms.MARKS)
        for level, meaning in alarms.MEANINGS.items():
            assert meaning.startswith(level.capitalize() + " means ")
    with and_("the lines for the chat's tab ask only for the chat's name, and say when the alarm shows in full"):
        for text in (alarms.OPEN_MOVED_TEXT, alarms.OPEN_IN_FRONT_TEXT, alarms.OPEN_NO_TAB_TEXT):
            assert VALUE.findall(text) == ["name"]
        assert alarms.OPEN_IN_FRONT_TEXT.endswith("so here is the alarm in full.")
        assert alarms.OPEN_NO_TAB_TEXT.endswith("so here is the alarm in full.")
        assert alarms.OPEN_NO_TAB_TEXT.format(name=alarms.OPEN_UNNAMED_CHAT).startswith("The chat the alarm names ")
    with and_("the typed words that dismiss it fill only the command and the alarm's code"):
        assert VALUE.findall(alarms.OPEN_DISMISS_TEXT) == ["command", "code"]
        assert alarms.OPEN_DISMISS_TEXT.format(command="hub", code="3f0a") == (
            "/hub alarm dismiss 3f0a dismisses it in every chat.")
    with and_("the mod's dialog closes with Close, and its toast says where the alarm in full went"):
        assert "export const CLOSE_LABEL = 'Close'" in register
        assert ("export const IN_TRANSCRIPT_TEXT = 'The alarm in full is in the transcript, under your last message.'"
                in register)
    with and_("no text has an em dash"):
        texts = [*alarms.MEANINGS.values(), alarms.OPEN_MOVED_TEXT, alarms.OPEN_IN_FRONT_TEXT, alarms.OPEN_NO_TAB_TEXT,
                 alarms.OPEN_UNNAMED_CHAT, alarms.OPEN_DISMISS_TEXT]
        assert not any(DASH in text for text in texts)
