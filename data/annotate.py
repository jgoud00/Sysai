"""Offline corpus annotation only. Never use this as an execution policy."""

import re
import shlex

from data.validate_dataset import SysAIResponse

STORAGE = "storage"
PROCESS = "processes"
NET = "networking/firewall"
PERM = "permissions"
LOG = "log/text pipelines"
MULTI = "multi-step diagnostics"
TIMER = "cron/timers"

TOOLS = {}
FLAGS = {}


def register(domain, names, description, options=""):
    for name in names.split():
        TOOLS[name] = domain, description
        FLAGS[name] = dict(part.split(":", 1) for part in options.split(";") if part)


register(
    STORAGE,
    "find",
    "Search filesystem entries using the specified predicates.",
    "-name:match basename glob;-iname:case-insensitive basename glob;-type:match file type;-maxdepth:limit descent depth;-mindepth:skip shallow entries;-mtime:match modification age in days;-mmin:match modification age in minutes;-size:filter by file size;-print:print matching paths;-print0:NUL-terminate paths;-o:logical OR;-or:logical OR;-a:logical AND;-and:logical AND;-not:negate predicate;-perm:match permission bits;-path:match path pattern;-ipath:case-insensitive path pattern;-prune:skip descending this directory;-user:filter by owner;-group:filter by group;-uid:filter by numeric owner;-gid:filter by numeric group;-ls:list metadata;-regex:match whole path by regex;-iregex:case-insensitive path regex;-empty:match empty files or directories;-atime:access age in days;-amin:access age in minutes;-ctime:status change age in days;-cmin:status change age in minutes;-newer:modified after reference file;-newermt:modified after given time;-daystart:measure ages from midnight;-depth:visit children first;-xdev:stay on one filesystem;-mount:stay on one filesystem;-L:follow symlinks;-P:do not follow symlinks;-H:follow command-line symlinks;-printf:format matching entries;-regextype:set regex dialect;-links:filter by link count;-inum:match inode;-nouser:unmapped owner;-nogroup:unmapped group;-readable:accessible for reading;-writable:accessible for writing;-executable:accessible for execution or search;-fstype:match filesystem type;-lname:match link target;-exec:run the listed inspection on matches",
)
register(
    LOG,
    "shuf",
    "Sample or shuffle input lines.",
    "-e:treat arguments as input lines;-i:generate integer range;-n:limit output lines;-r:sample with replacement;-z:NUL-delimited lines;--head-count:limit output lines;--input-range:generate integer range;--echo:arguments are lines;--repeat:sample with replacement",
)
register(
    LOG,
    "grep",
    "Locate matching text.",
    "-i:ignore case;-v:invert selection;-r:recurse;-R:recurse following links;-l:list matching filenames;-L:list nonmatching filenames;-c:count matching lines;-n:show line numbers;-H:include filenames;-h:suppress filenames;-E:extended regex;-F:literal strings;-P:Perl regex;-o:only matched text;-w:whole words;-x:whole lines;-q:quiet status;-A:lines after;-B:lines before;-C:context lines;-e:specify pattern;-m:limit matches;-a:treat binary as text;--include:filename filter;--exclude:skip matching filenames",
)
register(
    LOG,
    "sort",
    "Order input records.",
    "-n:numeric;-r:reverse;-u:unique;-k:sort key;-t:field separator;-h:human-readable numbers;-f:fold case;-V:version order;-g:general numeric;-z:NUL records;-b:ignore leading blanks;-M:month order;-s:stable sort;-R:random sort",
)
register(
    LOG,
    "cut",
    "Extract selected columns.",
    "-d:delimiter;-f:fields;-c:characters;-b:bytes;-s:skip undelimited lines;--complement:invert selection",
)
register(
    LOG,
    "cat",
    "Read the selected input.",
    "-n:number lines;-b:number nonblank lines;-s:squeeze blank lines;-A:show control characters;-v:show nonprinting characters;-T:show tabs;-E:mark line ends",
)
register(
    LOG,
    "head tail",
    "Read a bounded portion of the input.",
    "-n:number of lines;-c:number of bytes",
)
register(
    LOG,
    "wc",
    "Count input records or units.",
    "-l:lines;-w:words;-c:bytes;-m:characters;-L:maximum line length",
)
register(
    LOG,
    "uniq",
    "Compare adjacent lines.",
    "-c:count occurrences;-d:duplicates only;-u:unique only;-i:ignore case",
)
register(
    LOG,
    "echo",
    "Display literal arguments.",
    "-n:omit trailing newline;-e:interpret escapes;-E:disable escapes",
)
register(
    LOG,
    "seq",
    "Print a numeric sequence.",
    "-s:separator;-w:equal width;-f:number format",
)
register(
    STORAGE,
    "ls",
    "List directory entries.",
    "-l:long listing;-a:include hidden names;-A:omit dot and dot-dot only;-h:human-readable sizes;-t:sort by time;-r:reverse order;-S:sort by size;-d:list directories themselves;-R:recursive;-i:inode numbers;-1:one entry per line;-s:allocated sizes;-F:classify entries;-L:follow links;-n:numeric owner and group;-U:directory order;-X:sort by extension",
)
register(
    STORAGE,
    "du",
    "Measure disk usage.",
    "-s:summary;-h:human-readable sizes;-a:include files;-c:grand total;-d:depth limit;-x:one filesystem;-b:apparent bytes;-k:KiB;-m:MiB;--max-depth:depth limit;--exclude:exclude glob",
)
register(
    STORAGE,
    "df",
    "Inspect filesystem capacity.",
    "-h:human-readable sizes;-i:inode usage;-T:filesystem type;-a:include all filesystems;-P:POSIX layout;-k:KiB;-t:select filesystem type;-x:exclude type;-H:decimal sizes;--total:grand total",
)
register(
    STORAGE,
    "lsblk",
    "Inspect block device topology.",
    "-f:filesystem details;-o:output columns;-a:all devices;-l:list format;-d:omit dependencies",
)
register(
    STORAGE,
    "pwd",
    "Identify the working directory.",
    "-P:physical path;-L:logical path",
)
register(
    STORAGE,
    "stat",
    "Inspect filesystem metadata.",
    "-c:format string;-L:follow links;-f:filesystem status",
)
register(
    STORAGE,
    "realpath readlink",
    "Resolve filesystem paths.",
    "-f:canonical path;-e:require existing path;-m:allow missing components",
)
register(
    PROCESS,
    "free",
    "Summarize memory and swap.",
    "-h:human-readable units;-m:MiB;-g:GiB;-b:bytes;-t:totals;-w:wide layout",
)
register(
    PROCESS,
    "ps",
    "Inspect the process table.",
    "-e:all processes;-f:full format;-o:output columns;-p:select PIDs;-u:effective user;-A:all processes;-C:command name;--sort:sort keys",
)
register(
    PROCESS,
    "uptime",
    "Check elapsed uptime and load.",
    "-p:pretty duration;-s:boot time",
)
register(
    PROCESS,
    "pgrep",
    "Match running processes.",
    "-f:full command line;-x:exact match;-a:show arguments;-l:list names;-u:effective user;-P:parent PID;-c:count",
)
register(
    MULTI,
    "uname",
    "Inspect kernel and platform information.",
    "-a:all fields;-r:kernel release;-s:kernel name;-m:architecture;-v:kernel version;-n:node name;-o:operating system",
)
register(
    MULTI,
    "date",
    "Inspect the clock or format a timestamp.",
    "-u:UTC;-d:parse supplied date;-I:ISO date;--date:parse supplied date",
)
register(MULTI, "nproc lscpu lsusb lspci", "Inspect available hardware information.")
register(PERM, "who whoami groups w", "Inspect user or session information.")
register(
    PERM,
    "id",
    "Inspect user and group identifiers.",
    "-u:user ID;-g:group ID;-G:all groups;-n:display names;-r:real ID",
)
register(
    NET,
    "hostname",
    "Inspect the local host identity.",
    "-I:assigned addresses;-i:resolved address;-f:fully qualified name;-s:short name",
)
register(
    NET,
    "ss",
    "Inspect socket state.",
    "-t:TCP;-u:UDP;-l:listening;-p:process details;-n:numeric addresses;-a:all sockets;-s:summary;-x:Unix sockets",
)
register(
    NET,
    "ip",
    "Inspect local network state.",
    "-s:statistics;-br:brief output;-4:IPv4;-6:IPv6",
)
register("apt", "apt-cache", "Query package metadata.")
register(
    "apt",
    "dpkg",
    "Inspect installed packages.",
    "-l:list packages;-s:package status;-L:list files;-S:find owning package;--list:list packages",
)
register(
    "systemd",
    "systemctl",
    "Inspect unit state.",
    "--failed:failed units;--no-pager:disable pager;--all:include inactive units;-a:include inactive units;-p:property;--type:unit type",
)
register(
    LOG,
    "journalctl",
    "Read journal entries.",
    "-u:unit filter;-b:boot filter;-n:entry count;-p:priority;-k:kernel messages;--no-pager:disable pager;--since:start time;--until:end time;-x:catalog explanations;-e:jump to end",
)
register(TIMER, "crontab", "Read the user schedule.", "-l:list entries")

CHECK = {
    STORAGE: "Check returned paths and filesystem boundaries.",
    PROCESS: "Compare the results with the expected workload.",
    PERM: "Verify identities and access against policy.",
    LOG: "Verify selected records and check for input errors.",
    NET: "Check the expected addresses and port bindings.",
    MULTI: "Compare the result with the host baseline.",
    "apt": "Confirm the package name and version.",
    "systemd": "Check unit status and recent failures.",
    TIMER: "Verify the intended execution schedule.",
}


def response(cmd, diagnosis, flags, check, undo="NONE", blocked=False):
    return SysAIResponse(
        command=cmd,
        diagnosis=diagnosis,
        flags_explained=flags,
        risk_level="DESTRUCTIVE"
        if blocked
        else "READ_ONLY"
        if undo == "NONE"
        else "MUTATING",
        rollback_command=undo,
        needs_followup_check=check,
    )


class Skip(ValueError):
    pass


def explain(tool, args):
    table = FLAGS[tool]
    result = {}
    for arg in args:
        if arg == "--":
            result[arg] = "end of options"
            break
        if tool == "ps" and arg in {"aux", "ax", "auxw"}:
            result[arg] = "BSD process selection and display options"
        if not arg.startswith("-") or arg == "-":
            continue
        if re.fullmatch(r"-\d+[kMGcw]?", arg):
            if tool in {"head", "tail"}:
                result[arg] = "line count"
            elif tool not in {"find", "seq", "cut", "sort", "grep"}:
                raise Skip("numeric option")
            continue
        key = arg.split("=", 1)[0]
        if key in table:
            result[arg] = table[key]
            continue
        if tool == "find" or arg.startswith("--") or "=" in arg:
            raise Skip("unknown flag")
        descriptions = []
        for ch in arg[1:]:
            flag = "-" + ch
            if flag not in table:
                raise Skip("unknown flag")
            descriptions.append(table[flag])
            if flag in {
                "cut": {"-d", "-f", "-b", "-c"},
                "sort": {"-k", "-t"},
                "shuf": {"-i", "-n"},
                "head": {"-n", "-c"},
                "tail": {"-n", "-c"},
                "grep": {"-A", "-B", "-C", "-m", "-e"},
                "du": {"-d"},
                "ps": {"-o", "-p", "-C", "-u"},
            }.get(tool, ()):
                break
        result[arg] = "; ".join(descriptions)
    return result


def inspect(words):
    tool, *args = words
    if tool == "mount" and args or tool == "ifconfig" and len(args) > 1:
        raise Skip("possible state change")
    if tool == "apt" and args[:1] not in (
        ["list"],
        ["show"],
        ["search"],
        ["policy"],
        ["depends"],
    ):
        raise Skip("unverified package change")
    if tool == "git" and args[:1] not in (
        ["diff"],
        ["show"],
        ["log"],
        ["ls-files"],
        ["rev-parse"],
    ):
        raise Skip("unverified git operation")
    if tool not in TOOLS:
        raise Skip("unmapped tool or effect")
    if tool == "date" and any(
        re.fullmatch(r"[0-9]{8,12}(?:[.][0-9]{2})?", a) for a in args
    ):
        raise Skip("possible clock change")
    if (
        tool == "hostname"
        and any(not a.startswith("-") for a in args)
        or tool == "date"
        and args
        and not args[0].startswith(("-", "+"))
    ):
        raise Skip("possible state change")
    if tool == "ip" and not re.fullmatch(
        r"(a|addr|address|route|r|link|l|neigh)( show| list)?", " ".join(args)
    ):
        raise Skip("unverified network operation")
    if tool in {"systemctl", "apt-cache"} and (
        not args
        or args[0]
        not in [
            "status",
            "show",
            "cat",
            "is-active",
            "is-enabled",
            "list-units",
            "list-unit-files",
            "list-timers",
            "--failed",
            "policy",
            "search",
            "depends",
            "rdepends",
            "showpkg",
        ]
    ):
        raise Skip("unverified subcommand")
    if (
        tool == "crontab"
        and args != ["-l"]
        or tool == "dpkg"
        and (not args or args[0] not in FLAGS[tool])
    ):
        raise Skip("unverified package or cron change")
    if (
        tool == "shuf"
        and any(a.startswith(("-r", "--repeat")) for a in args)
        and not any(a.startswith(("-n", "--head-count")) for a in args)
    ):
        raise Skip("unbounded output")
    if tool == "uniq" and len([a for a in args if not a.startswith("-")]) > 1:
        raise Skip("output file")
    if tool == "find" and (
        args.count("-exec") > 1 or ";" in args[:-1] or "exec" in args or "--" in args
    ):
        raise Skip("ambiguous find actions")
    if tool == "find" and "-exec" in args:
        i = args.index("-exec")
        if (
            args[-1] not in {";", "+"}
            or "{}" not in args
            or args[i + 1]
            not in ("ls", "stat", "grep", "cat", "wc", "du", "head", "tail")
        ):
            raise Skip("unverified nested command")
        return explain(tool, args[: i + 1]) | inspect(args[i + 1 : -1])
    return explain(tool, args)


def annotate(prompt, cmd):
    if (
        not prompt
        or len(prompt) > 500
        or len(cmd) > 350
        or re.search(r"[\r\n\x00\x60$<>#&]|[^\x20-\x7e]", cmd)
        or "://" in cmd
    ):
        raise Skip("dynamic or malformed input")
    if re.search(
        r"(?i)/etc/(shadow|gshadow)|/dev/(zero|random|urandom)|/proc/kcore|\.ssh/|\.gnupg/",
        cmd,
    ):
        raise Skip("sensitive or unbounded input")
    if re.search(
        r"\b(wrong way|incorrect command|does not work)\b", prompt, re.IGNORECASE
    ):
        raise Skip("negative example")
    if cmd.startswith(("find ", "sudo find ")):
        cmd = re.sub(
            r"(-i?name\s+)([A-Za-z0-9._*?-]*[*?][A-Za-z0-9._*?-]*)(?=\s|$)",
            r"\1'\2'",
            cmd,
        )
    if ";" in cmd.replace("\\;", "") or re.search(r"(?<!\\)[()]", cmd):
        raise Skip("compound shell")
    try:
        stages = [shlex.split(chunk) for chunk in cmd.split("|")]
    except ValueError as e:
        raise Skip("quoting") from e
    if any(not stage for stage in stages):
        raise Skip("empty stage")
    tool, *args = stages[0]
    if tool == "sudo" and args:
        tool, *args = args
        stages[0] = [tool, *args]
    if tool == "shuf" and not args:
        raise Skip("missing input")
    if tool in {"mv", "cp", "touch"} and re.search(
        r"existing.directory|parent.directory|overwrite|timestamp",
        prompt + " " + cmd,
        re.IGNORECASE,
    ):
        raise Skip("ambiguous destination state")
    if (
        len(stages) == 1
        and tool in {"mkdir", "mv", "cp", "touch"}
        and len(args) == (2 if tool in {"mv", "cp"} else 1)
        and all(
            re.fullmatch(r"[a-zA-Z0-9_][\w./-]*", a)
            and ".." not in a
            and not a.endswith("/")
            for a in args
        )
    ):
        target = args[-1]
        undo = (
            {"mkdir": "rmdir", "touch": "rm", "cp": "rm", "mv": "mv"}[tool]
            + " "
            + target
        )
        if tool == "mv":
            undo += " " + args[0]
        if cmd.startswith("sudo "):
            undo = "sudo " + undo
        return (
            STORAGE,
            prompt
            + " Destination is absent, parents exist and any source is a regular file. No concurrent changes.",
            response(
                cmd,
                "Create or move the requested entry only if the target is absent.",
                {},
                "Verify the destination before any rollback.",
                undo,
            ),
        )
    if (
        len(stages) == 1
        and tool == "systemctl"
        and len(args) == 2
        and args[0] in {"start", "stop", "enable", "disable"}
        and re.fullmatch(r"[\w.-]+", args[1])
    ):
        op, unit = args
        inverse = {
            "start": "stop",
            "stop": "start",
            "enable": "disable",
            "disable": "enable",
        }[op]
        state = {
            "start": "inactive",
            "stop": "active",
            "enable": "disabled",
            "disable": "enabled",
        }[op]
        return (
            "systemd",
            prompt + f" {unit} is {state} with no dependent changes.",
            response(
                cmd,
                "Change the recorded unit state.",
                {},
                f"systemctl status {unit}",
                f"sudo systemctl {inverse} {unit}",
            ),
        )
    if (
        len(stages) == 1
        and tool in {"apt", "apt-get"}
        and args[:1] == ["install"]
        and len(args) > 1
        and all(
            re.fullmatch(r"[\w.+-]+", a) and not a.endswith(("-", "+"))
            for a in args[1:]
        )
    ):
        return (
            "apt",
            prompt
            + " Packages are absent, no residual config, dependencies satisfied, no upgrades or recommends pending.",
            response(
                cmd,
                "Install only the specified missing packages.",
                {},
                "Verify dpkg status and dependency plan.",
                "sudo apt-get purge " + " ".join(args[1:]),
            ),
        )
    flags = {}
    desc = []
    for stage in stages:
        for k, v in inspect(stage).items():
            if k in flags and flags[k] != v:
                raise Skip("ambiguous pipeline flags")
            flags[k] = v
        desc.append(TOOLS[stage[0]][1])
    domain = TOOLS[tool][0]
    return domain, prompt, response(cmd, " ".join(desc), flags, CHECK[domain])


register(
    LOG,
    "diff",
    "Compare two inputs.",
    "-u:unified output;-r:recursive comparison;-q:report only differences;-i:ignore case;-w:ignore whitespace;-y:side by side;-b:ignore spacing changes;-B:ignore blank lines;-N:treat missing files as empty;--brief:only report differences",
)
register(
    LOG,
    "comm",
    "Compare sorted lines.",
    "-1:suppress first-only lines;-2:suppress second-only lines;-3:suppress common lines",
)
register(LOG, "paste", "Combine input lines.", "-s:serial mode;-d:delimiter list")
register(
    LOG,
    "join",
    "Join sorted input on a common key.",
    "-t:field separator;-1:first file key;-2:second file key;-a:include unpaired lines;-v:only unpaired lines;-i:ignore case",
)
register(
    LOG,
    "tr",
    "Transform input characters.",
    "-s:squeeze repeats;-d:delete characters from output;-c:complement set",
)
register(
    LOG, "rev tac zcat bzcat xzcat", "Transform or decompress input to standard output."
)
register(
    LOG, "column", "Format input into columns.", "-t:table mode;-s:input separator"
)
register(
    LOG,
    "base64",
    "Encode or decode data to standard output.",
    "-d:decode;-w:wrap width;--decode:decode",
)
register(
    STORAGE,
    "tree",
    "List directory hierarchy.",
    "-a:include hidden files;-d:directories only;-L:depth limit;-h:readable sizes;-I:exclude pattern",
)
register(
    STORAGE,
    "file",
    "Identify file type.",
    "-b:omit filename;-i:MIME output;-L:follow symlinks;--mime-type:MIME type",
)
register(STORAGE, "basename dirname", "Extract a pathname component.")
register(
    STORAGE,
    "md5sum sha1sum sha256sum sha512sum cksum",
    "Calculate or inspect file checksums.",
    "-c:check supplied digests;-b:binary mode;-t:text mode",
)
register(
    PROCESS,
    "pstree",
    "Inspect the process hierarchy.",
    "-p:process IDs;-a:arguments;-s:parent chain;-u:user changes",
)
register(
    MULTI,
    "which whereis type",
    "Locate a command or its related files.",
    "-a:all matches",
)
register(
    MULTI,
    "arch hostid logname tty lsmod sensors",
    "Inspect the current machine or session.",
)
register(
    NET,
    "netstat",
    "Inspect network tables.",
    "-a:all sockets;-n:numeric output;-t:TCP;-u:UDP;-l:listeners;-p:processes;-r:routing table;-s:statistics;-i:interfaces",
)
register(
    NET,
    "ifconfig",
    "Display network interface settings.",
    "-a:include inactive interfaces",
)
register(
    "apt",
    "dpkg-query",
    "Inspect installed package metadata.",
    "-s:package status;-L:list package files;-S:search package ownership;-l:list packages;-W:show package versions",
)
register(
    "apt",
    "apt",
    "Inspect package information.",
    "--installed:installed packages;--upgradable:packages with updates;-a:all versions",
)
register(
    MULTI,
    "git",
    "Inspect repository history or differences.",
    "--oneline:one line per commit;--graph:draw commit graph;--all:all refs;--stat:file statistics;--summary:change summary;--staged:compare index;--cached:compare index;--name-only:list paths;-p:patch output;-n:limit commits;--decorate:show refs",
)
register(STORAGE, "mount", "Read mount table.")
