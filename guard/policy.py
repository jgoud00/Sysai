"""Classify a shell command from its bashlex AST. Anything unproven is blocked."""

import re

import bashlex
import bashlex.errors

MAX = 2048


class Block(ValueError):
    """The command has an unknown, unsafe or irreversible effect."""


# No option of these tools changes system state or starts another program.
SAFE = set(
    "ls df du stat free uname wc cut head tail grep egrep fgrep cat tac nl rev tr "
    "paste join comm column fold fmt expand seq echo printf realpath readlink "
    "basename dirname ps pgrep pidof uptime nproc lscpu lsblk lsusb lspci lsmod who "
    "w whoami id groups logname users last lastlog getent findmnt pstree vmstat "
    "iostat which whereis arch tty hostid md5sum sha1sum sha256sum sha512sum cksum "
    "zcat bzcat xzcat test true false diff cmp strings hexdump od base64 netstat pwd "
    "locale getconf lslocks lsns lslogins lsipc namei lsattr getfacl type".split()
)
FILTERS = set(
    "grep egrep fgrep head tail wc sort uniq cut tr sed awk column nl".split()
)
# These read administrator state, so the daemon runs them as root.
PRIVILEGED = set(
    "journalctl dmesg ss ufw iptables ip6tables systemctl crontab lsof".split()
)
SED_ADDRESS = r"(?:\d+|\$|/(?:[^/\\]|\\.)*/)"
SED_READ = re.compile(rf"(?:{SED_ADDRESS}(?:,{SED_ADDRESS})?)?!?[pdq=]")


def scan(text):
    """Mark characters outside quotes and reject every runtime expansion."""
    if not text.strip() or len(text) > MAX:
        raise Block("Command is empty or too long")
    if not (text.isascii() and text.isprintable()):
        raise Block("Command has control or non-ASCII characters")
    bare = [False] * len(text)
    quote = ""
    i = 0
    while i < len(text):
        c = text[i]
        after = text[i + 1 : i + 2]
        if quote == "'":
            if c == "'":
                quote = ""
        elif c == "\\":
            i += 1
        elif c == "`":
            raise Block("Command substitution is not allowed")
        elif c == "$" and (
            re.match(r"[\w{(\[@*#?!$-]", after) if quote else after.strip()
        ):
            raise Block("Shell expansion is not allowed")
        elif quote:
            if c == '"':
                quote = ""
        elif c in "'\"":
            quote = c
        else:
            bare[i] = True
            if c == "{" and after != "}":
                raise Block("Brace expansion is not allowed")
        i += 1
    if quote:
        raise Block("Unclosed quote")
    return bare


def parse(text):
    """Return ([(words, nodes)], simple). simple is one command with no redirect."""
    bare = scan(text)
    try:
        trees = bashlex.parse(text)
    except (bashlex.errors.ParsingError, NotImplementedError, ValueError) as e:
        raise Block("Shell syntax is not supported") from e
    except Exception as e:  # The third-party parser has other failure types.
        raise Block("Shell syntax could not be analyzed") from e
    if len(trees) != 1:
        raise Block("Use one command line")
    if text[: trees[0].pos[0]].strip() or text[trees[0].pos[1] :].strip(" ;"):
        raise Block("Trailing text or comments are not allowed")
    stages = []

    def redirect(node):
        target = node.output
        word = getattr(target, "word", target)
        if (node.type in {">", "&>", ">>"} and word == "/dev/null") or (
            node.type == ">&" and word in (1, 2)
        ):
            return
        raise Block("File redirection is not allowed")

    def visit(node):
        if node.kind in {"pipeline", "list"}:
            for part in node.parts:
                visit(part)
        elif node.kind == "pipe":
            if node.pipe != "|":
                raise Block("Only plain pipes are allowed")
        elif node.kind == "operator":
            if node.op not in {"&&", "||", ";"}:
                raise Block("Background execution is not allowed")
        elif node.kind == "command":
            words = []
            for part in node.parts:
                if part.kind == "redirect":
                    redirect(part)
                    continue
                if part.kind != "word" or any(
                    # scan() proved that a nameless parameter is a literal $.
                    p.kind != "tilde"
                    and not (p.kind == "parameter" and not getattr(p, "value", ""))
                    for p in getattr(part, "parts", [])
                ):
                    raise Block("Dynamic shell words are not allowed")
                words.append(part)
            if not words:
                raise Block("Empty command")
            stages.append(words)
        else:
            raise Block("Compound shell code is not allowed")

    visit(trees[0])
    result = []
    for nodes in stages:
        # A glob that starts with a name could expand into an option.
        globs = [
            any(bare[i] and text[i] in "*?[" for i in range(*n.pos)) for n in nodes
        ]
        loose = any(
            g and not text[n.pos[0] :].startswith(("/", "./", "~/"))
            for g, n in zip(globs, nodes)
        )
        result.append(([n.word for n in nodes], nodes, any(globs), loose))
    simple = trees[0].kind == "command" and len(trees[0].parts) == len(result[0][0])
    return result, simple


def options(args, short="", valued="", glued="", long="", most=None):
    """Allowlist getopt parsing. valued takes an argument, glued an attached one."""
    names = set(long.split())
    operands = []
    i = 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg == "--":
            operands += args[i:]
            break
        if arg.startswith("--"):
            if arg[2:].split("=", 1)[0] not in names:
                raise Block(f"Option {arg} is not on the read-only list")
        elif arg.startswith("-") and arg != "-":
            for j, c in enumerate(arg[1:], 1):
                if c in valued:
                    if j == len(arg) - 1:
                        i += 1
                    break
                if c in glued:
                    break
                if c not in short:
                    raise Block(f"Option -{c} is not on the read-only list")
        else:
            operands.append(arg)
    if most is not None and len(operands) > most:
        raise Block("Unexpected operand")
    return operands


def simple_tool(**spec):
    return lambda args: options(args, **spec)


def verbs(allowed, **spec):
    allowed = set(allowed.split())

    def check(args):
        operands = options(args, **spec)
        if (operands[0] if operands else "") not in allowed:
            raise Block("Subcommand is not read-only")

    return check


def exact(pattern):
    def check(args):
        if not re.fullmatch(pattern, " ".join(args)):
            raise Block("Arguments are not on the read-only list")

    return check


def sed(args):
    if any(a.startswith("-e") for a in args):
        raise Block("Use one sed expression")
    operands = options(args, short="nErsz", long="quiet silent regexp-extended")
    if not operands:
        raise Block("Missing sed script")
    script = operands[0]
    if not SED_READ.fullmatch(script) and not substitution(script, "gpiI0123456789"):
        raise Block("sed script is not on the read-only list")


def substitution(script, flags):
    """Accept one s command. The w and e flags write files or run programs."""
    m = re.fullmatch(
        r"s([/|,#:])((?:\\.|(?!\1)[^\\])*)\1((?:\\.|(?!\1)[^\\])*)\1(\w*)", script
    )
    return bool(m) and set(m[4]) <= set(flags)


def awk(args):
    operands = options(args, valued="Fv")
    if not operands:
        raise Block("Missing awk program")
    program = operands[0].replace(">=", "")
    if re.search(r"[>|@]|system|getline", program):
        raise Block("awk program could write files or start programs")


def find(args):
    i = 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg == "-delete" or arg.startswith(("-ok", "-fprint", "-fls", "-execdir")):
            raise Block(f"find {arg} changes state")
        if arg == "-exec":
            ends = [j for j in range(i, len(args)) if args[j] in {";", "+"}]
            if not ends or base(args[i]) not in SAFE:
                raise Block("find -exec only allows read-only tools")
            i = ends[0] + 1


def xargs(args):
    i = 0
    while i < len(args) and args[i].startswith("-"):
        if args[i] in {"-n", "-I", "-L"}:
            i += 1
        elif not re.fullmatch(r"-[0rt]+|-n\d+|--null|--no-run-if-empty", args[i]):
            raise Block("xargs option is not on the read-only list")
        i += 1
    if i >= len(args) or base(args[i]) not in SAFE:
        raise Block("xargs only allows read-only tools")


def ip(args):
    while args and re.fullmatch(
        r"-(s|d|4|6|br|brief|o|j|p|stats|details|oneline|json|pretty|color|c)", args[0]
    ):
        args = args[1:]
    objects = "a addr address r route l link n neigh rule maddr netns".split()
    if (
        not args
        or args[0] not in objects
        or args[1:2]
        and args[1] not in {"show", "list", "ls", "get"}
        or not all(re.fullmatch(r"[\w.:/@-]+", a) for a in args)
    ):
        raise Block("ip arguments are not read-only")


def date(args):
    i = 0
    while i < len(args):
        if args[i] in {"-d", "--date", "-r", "--reference"}:
            i += 1
        elif not re.fullmatch(
            r"\+.*|-u|--utc|-R|-I\w*|--iso-8601(=\w+)?|--rfc-3339=\w+|--date=.*|-d.+",
            args[i],
        ):
            raise Block("date arguments could set the clock")
        i += 1


def apt(args):
    simulate = {"-s", "--simulate", "--dry-run", "--just-print", "--no-act"}
    operands = options(
        args,
        short="saqyn",
        long="simulate dry-run just-print no-act installed upgradable all-versions "
        "names-only quiet full recurse no-recommends no-install-recommends only-upgrade",
    )
    verb = operands[0] if operands else ""
    if verb in set("list show search policy depends rdepends madison showpkg".split()):
        return
    changes = "install upgrade full-upgrade dist-upgrade remove purge autoremove"
    if verb in changes.split() and simulate & set(args):
        return
    raise Block("This package operation is not supported")


def dpkg(args):
    allowed = "-l -s -L -S -p -V -C -W --list --status --listfiles --search --verify"
    allowed += " --audit --get-selections --print-architecture --show --version"
    if not args or args[0] not in allowed.split():
        raise Block("dpkg operation is not read-only")
    if any(
        a.startswith("-") and not re.match(r"-f=?.|--showformat=", a) for a in args[1:]
    ):
        raise Block("dpkg option is not on the read-only list")


def ping(args):
    if not re.search(r"(^| )-c ?(10|[1-9])( |$)", " ".join(args)):
        raise Block("ping needs -c with at most 10 packets")
    options(args, short="n46q", valued="cW", most=1)


def top(args):
    if not re.search(r"-\w*b", " ".join(args)) or not re.search(
        r"-\w*n ?[1-3]( |$)", " ".join(args)
    ):
        raise Block("top needs batch mode with at most 3 iterations")
    options(args, short="bcHi1", valued="nopuUw", most=0)


def sysctl(args):
    if any("=" in a for a in options(args, short="aneN", long="all values")):
        raise Block("sysctl would change a kernel setting")


UNIT_READ = "status show cat is-active is-enabled is-failed is-system-running "
UNIT_READ += "list-units list-unit-files list-timers list-sockets list-dependencies "
UNIT_READ += "list-jobs get-default"
PAGER = r"( ?--no-pager)?"
READ = {
    "sort": simple_tool(
        short="bdfghiMnRrVcCmsuz",
        valued="ktS",
        long="numeric-sort reverse unique key field-separator human-numeric-sort "
        "ignore-case version-sort",
    ),
    "uniq": simple_tool(
        short="cdDuiz", valued="fsw", long="count repeated unique", most=1
    ),
    "tree": simple_tool(
        short="adfpugshDFNQrtxilnC",
        valued="LIP",
        long="noreport dirsfirst du prune inodes",
    ),
    "shuf": simple_tool(short="erz", valued="in", long="echo head-count input-range"),
    "file": simple_tool(
        short="bikLhszrN0", valued="Fe", long="brief mime mime-type mime-encoding"
    ),
    "hostname": simple_tool(
        short="IifsdA", long="fqdn short all-ip-addresses domain", most=0
    ),
    "ss": simple_tool(
        short="tulpnaxsemioH460rOZ",
        valued="Af",
        long="listening tcp udp processes numeric all unix summary extended memory info "
        "options no-header ipv4 ipv6 family",
    ),
    "dmesg": simple_tool(
        short="THkuxeLtdSP",
        valued="lf",
        long="ctime human kernel level facility since until color nopager decode reltime",
        most=0,
    ),
    "journalctl": simple_tool(
        short="ekqrxafm0123456789",
        valued="upogtSUcF",
        glued="bn",
        long="no-pager since until unit lines priority boot list-boots disk-usage grep "
        "output reverse catalog dmesg identifier no-hostname utc all quiet no-full full "
        "fields field follow pager-end system case-sensitive output-fields",
    ),
    "systemctl": verbs(
        UNIT_READ + " ",
        short="alqr",
        valued="tpnoP",
        long="failed all no-pager type state property value full lines plain no-legend "
        "reverse after before recursive output quiet",
    ),
    "ufw": exact(r"status( verbose| numbered)?|show added"),
    "iptables": exact(r"((-t \w+|-[LSnvx]+|--line-numbers|[A-Za-z][\w-]*) ?)+"),
    "crontab": exact(r"-l|-u [\w.-]+ -l|-l -u [\w.-]+"),
    "mount": exact(r"(-l)?( ?-t [\w.,]+)?"),
    "swapon": exact(r"-s|--show(=[\w,]+)?( --\w+)*"),
    "ifconfig": exact(r"(-a|[\w.:-]+)?"),
    "route": exact(r"(-n)?"),
    "arp": exact(r"(-[ane]+)?"),
    "sensors": exact(r"(-[ujfA]+)?"),
    "chage": exact(r"-l [\w.-]+"),
    "apt-mark": exact(r"show(hold|auto|manual)( [\w.+-]+)*"),
    "hostnamectl": exact(rf"(status)?{PAGER}"),
    "timedatectl": exact(rf"(status|show|list-timezones|timesync-status)?{PAGER}"),
    "localectl": exact(rf"(status|list-locales)?{PAGER}"),
    "resolvectl": exact(rf"(status|statistics|dns|domain)?{PAGER}"),
    "networkctl": exact(rf"(status|list)?{PAGER}"),
    "loginctl": exact(
        rf"(list-(sessions|users|seats)|(session|user)-status [\w.-]+)?{PAGER}"
    ),
    "systemd-analyze": exact(rf"(time|blame|critical-chain)?{PAGER}"),
    "lsof": simple_tool(short="anPltUNR", valued="pcugd", glued="is"),
    "find": find,
    "xargs": xargs,
    "sed": sed,
    "awk": awk,
    "ip": ip,
    "date": date,
    "ping": ping,
    "top": top,
    "sysctl": sysctl,
    "apt": apt,
    "apt-get": apt,
    "apt-cache": apt,
    "dpkg": dpkg,
    "dpkg-query": dpkg,
}
READ["ip6tables"] = READ["iptables"]


def base(word):
    """Accept bare names and tools in system directories only."""
    m = re.fullmatch(r"(?:(?:/usr)?/s?bin/)?([a-zA-Z0-9][\w.+-]*)", word)
    if not m:
        raise Block("Program path is not trusted")
    return m[1]


def unit_flag(args):
    # systemctl with only listing options means list-units.
    return args and all(a.startswith("-") for a in args)


def read_only(text, user):
    """Return (script, as_root) or raise Block. sudo is dropped, never executed."""
    stages, _ = parse(text)
    edits = []
    needs_root = False
    pure = True
    for words, nodes, _, loose in stages:
        if words[0] == "sudo":
            if len(words) < 2 or words[1].startswith("-"):
                raise Block("sudo options are not allowed")
            edits.append((nodes[0].pos[0], nodes[1].pos[0], ""))
            words, nodes = words[1:], nodes[1:]
        tool, args = base(words[0]), words[1:]
        if tool not in SAFE:
            if tool not in READ:
                raise Block(f"{tool} is not an allowed command")
            if loose:
                raise Block("Start the wildcard with ./ or a full path")
            if tool == "systemctl" and (not args or unit_flag(args)):
                args = ["list-units", *args]
            READ[tool](args)
        if tool == "crontab" and "-u" not in args:
            edits.append((nodes[0].pos[1], nodes[0].pos[1], f" -u {user}"))
        if tool in PRIVILEGED:
            needs_root = True
        elif tool not in FILTERS:
            pure = False
        if tool != "systemctl" and any("/" in a or a[:2] in {"..", "~"} for a in args):
            pure = pure and tool in {"journalctl"}
    for start, end, value in sorted(edits, reverse=True):
        text = text[:start] + value + text[end:]
    # Mixed pipelines run as the caller so file permissions still apply.
    return text, needs_root and pure
