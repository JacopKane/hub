"""Load every part.json into one tree and check it.

The standard library has no JSON Schema validator, so the checks are code.
schema/part.schema.json lists the same fields for editors, and a test keeps
the two equal. Every problem is reported with its file and id, and nothing in
a manifest is ever run.
"""
import json
import os

from . import conditions

FAMILIES = ["core", "setup", "tiers", "chats", "questions", "gates", "rules", "learning",
            "housekeeping", "screens", "tools", "notify"]
PART_KINDS = {"core", "hook", "agent", "skill", "rule", "style", "mod", "extra"}
NODE_KINDS = {"behavior", "instruction", "option", "group"}
TYPES = {"switch", "mode", "list", "text", "number", "choice"}
TOOLS = ["claude_code"]
COSTS = {"none", "listing", "start text", "per use"}
# guard: a project file may raise it, never lower it, and a guarded list adds up over the scopes.
# loosens: on makes the checks weaker, so a project file may only set it off. Children take guard.
# A list that loosens holds exceptions to a guard, so a project file adds none.
PRIVACY = {"guard", "loosens", "none"}
# Every event a part may handle, in the order the hooks file lists them.
EVENTS = ("PreToolUse", "PostToolUse", "SessionStart", "SessionEnd", "UserPromptSubmit", "Stop", "SubagentStop",
          "PreCompact", "PostToolUseFailure", "Notification", "PermissionRequest", "PermissionDenied")
SWITCH_VALUES = ["off", "on"]
# A beta part or flag is untested. It defaults off, is never offered, and every door names its group.
STAGES = {"beta"}
BETA, BETA_LABEL = "beta", "Beta, untested"
BETA_NOTE = "{part} is in beta and untested. Type /hub off {part} to turn it off."

NODE_FIELDS = {"id", "kind", "type", "does", "default", "values", "runs_in", "needs", "needs_any",
               "relevant_if", "signals", "cost", "text", "text_from_option", "to_agents", "privacy", "range",
               "stage", "off_because", "children"}
PART_FIELDS = NODE_FIELDS | {"$schema", "family", "handlers", "requires",
                             "keeps_on_uninstall", "commands", "when_switched", "servers", "in_private_chat"}
# The one value of a part's in_private_chat. Its handlers still run in a chat marked private (private_chats.py).
IN_PRIVATE_CHAT = "runs"
# The file beside the parts folder where the plugin names its MCP servers. Claude Code starts each one in every chat.
MCP_FILE = ".mcp.json"
WHEN_SWITCHED_FIELDS = {"script", "on", "off"}
# The step's own verbs. A part command may not take one of these names.
CORE_VERBS = {"show", "screen", "on", "off", "set", "pin", "no", "undo", "apply", "doctor", "update",
              "offers", "take", "uninstall", "profile", "setup", "tuner", "open", "mod-command", "alarm"}


class TreeError(Exception):
    def __init__(self, problems):
        self.problems = problems
        super().__init__("\n".join(problems))


class Node:
    def __init__(self, data, parent, part, source):
        self.data = data
        self.parent = parent
        self.part = part or self
        self.source = source
        self.name = data.get("id", "")
        self.id = f"{parent.id}.{self.name}" if parent else self.name
        self.kind = data.get("kind", "behavior" if parent else "")
        self.does = data.get("does", "")
        self.type = data.get("type") or ("mode" if "values" in data and not parent else "switch")
        self.values = data.get("values", SWITCH_VALUES if self.type == "switch" else [])
        self.needs = data.get("needs", [])
        self.needs_any = data.get("needs_any", [])
        self.signals = data.get("signals", [])
        self.text = data.get("text")
        self.children = []
        self.family = data.get("family", parent.family if parent else "")
        self.handlers = data.get("handlers", {}) if not parent else {}
        self.servers = data.get("servers", []) if not parent else []
        own = data.get("runs_in")
        self.runs_in = own if own is not None else (parent.runs_in if parent else list(TOOLS))
        inherited = "guard" if parent is not None and parent.privacy == "guard" else "none"
        self.privacy = data.get("privacy", inherited)
        self.stage = data.get("stage", parent.stage if parent else None)
        self.default_expr = None
        self.relevant_expr = None

    @property
    def mode_owner(self):
        """The nearest ancestor whose value is a mode, which caps this node."""
        node = self.parent
        while node is not None:
            if node.type == "mode":
                return node
            node = node.parent
        return None

    def allowed_values(self):
        owner = self.mode_owner
        if self.type == "switch" and owner is not None:
            return ["off", "on"] + [value for value in owner.values if value != "off"]
        return self.values

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()


class Tree:
    def __init__(self, parts):
        self.parts = parts
        self.servers = {}  # {server name: the id of the part that owns it}, which load fills in
        self.nodes = {}
        for part in parts:
            for node in part.walk():
                self.nodes[node.id] = node

    def get(self, flag_id):
        return self.nodes.get(flag_id)


def handler_runs_in(spec, tool):
    """Whether a part's handler spec runs in a tool. A spec without runs_in runs where its part runs."""
    return tool in spec.get("runs_in", TOOLS)


def manifest_paths(parts_dir):
    try:
        names = sorted(os.listdir(parts_dir))
    except FileNotFoundError:
        return []
    return [os.path.join(parts_dir, name, "part.json") for name in names
            if os.path.isfile(os.path.join(parts_dir, name, "part.json"))]


def _compile(node, field, problems, where):
    text = node.data.get(field)
    if text is None:
        return None
    if not isinstance(text, str):
        problems.append(f"{where}: {node.id}.{field} must be a text condition")
        return None
    try:
        return conditions.compile_condition(text)
    except conditions.ConditionError as error:
        problems.append(f"{where}: {node.id}.{field}: {error}")
        return None


def _check_node(node, problems, part_dir):
    where = node.source
    data = node.data
    allowed = PART_FIELDS if node.parent is None else NODE_FIELDS
    for key in data:
        if key not in allowed:
            problems.append(f"{where}: {node.id or '?'}: unknown field {key!r}")
    if not isinstance(node.name, str) or not node.name or not node.name.replace("_", "a").isalnum() \
            or node.name != node.name.lower():
        problems.append(f"{where}: {node.id or '?'}: the id must be snake_case")
    if node.parent is None:
        if node.kind not in PART_KINDS:
            problems.append(f"{where}: {node.id}: kind must be one of {sorted(PART_KINDS)}")
        if node.family not in FAMILIES:
            problems.append(f"{where}: {node.id}: family must be one of {FAMILIES}")
        if data.get("in_private_chat", IN_PRIVATE_CHAT) != IN_PRIVATE_CHAT:
            problems.append(f"{where}: {node.id}: in_private_chat must be {IN_PRIVATE_CHAT!r}")
        for event, spec in node.handlers.items():
            if event not in EVENTS:
                problems.append(f"{where}: {node.id}: unknown event {event!r}")
            if not isinstance(spec, dict) or not isinstance(spec.get("tools", []), list):
                problems.append(f"{where}: {node.id}: handlers.{event} needs a tools list")
                continue
            runs_in = spec.get("runs_in", TOOLS)
            if not isinstance(runs_in, list) or any(tool not in TOOLS for tool in runs_in):
                problems.append(f"{where}: {node.id}: handlers.{event}.runs_in names an unknown tool in {runs_in!r}")
            needs = spec.get("needs", [])
            if not isinstance(needs, list) or any(not isinstance(need, str) for need in needs):
                problems.append(f"{where}: {node.id}: handlers.{event}.needs must be a list of flag ids")
        if node.handlers and not os.path.isfile(os.path.join(part_dir, "handler.py")):
            problems.append(f"{where}: {node.id}: handlers are named but handler.py is missing")
    elif node.kind not in NODE_KINDS:
        problems.append(f"{where}: {node.id}: kind must be one of {sorted(NODE_KINDS)}")
    if node.type not in TYPES:
        problems.append(f"{where}: {node.id}: type must be one of {sorted(TYPES)}")
    if node.type in ("mode", "choice") and not node.values:
        problems.append(f"{where}: {node.id}: a {node.type} needs a list of values")
    elif node.type == "mode" and "off" not in node.values:
        problems.append(f"{where}: {node.id}: a mode needs off among its values")
    if node.privacy not in PRIVACY:
        problems.append(f"{where}: {node.id}: privacy must be one of {sorted(PRIVACY)}")
    if data.get("cost") is not None and data["cost"] not in COSTS:
        problems.append(f"{where}: {node.id}: cost must be one of {sorted(COSTS)}")
    for tool in node.runs_in:
        if tool not in TOOLS:
            problems.append(f"{where}: {node.id}: runs_in names an unknown tool {tool!r}")
    if "range" in data:
        bounds = data["range"]
        if node.type != "number" or not (isinstance(bounds, list) and len(bounds) == 2
                                         and all(isinstance(bound, int) for bound in bounds)
                                         and bounds[0] <= bounds[1]):
            problems.append(f"{where}: {node.id}: range must be [lowest, highest] on a number")
        elif isinstance(data.get("default"), int) and not bounds[0] <= data["default"] <= bounds[1]:
            problems.append(f"{where}: {node.id}: default {data['default']} is outside {bounds}")
    _check_stage(node, problems, where)
    if node.parent is None:
        _check_commands(node, problems, where, part_dir)
    if node.text is not None and not os.path.isfile(os.path.join(part_dir, node.text)):
        problems.append(f"{where}: {node.id}: text file {node.text!r} is missing")
    if "to_agents" in data:
        if not isinstance(data["to_agents"], bool):
            problems.append(f"{where}: {node.id}: to_agents must be true or false")
        elif data["to_agents"] and (node.text is None or data.get("cost") != "start text"):
            problems.append(f"{where}: {node.id}: to_agents needs a text file and the cost 'start text'")
    default = data.get("default")
    if isinstance(default, str) and node.type in ("switch", "mode", "choice"):
        node.default_expr = _compile(node, "default", problems, where)
        if node.default_expr and node.default_expr[0] == "value" and node.default_expr[1] not in node.allowed_values():
            problems.append(f"{where}: {node.id}: default {default!r} is not one of {node.allowed_values()}")
    node.relevant_expr = _compile(node, "relevant_if", problems, where)


def _check_stage(node, problems, where):
    """A beta flag defaults off and a beta part is never offered, so only a direct switch turns one on."""
    data = node.data
    if "stage" in data:
        if data["stage"] not in STAGES:
            problems.append(f"{where}: {node.id}: stage must be one of {sorted(STAGES)}")
        elif data.get("default", "off" if node.parent is None else "on") != "off":
            problems.append(f"{where}: {node.id}: a beta flag must default off, so only a direct switch turns it on")
    if "stage" in data and node.parent is not None and node.parent.stage != BETA:
        problems.append(f"{where}: {node.id}: a beta flag needs a beta part, because the doors mark beta on the part")


def _check_commands(node, problems, where, part_dir):
    commands = node.data.get("commands", {})
    if not isinstance(commands, dict):
        problems.append(f"{where}: {node.id}: commands must map a name to its script and what it does")
        return
    for name, spec in commands.items():
        if name in CORE_VERBS:
            problems.append(f"{where}: {node.id}: the command {name!r} is a core verb of hub's step, so a part can not "
                            "take that name")
        elif not name.replace("_", "a").replace("-", "a").isalnum() or name != name.lower():
            problems.append(f"{where}: {node.id}: the command {name!r} must be lowercase words")
        if not isinstance(spec, dict) or not {"script", "does"} <= set(spec) <= {"script", "does", "off_text",
                                                                               "needs_text"}:
            problems.append(f"{where}: {node.id}: commands.{name} needs a script and a does line, and nothing else "
                            "but an off_text and a needs_text")
            continue
        for field in [field for field in ("script", "off_text", "needs_text") if field in spec]:
            path = os.path.normpath(os.path.join(part_dir, str(spec[field])))
            if not path.startswith(os.path.normpath(part_dir) + os.sep) or not os.path.isfile(path):
                problems.append(f"{where}: {node.id}: commands.{name}: the {field} {spec[field]!r} is not a file "
                                "in the part's folder")


def _build(data, parent, part, source, problems, part_dir):
    if not isinstance(data, dict):
        problems.append(f"{source}: a node must be an object")
        return None
    node = Node(data, parent, part, source)
    _check_node(node, problems, part_dir)
    seen = set()
    for child in data.get("children", []):
        built = _build(child, node, node.part, source, problems, part_dir)
        if built is None:
            continue
        if built.name in seen:
            problems.append(f"{source}: {built.id}: the id is used twice")
        seen.add(built.name)
        node.children.append(built)
    return node


def load(parts_dir):
    problems, parts = [], []
    for path in manifest_paths(parts_dir):
        source = os.path.relpath(path, os.path.dirname(parts_dir))
        folder = os.path.basename(os.path.dirname(path))
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except ValueError as error:
            problems.append(f"{source}: not valid JSON ({error})")
            continue
        part = _build(data, None, None, source, problems, os.path.dirname(path))
        if part is None:
            continue
        if part.id != folder:
            problems.append(f"{source}: {part.id}: the id must match its folder {folder!r}")
        parts.append(part)
    order = {family: index for index, family in enumerate(FAMILIES)}
    parts.sort(key=lambda part: (order.get(part.family, len(order)), part.id))
    tree = Tree(parts)
    for node in tree.nodes.values():
        for need in node.needs + node.needs_any:
            if need not in tree.nodes:
                problems.append(f"{node.source}: {node.id}: needs names an unknown id {need!r}")
            elif need == node.id:
                problems.append(f"{node.source}: {node.id}: a flag can not need itself")
        option = node.data.get("text_from_option")
        if option is not None:
            if node.text is not None:
                problems.append(f"{node.source}: {node.id}: text and text_from_option can not both be set")
            if not isinstance(option, str) or option not in tree.nodes or tree.nodes[option].type != "text":
                problems.append(f"{node.source}: {node.id}: text_from_option must name a text option, "
                                f"not {option!r}")
    for part in parts:
        for event, spec in part.handlers.items():
            needs = spec.get("needs", []) if isinstance(spec, dict) else []
            for need in needs if isinstance(needs, list) else []:
                if isinstance(need, str) and need not in tree.nodes:
                    problems.append(f"{part.source}: {part.id}: handlers.{event}.needs names an unknown id {need!r}")
    owners = {}
    for part in parts:
        for name in part.data.get("commands", {}) if isinstance(part.data.get("commands"), dict) else {}:
            if name in owners:
                problems.append(f"{part.source}: {part.id}: the command {name!r} is also named by {owners[name]}")
            owners.setdefault(name, part.id)
    _check_when_switched(parts, problems, parts_dir)
    tree.servers = _check_servers(parts, problems, os.path.dirname(parts_dir))
    if problems:
        raise TreeError(problems)
    return tree


def plugin_servers(plugin_root, problems):
    """The server names in the plugin's .mcp.json, [] when it has no such file, or None when the file is broken.

    Claude Code also starts servers that plugin.json names under mcpServers, which no part could own, so that key
    is a problem.
    """
    manifest = os.path.join(".claude-plugin", "plugin.json")
    try:
        with open(os.path.join(plugin_root, manifest), encoding="utf-8") as handle:
            manifest_data = json.load(handle)
    except (OSError, ValueError):
        manifest_data = {}
    if isinstance(manifest_data, dict) and "mcpServers" in manifest_data:
        problems.append(f"{manifest}: it names MCP servers. Put them in {MCP_FILE}, where a part owns each one.")
    path = os.path.join(plugin_root, MCP_FILE)
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return []
    except ValueError as error:
        problems.append(f"{MCP_FILE}: not valid JSON ({error})")
        return None
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if not isinstance(servers, dict):
        problems.append(f"{MCP_FILE}: it needs an mcpServers map of server names")
        return None
    return sorted(servers)


def _names_each_once(named):
    return isinstance(named, list) and all(isinstance(name, str) and name for name in named) \
        and len(set(named)) == len(named)


def _check_servers(parts, problems, plugin_root):
    """Each server in the plugin's .mcp.json has exactly one part that names it. Returns {server: part id}."""
    started = plugin_servers(plugin_root, problems)
    owners = {}
    for part in parts:
        named = part.data.get("servers", [])
        if not _names_each_once(named):
            problems.append(f"{part.source}: {part.id}: servers must be a list of server names, each named once")
            continue
        for server in named:
            if server in owners:
                problems.append(f"{part.source}: {part.id}: the server {server!r} is also named by {owners[server]}")
                continue
            owners[server] = part.id
            if started is not None and server not in started:
                problems.append(f"{part.source}: {part.id}: servers names {server!r}, which {MCP_FILE} does not have")
    problems.extend(f"{MCP_FILE}: the server {server!r} has no part. Name it in the servers of one part."
                    for server in started or [] if server not in owners)
    return owners


def _check_when_switched(parts, problems, parts_dir):
    """A part's on and off commands: a script in its folder and lists of texts for its arguments."""
    for part in parts:
        spec = part.data.get("when_switched")
        if spec is None:
            continue
        where = f"{part.source}: {part.id}: when_switched"
        if not isinstance(spec, dict):
            problems.append(f"{where} must be an object")
            continue
        problems.extend(f"{where}: unknown field {key!r}" for key in spec if key not in WHEN_SWITCHED_FIELDS)
        script = spec.get("script")
        if not isinstance(script, str) or os.path.isabs(script) or ".." in script.split("/") \
                or not os.path.isfile(os.path.join(parts_dir, part.id, script)):
            problems.append(f"{where}: script {script!r} is not a file in the part's folder")
        problems.extend(f"{where}: {key} must be a list of texts" for key in ("on", "off")
                        if not isinstance(spec.get(key, []), list)
                        or not all(isinstance(item, str) for item in spec.get(key, [])))
