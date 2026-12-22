"""Checks each call of the computer tools against the user's standing rules, before it reaches cua-driver.

It remembers the rows of the last read of each window: role, title,
description, id, help and placeholder, and the subrole the read's elements give
each row. A step on a row is checked against those, so the words a chat writes
in its call do not matter. A row that the last read did not show counts as
unknown, even if an older read showed it. Each read asks the driver for its
elements too, since only they carry the subrole AXSecureTextField that marks a
password field. The rules:
- no press of a permission or trust button, a payment button, a button that sends or posts, a way
  into System Settings, such as the Services menu, or a way to restart, shut down, log out, lock or
  sleep the Mac;
- no typing or set_value into a password field, and no typing, key press or paste without a target row
  in a window where a read showed one, whether the call names the window by its pid and window_id or by
  its target. A step without a target row must name its window by window_id. A password field is a row
  whose subrole is AXSecureTextField, or whose title, description, id or placeholder says password;
- no typing, key press or set_value on a row, or into a window, whose last read did not list the row's
  element, since then hub cannot tell a password field from another field;
- no press, key press, key combination or set_value on a row with those words, or on the Apple menu;
- no menu item with those words, and nothing from the Apple menu, which can restart, shut down, log out or
  lock the Mac;
- no type_text or set_value without a target row, and no key press without a target row that types a
  character, which is one printable character or space with no modifier but shift or option. A read cut
  short may leave out the password field that has the focus. Named keys such as return, tab and the
  arrows still go without a row;
- no key press or key combination in the foreground, since it goes to the whole Mac, where control,
  command and Q locks the screen;
- no modifier but cmd, shift, option and control, so no fn or hyper, since the driver drops a modifier
  it does not know and presses the rest. A hotkey names exactly one key besides its modifiers;
- no command key with one character in the background, other than command and A, C, V, X, Z or S, and
  shift, command and Z. The driver runs such a combination as the menu item with that shortcut, in any
  menu but the Apple menu, past the menu word rules. invoke_menu runs a menu item by its path;
- launch_app opens only files, since another link can open System Settings or a send page;
- check_permissions never raises the system's permission prompts;
- a row from a read this server never saw is refused, since its words are unknown;
- a row under the Apple menu, such as Recent Items or Force Quit, is refused like the menu itself;
- every argument must have a name and the exact type the tool's tested schema gives, inside target too.
  The driver rewrites other shapes before it acts, past these checks, so a path written as one string,
  the names menu, menu_path, items or dispatch, and a pid written as "123" are refused.
The words are English and German, compared in any letter case and without
format characters such as a zero-width space, since the driver picks a menu
title that differs only in letter case. A click by position cannot be checked
against words. The bounded daemon already refuses windows of other apps, such
as a permission prompt.
"""
import re
import unicodedata

ROW = re.compile(r"^\s*- \[(\d+)\] (AX\w+)(.*)$")
TITLE = re.compile(r'^ "((?:[^"\\]|\\.)*)"')
DESCRIPTION = re.compile(r'\(([^()]*)\)')
ID = re.compile(r"(?:\[|\s)id=(.+?)(?= help=| placeholder=| enabled=| actions=| custom_actions=|\]\s*$|\] )")
HELP = re.compile(r'help="((?:[^"\\]|\\.)*)"')
PLACEHOLDER = re.compile(r'placeholder="((?:[^"\\]|\\.)*)"')
TOKEN = re.compile(r"^(s[0-9a-f]{8}):(\d+)$")
# Each rule's English words, then its German words.
RULES = {
    "permission": ("a permission or trust button", (
        "allow", "always allow", "trust", "open anyway", "approve",
        "erlauben", "immer erlauben", "zulassen", "vertrauen", "trotzdem öffnen", "genehmigen")),
    "payment": ("a payment button", (
        "pay", "buy", "order", "checkout", "check out", "subscribe", "transfer",
        "bezahlen", "kaufen", "bestellen", "zur kasse", "abonnieren", "überweisen")),
    "public": ("a button that sends or posts", (
        "send", "post", "publish", "share",
        "senden", "absenden", "posten", "veröffentlichen", "teilen")),
    "settings": ("a way into System Settings", (
        "services", "system settings", "system preferences",
        "dienste", "systemeinstellungen")),
    "session": ("a way to restart, shut down, log out, lock or sleep the Mac", (
        "restart", "shut down", "log out", "lock screen", "sleep",
        "neustart", "neu starten", "ausschalten", "abmelden", "bildschirm sperren", "ruhezustand")),
}
SECRET = re.compile(r"\b(password|passcode|passwort|kennwort)\b", re.IGNORECASE)
PRESSES = {"click", "double_click", "right_click"}
KEYS = {"press_key", "hotkey"}
# The key names the driver's hotkey takes as modifiers, and the ones its menu shortcut match reads, as Combo::parse
# in its menu_equivalent.rs does. A combination with any other modifier, such as fn, stays a key event.
MODIFIER_NAMES = {"cmd", "command", "super", "meta", "win", "shift", "option", "alt", "ctrl", "control", "fn"}
SHORTCUT_MODIFIERS = {"cmd": "cmd", "command": "cmd", "super": "cmd", "meta": "cmd", "win": "cmd", "shift": "shift",
                      "option": "option", "alt": "option", "ctrl": "control", "control": "control"}
# Select all, copy, paste, cut, undo, save and redo.
ALLOWED_SHORTCUTS = ({(frozenset({"cmd"}), letter) for letter in "ACVXZS"}
                     | {(frozenset({"cmd", "shift"}), "Z")})
TYPES = {"type_text", "set_value"} | KEYS
WORD_CHECKED = PRESSES | KEYS | {"set_value"}
FILE_LINK = re.compile(r"^(file://|/|~/|\./|\.\./|[^:]*$)")
APPLE_LOGO = "\uf8ff"


def plain_letters(text):
    """'Trotzdem öffnen' as 'Trotzdem offnen' and 'Schließen' as 'Schliessen', so umlauts match as plain letters."""
    decomposed = unicodedata.normalize("NFKD", str(text or "").replace("ß", "ss"))
    return "".join(letter for letter in decomposed if not unicodedata.combining(letter))


def without_format_characters(text):
    """The text in NFKC form without format characters, such as a zero-width space."""
    return "".join(letter for letter in unicodedata.normalize("NFKC", str(text or ""))
                   if unicodedata.category(letter) != "Cf")


def comparable(label):
    """A label as the driver's case-insensitive match sees it: NFKC, case folded, no format characters, one space.

    The driver picks a menu title that differs only in letter case, so 'aPPLE' must count as 'Apple'."""
    return " ".join(without_format_characters(label).casefold().split())


def word_passes(text):
    """The plain words of a label, from its comparable form, then from its camelCase parts.

    'sendButton' gives 'sendbutton', then 'send button'. A rule is broken when either pass breaks it."""
    words = lambda label: " ".join(re.findall(r"[a-z0-9]+", plain_letters(comparable(label))))
    camel = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", plain_letters(without_format_characters(text)))
    return words(text), words(camel)


def is_apple(label):
    """Whether a label names the Apple menu, as Apple in any letter case or as the Apple logo."""
    return comparable(label) == APPLE_LOGO or "apple" in word_passes(label)


def parse_row(line):
    found = ROW.match(line)
    if not found:
        return None
    number, role, rest = found.groups()
    title = TITLE.match(rest)
    identifier, helper, placeholder = ID.search(rest), HELP.search(rest), PLACEHOLDER.search(rest)
    attributes_at = rest.find(" [")
    head = rest if attributes_at < 0 else rest[:attributes_at]
    head = re.sub(r'"(?:[^"\\]|\\.)*"', "", head)
    description = DESCRIPTION.search(head)
    return int(number), {"role": role, "title": title.group(1) if title else "",
                         "description": description.group(1) if description else "",
                         "id": identifier.group(1) if identifier else "", "help": helper.group(1) if helper else "",
                         "placeholder": placeholder.group(1) if placeholder else ""}


def read_rows(tree):
    """The rows of a read by number. A row under the Apple menu, or the Apple menu itself, gets apple_menu=True.

    A read shows an open menu's items indented under its menu bar item."""
    rows, parents = {}, []  # parents: (indent, under the Apple menu) of the rows above this one
    for line in (tree or "").splitlines():
        found = parse_row(line)
        if not found:
            continue
        number, row = found
        indent = len(line) - len(line.lstrip())
        parents = [parent for parent in parents if parent[0] < indent]
        apple_menu = is_apple_menu(row) or bool(parents and parents[-1][1])
        rows[number] = {**row, "apple_menu": apple_menu}
        parents = [*parents, (indent, apple_menu)]
    return rows


def elements_by_row(content):
    """The read's elements by row number, or None when the read has no elements list.

    The driver gives each element the row number of the markdown as element_index, and the token
    <snapshot_id>:<row> as element_token, so an element without an index is matched by its token."""
    elements = content.get("elements")
    if not isinstance(elements, list):
        return None
    snapshot = content.get("snapshot_id")

    def row_number(element):
        index = element.get("element_index")
        if isinstance(index, int) and not isinstance(index, bool):
            return index
        found = TOKEN.match(str(element.get("element_token") or ""))
        return int(found.group(2)) if found and found.group(1) == snapshot else None

    numbered = ((row_number(element), element) for element in elements if isinstance(element, dict))
    return {number: element for number, element in numbered if number is not None}


def with_element(row, element):
    """A row with the subrole and placeholder of its element. element_read says whether the read listed it."""
    if element is None:
        return {**row, "subrole": "", "element_read": False}
    placeholders = dict.fromkeys(filter(None, (row["placeholder"], str(element.get("placeholder") or ""))))
    return {**row, "subrole": str(element.get("subrole") or ""), "placeholder": " ".join(placeholders),
            "element_read": True}


def is_secret(row):
    """Whether a row is a password field: subrole AXSecureTextField, or a title, description, id or placeholder
    that says password. The driver prints only the role in a read's tree, so a real password field shows there as
    AXTextField, and its subrole comes from the read's elements."""
    return ("securetextfield" in comparable(row.get("subrole")) or "SecureTextField" in row["role"]
            or any(SECRET.search(" ".join(word_passes(row.get(key))[index]
                                          for key in ("title", "description", "id", "placeholder")))
                   for index in (0, 1)))


def broken_rule(texts):
    """(what, word) for the first rule a text breaks in either word pass, or None."""
    passes = [word_passes(text) for text in texts]
    return next(((what, word) for index in (0, 1)
                 for words in [" " + " ".join(found[index] for found in passes) + " "]
                 for what, listed in RULES.values() for word in listed
                 if f" {word_passes(word)[0]} " in words), None)


def remember(windows, result):
    """The window memory after a get_window_state answer.

    A newer read of a window replaces its rows. A read with a query or a cut
    tree shows only some rows, and a row number in the new snapshot may point
    at another element. Once any read of the window showed a password field,
    the window keeps that mark. A row whose element the read did not list
    cannot be told from a password field, and neither can its window. A
    read that lists no rows, such as one with include_accessibility_tree
    false or a query that matched nothing, says nothing about the window's
    fields, so it changes nothing: the driver answers it with an empty tree
    and a snapshot_id."""
    content = (result or {}).get("structuredContent") or {}
    snapshot, tree = content.get("snapshot_id"), content.get("tree_markdown")
    if not snapshot or not isinstance(tree, str):
        return windows
    key = (content.get("pid"), content.get("window_id"))
    elements = elements_by_row(content) or {}
    rows = {number: with_element(row, elements.get(number)) for number, row in read_rows(tree).items()}
    if not rows:
        return windows
    had_secret = any(window["secret"] for window in windows.values() if window["key"] == key)
    others = {name: window for name, window in windows.items() if window["key"] != key}
    return {**others, snapshot: {"key": key, "rows": rows,
                                 "secret": had_secret or any(map(is_secret, rows.values())),
                                 "fields_unknown": not all(row["element_read"] for row in rows.values())}}


def with_elements(name, arguments, windows=None):
    """The arguments to send for a call. Every read asks for the tree and the elements both, since hub checks
    steps against the tree's rows, and only the elements carry the subrole that marks a password field.

    A step by element_token alone gets the pid of the read its token came from. The driver checks input against
    the capability manifest by the call's top-level pid and window_id before it reads the token, so without them
    it refuses the step as input to the whole desktop. A pid the chat passed stays as it is, and a token from a read
    this server did not see gets no pid."""
    if name == "get_window_state" and arguments.get("tree_format") != "both":
        return {**arguments, "tree_format": "both"}
    found = TOKEN.match(str(arguments.get("element_token") or ""))
    window = (windows or {}).get(found.group(1)) if found else None
    pid = window["key"][0] if window else None
    if pid is not None and arguments.get("pid") is None:
        return {**arguments, "pid": pid}
    return arguments


def is_apple_menu(row):
    """Whether a row is the Apple menu in the menu bar, titled Apple or shown as the Apple logo."""
    return row["role"] == "AXMenuBarItem" and any(is_apple(row[key]) for key in ("title", "description"))


def ascii_lower(text):
    return "".join(letter.lower() if "A" <= letter <= "Z" else letter for letter in text)


def key_and_modifiers(name, arguments):
    """(key, modifiers) of a hotkey or press_key call as the driver splits them, or None without a key.

    hotkey takes the last name that is no modifier as its key. press_key sends + or plus as = with shift."""
    if name == "hotkey":
        keys = arguments.get("keys") or []
        others = [key for key in keys if key.lower() not in MODIFIER_NAMES]
        return (others[-1], [key for key in keys if key.lower() in MODIFIER_NAMES]) if others else None
    key, modifiers = arguments.get("key"), list(arguments.get("modifiers") or [])
    if key in ("+", "plus"):
        return "=", modifiers + ([] if any(ascii_lower(modifier) == "shift" for modifier in modifiers) else ["shift"])
    return (key, modifiers) if isinstance(key, str) else None


# The characters Rust's str::trim drops: Unicode White_Space.
RUST_WHITESPACE = ("\t\n\x0b\x0c\r \x85\xa0\u1680" + "".join(map(chr, range(0x2000, 0x200b)))
                   + "\u2028\u2029\u202f\u205f\u3000")


def driver_key_name(key):
    """The key name as the driver's canonical_key_name reads it before it looks up the key: trimmed and in lower case,
    and a name of two or more characters without its spaces, _ and -. So "_q", " Q" and "q-" all press Q."""
    lower = key.strip(RUST_WHITESPACE).lower()
    return lower if len(lower) < 2 else "".join(letter for letter in lower if letter not in " _-")


def menu_shortcut(name, arguments):
    """(modifiers, character) when the driver would run the call as a menu item's shortcut, or None.

    That is command and one printable character, with no modifier but shift, option and control, read as the
    driver's Combo::parse reads them: modifier names in any ASCII letter case, the character in upper case."""
    found = key_and_modifiers(name, arguments)
    if not found:
        return None
    key, modifiers = driver_key_name(found[0]), found[1]
    names = [SHORTCUT_MODIFIERS.get(ascii_lower(modifier)) for modifier in modifiers]
    if None in names or "cmd" not in names or len(key) != 1:
        return None
    if key.isspace() or unicodedata.category(key) == "Cc":
        return None
    return frozenset(names), key.upper()


def modifier_refusal(name, arguments):
    """Why a key step's modifiers are refused, or None.

    The driver drops a modifier it does not know, such as hyper or fn, from the key event and posts the rest, so
    command, hyper and Q still presses command and Q. A hotkey must name exactly one key besides its modifiers."""
    if name == "hotkey":
        keys = arguments.get("keys") or []
        modifiers = [key for key in keys if key.lower() in MODIFIER_NAMES]
        if len(keys) - len(modifiers) != 1:
            return "A key combination must name exactly one key besides cmd, shift, option or control."
    else:
        modifiers = list(arguments.get("modifiers") or [])
    unknown = next((modifier for modifier in modifiers if ascii_lower(modifier) not in SHORTCUT_MODIFIERS), None)
    if unknown is not None:
        return (f"The modifier {unknown} is refused. The driver drops a modifier it does not know and presses the "
                "rest, which can run a menu item's shortcut. Use only cmd, shift, option or control.")
    return None


# Modifiers that still type a character on a Mac: none, shift, option, or option and shift.
TYPING_MODIFIERS = {frozenset(), frozenset({"shift"}), frozenset({"option"}), frozenset({"option", "shift"})}


def types_a_character(name, arguments):
    """Whether a press_key or hotkey call types a character, as one printable character or space with no modifier
    but shift or option. Option with a key types a letter such as é or ∑ on a Mac."""
    found = key_and_modifiers(name, arguments)
    if not found:
        return False
    key = driver_key_name(found[0])
    printable = key == "space" or (len(key) == 1 and not key.isspace() and unicodedata.category(key) != "Cc")
    modifiers = frozenset(SHORTCUT_MODIFIERS.get(ascii_lower(modifier)) for modifier in found[1])
    return printable and modifiers in TYPING_MODIFIERS


def window_target(target):
    """The pid and window_id of a call's target when it names one window, or None for any other target."""
    if not isinstance(target, dict) or target.get("kind") != "window":
        return None
    if target.get("pid") is None or target.get("window_id") is None:
        return None
    return {"pid": target["pid"], "window_id": target["window_id"]}


def names_window(key, arguments):
    """Whether a call's pid and window_id name the window with this (pid, window_id).

    A call with no pid names the window by its window_id alone. A call with no window_id names no window, since the
    driver sends its keys to whichever window of the app is in front."""
    pid, window_id = arguments.get("pid"), arguments.get("window_id")
    return window_id is not None and (key == (pid, window_id) or (pid is None and key[1] == window_id))


def window_of(windows, arguments):
    return next((window for window in windows.values() if names_window(window["key"], arguments)), None)


def secret_windows(windows):
    """The (pid, window_id) of each window that a read showed with a password field."""
    return {window["key"] for window in windows.values() if window["secret"]}


JSON_TYPES = {"string": (str, "a string"), "integer": (int, "an integer"), "number": ((int, float), "a number"),
              "boolean": (bool, "true or false"), "array": (list, "a list"), "object": (dict, "an object")}


def shape_refusal(where, schema, value):
    """Why a value does not have the shape its schema gives, or None. Nothing is coerced, so "7" is no integer."""
    kind, phrase = JSON_TYPES.get(schema.get("type"), (None, "a value of a type hub has not tested"))
    if kind is None or not isinstance(value, kind) or (isinstance(value, bool) and kind is not bool):
        return f"The argument {where} must be {phrase}, as the tool's schema says."
    if kind is list:
        return next(filter(None, (shape_refusal(f"{where}[{index}]", schema.get("items") or {}, item)
                                  for index, item in enumerate(value))), None)
    if kind is dict:
        return fields_refusal(f"{where}.", schema, value)
    return None


def fields_refusal(prefix, schema, fields):
    """Why an object's names or values do not match its schema's properties, or None."""
    properties = schema.get("properties") or {}
    unknown = next((key for key in fields if key not in properties), None)
    if unknown is not None:
        return (f"The schema lists no argument named {prefix}{unknown}. Use only the names it lists, in their "
                "exact shape.")
    return next(filter(None, (shape_refusal(prefix + key, properties[key], value) for key, value in fields.items())),
                None)


def refusal(windows, name, arguments, schemas, marked=frozenset()):
    """Why a call is refused, as one sentence, or None when it may go to the driver.

    schemas maps each computer tool to the input schema hub tested. The shape
    check runs first and fails closed. marked holds the (pid, window_id) of
    windows that showed a password field in a read of an earlier daemon, whose
    rows are gone."""
    if not isinstance(name, str) or name not in schemas:
        return f"{name} is not one of the computer tools."
    if not isinstance(arguments, dict):
        return f"The arguments of {name} must be an object, as each tool's schema says."
    shape = fields_refusal("", schemas[name], arguments) if schemas[name].get("properties") else (
        f"hub has no tested schema for the arguments of {name}.")
    if shape:
        return f"{shape} The driver would rewrite another shape before it acts, past hub's checks."
    if name == "check_permissions" and arguments.get("prompt"):
        return "A chat may not raise the system's permission prompts."
    if name == "launch_app":
        links = [link for link in arguments.get("urls") or [] if not FILE_LINK.match(str(link))]
        if links:
            return f"launch_app opens only files, and {links[0]} is another kind of link."
    if name == "invoke_menu":
        path = arguments.get("path") or []
        broken = broken_rule(path)
        if broken:
            return f"The menu item is {broken[0]} ({broken[1].title()})."
        if path and is_apple(path[0]):
            return "Every item of the Apple menu is refused, since it can restart, shut down, log out or lock the Mac."
    if name in KEYS and comparable(arguments.get("delivery_mode")) == "foreground":
        return ("A key press in the foreground goes to the whole Mac, where a key combination can lock the screen or "
                "log out. Use the background mode.")
    modifiers = modifier_refusal(name, arguments) if name in KEYS else None
    if modifiers:
        return modifiers
    shortcut = menu_shortcut(name, arguments) if name in KEYS else None
    if shortcut and shortcut not in ALLOWED_SHORTCUTS:
        return ("In the background, command with one character runs the menu item with that shortcut, past hub's "
                "menu word rules. Use invoke_menu with the item's path to run a menu item. Only command and A, C, V, "
                "X, Z or S, and shift, command and Z go through as keys.")
    if name in TYPES and "target" in arguments and window_target(arguments["target"]) is None:
        return "A typing or key step may target only one window, named by its pid and window_id."
    token = arguments.get("element_token")
    if token:
        return row_refusal(windows, name, token)
    if name in TYPES:
        place = window_target(arguments["target"]) if "target" in arguments else arguments
        if place.get("window_id") is None:
            return ("A typing or key step without a target row must name its window by window_id, since the driver "
                    "sends it to whichever window of the app is in front.")
        window = window_of(windows, place)
        if (window and window["secret"]) or any(names_window(key, place) for key in marked):
            return ("A read of this window showed a password field, so typing or a key press without a target row "
                    "is refused.")
        if window is None:
            return UNREAD_WINDOW
        if window["fields_unknown"]:
            return UNKNOWN_FIELDS.format(what="this window's rows")
        if name in ("type_text", "set_value") or types_a_character(name, arguments):
            return TYPING_NEEDS_ROW
    return None


UNREAD_WINDOW = ("hub saw no read of this window that listed its elements, so it cannot tell a password field from "
                 "another field. Read the window again with tree_format \"both\".")
TYPING_NEEDS_ROW = ("Typing text needs element_token, the row to type into, since a read cut short may leave out a "
                    "password field that has the focus. Keys such as return, tab or the arrows may go without a row.")
UNKNOWN_FIELDS = ("The last read did not list the elements of {what}, so hub cannot tell a password field from "
                  "another field. Read the window again with tree_format \"both\".")


def row_refusal(windows, name, token):
    found = TOKEN.match(str(token))
    window = windows.get(found.group(1)) if found else None
    row = window["rows"].get(int(found.group(2))) if window else None
    if row is None:
        return "That row comes from no window read this server saw. Read the window with get_window_state first."
    if name in TYPES and is_secret(row):
        return "The row is a password field."
    if name in TYPES and not row.get("element_read"):
        return UNKNOWN_FIELDS.format(what="this row")
    if row.get("apple_menu"):
        return "The row is the Apple menu or one of its items, which can restart, shut down, log out or lock the Mac."
    if name not in WORD_CHECKED:
        return None
    broken = broken_rule((row["title"], row["description"], row["id"], row["help"]))
    return f"The row is {broken[0]} ({broken[1].title()})." if broken else None
