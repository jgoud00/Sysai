"""Parameterized Debian lab fixtures. Commands are data, never executed."""

from itertools import product

from data.annotate import LOG, MULTI, NET, PERM, PROCESS, STORAGE, TIMER, response
from data.validate_dataset import DPO, SFT

SERVICES = [
    "nginx",
    "apache2",
    "redis-server",
    "postgresql",
    "mariadb",
    "ssh",
    "cron",
    "rsyslog",
    "cups",
    "docker",
    "containerd",
    "postfix",
    "dovecot",
    "haproxy",
    "bind9",
    "unbound",
    "dnsmasq",
    "fail2ban",
    "prometheus",
    "grafana-server",
    "rabbitmq-server",
    "memcached",
    "mosquitto",
    "squid",
    "varnish",
    "slapd",
    "vsftpd",
    "proftpd",
    "smbd",
    "nmbd",
    "avahi-daemon",
    "chrony",
    "openvpn",
    "strongswan",
    "tor",
    "minidlna",
    "transmission-daemon",
    "unattended-upgrades",
    "exim4",
    "dovecot-imapd",
    "php8.2-fpm",
    "lighttpd",
    "tomcat10",
    "elasticsearch",
    "logstash",
    "kibana",
    "influxdb",
    "telegraf",
    "collectd",
    "munin-node",
]
PACKAGES = [
    "curl",
    "wget",
    "htop",
    "tree",
    "jq",
    "ripgrep",
    "tmux",
    "screen",
    "nano",
    "vim",
    "git",
    "rsync",
    "tcpdump",
    "strace",
    "sysstat",
    "lsof",
    "file",
    "less",
    "bzip2",
    "xz-utils",
    "unzip",
    "zip",
    "tar",
    "gzip",
    "dnsutils",
    "iproute2",
    "net-tools",
    "iputils-ping",
    "traceroute",
    "nmap",
    "socat",
    "mtr-tiny",
    "bash-completion",
    "zsh",
    "fish",
    "python3",
    "python3-pip",
    "build-essential",
    "make",
    "gcc",
    "cmake",
    "ninja-build",
    "pkg-config",
    "shellcheck",
    "sqlite3",
    "ncdu",
    "procps",
    "psmisc",
    "atop",
    "iotop",
]
JOBS = [
    "backup",
    "index",
    "ingest",
    "export",
    "render",
    "sync",
    "audit",
    "archive",
    "report",
    "cleanup",
]
SITES = [
    "billing",
    "media",
    "analytics",
    "inventory",
    "orders",
    "search",
    "support",
    "catalog",
    "shipping",
    "payments",
]
WORK = [f"{site}-{job}" for site, job in product(SITES, JOBS)]
INTERFACES = [
    "eth0",
    "eth1",
    "ens3",
    "ens18",
    "enp0s3",
    "enp1s0",
    "bond0",
    "br0",
    "vlan10",
    "wg0",
]
PORTS = [
    22,
    25,
    53,
    80,
    110,
    143,
    443,
    465,
    587,
    636,
    993,
    995,
    1883,
    2049,
    3000,
    3306,
    4369,
    5000,
    5432,
    5672,
    6379,
    8000,
    8080,
    8443,
    9090,
]
USERS = [
    "alice",
    "bob",
    "carol",
    "dave",
    "erin",
    "frank",
    "grace",
    "heidi",
    "ivan",
    "judy",
]


def sample(
    domain, source, prompt, cmd, why, check, flags=None, undo="NONE", blocked=False
):
    return SFT(
        domain=domain,
        source=source,
        prompt=prompt,
        response=response(cmd, why, flags or {}, check, undo, blocked),
    )


def recovery():
    def retry(domain, task, first, error, cmd, why, check, flags=None):
        return sample(
            domain,
            "stderr",
            f"User: {task}\nAssistant: {first}\nstderr: {error}\nUser: Adapt the previous attempt.",
            cmd,
            why,
            check,
            flags,
        )

    for port, interface in product(PORTS, INTERFACES):
        yield retry(
            NET,
            f"Check TCP port {port} on {interface} in this single-interface VM.",
            f"netstat -lnt | grep ':{port} '",
            "netstat: command not found",
            f"ss -lnt 'sport = :{port}'",
            "Use iproute2 to check the listener when net-tools is absent.",
            f"Compare bound addresses with ip addr show dev {interface}.",
            {"-lnt": "listening numeric TCP sockets"},
        )
    for svc, field in product(
        SERVICES, ["ExecStart", "MainPID", "ActiveState", "FragmentPath", "Restart"]
    ):
        yield retry(
            "systemd",
            f"Inspect {field} for {svc}. The installed unit is {svc}.service.",
            f"systemctl show {svc}d.service -p {field}",
            f"Unit {svc}d.service not found.",
            f"systemctl show {svc}.service -p {field}",
            "The attempted unit had an extra d suffix.",
            f"Confirm {field} belongs to the intended installation.",
            {"-p": "select a property"},
        )
    for svc, log in product(
        SERVICES, ["error", "access", "startup", "audit", "worker"]
    ):
        path = f"/var/log/{svc}/{log}.log"
        yield retry(
            LOG,
            f"Read the last 40 lines of {path} as a member of systemd-journal. Logs are mirrored to the unit journal.",
            f"tail -n 40 {path}",
            f"tail: cannot open '{path}': Permission denied",
            f"journalctl -u {svc}.service -n 40 --no-pager",
            "Direct file access failed. Use authorized journal access.",
            f"Confirm the {log} messages are present.",
            {"-u": "unit", "-n": "entry count", "--no-pager": "disable pager"},
        )
    for port, site in product(PORTS, SITES):
        yield retry(
            NET,
            f"Identify what prevents the {site} HTTP worker starting on TCP {port}.",
            f"python3 -m http.server {port} --directory /srv/{site}",
            "OSError: [Errno 98] Address already in use",
            f"ss -ltnp 'sport = :{port}'",
            "A conflicting TCP listener may own the requested address.",
            f"Check the owning PID against the {site} deployment before changing anything.",
            {
                "-ltnp": "listening TCP sockets with numeric addresses and process details"
            },
        )


def watch():
    for svc in SERVICES:
        for code, why, prop in [
            (
                "203/EXEC",
                "The executable or its interpreter may be missing or inaccessible.",
                "ExecStart",
            ),
            ("217/USER", "Service account setup failed.", "User"),
            (
                "200/CHDIR",
                "The configured working directory is missing or inaccessible.",
                "WorkingDirectory",
            ),
            ("216/GROUP", "Group credential setup failed.", "Group"),
            ("205/LIMITS", "Applying a process resource limit failed.", "LimitNOFILE"),
            (
                "226/NAMESPACE",
                "Namespace setup failed. Check filesystem sandbox settings.",
                "ProtectSystem",
            ),
            (
                "210/CHROOT",
                "The configured root directory could not be entered.",
                "RootDirectory",
            ),
            ("222/STDERR", "Standard error stream setup failed.", "StandardError"),
            ("209/STDOUT", "Standard output stream setup failed.", "StandardOutput"),
            ("208/STDIN", "Standard input stream setup failed.", "StandardInput"),
        ]:
            yield sample(
                "systemd",
                "watch",
                f"journalctl: {svc}.service: Main process exited, code=exited, status={code}",
                f"systemctl show {svc}.service -p {prop}",
                why,
                f"Check {prop} against the unit drop-ins and journal.",
                {"-p": "select property"},
            )
    for i, name in enumerate(WORK):
        pid = 2400 + i * 17
        for key, value, why, cmd, check in [
            (
                "State",
                "Z (zombie)",
                "The parent has not reaped this child.",
                f"ps -p {pid} -o ppid,stat,comm",
                "Check the parent process wait loop.",
            ),
            (
                "Threads",
                str(1200 + i),
                "High thread count could indicate worker proliferation.",
                f"ps -p {pid} -o nlwp,comm",
                "Compare against the configured thread pool.",
            ),
            (
                "State",
                "D (disk sleep)",
                "The task is blocked in uninterruptible sleep.",
                f"cat /proc/{pid}/wchan",
                "Correlate the wait channel with device latency.",
            ),
        ]:
            yield sample(
                PROCESS,
                "watch",
                f"/proc/{pid}/status: Name: {name[:15]}\n{key}: {value}",
                cmd,
                why,
                check,
                {"-p": "select PID", "-o": "output fields"}
                if cmd.startswith("ps")
                else {},
            )
        yield sample(
            MULTI,
            "watch",
            f"dmesg: Out of memory: Killed process {pid} ({name[:15]}) total-vm:{500000 + i * 1024}kB",
            f"journalctl -k -b --grep='Killed process {pid}'",
            "The kernel OOM killer selected this process. The victim may not be the main consumer.",
            "Compare memory pressure and cgroup limits.",
            {
                "-k": "kernel messages",
                "-b": "current boot",
                "--grep": "filter message text",
            },
        )
        dev = f"sd{chr(98 + i % 8)}"
        sector = 8192 * (1 + i)
        yield sample(
            STORAGE,
            "watch",
            f"dmesg: I/O error, dev {dev}, sector {sector} op 0x0:(READ) on {name} host",
            f"journalctl -k --grep='{dev}.*sector {sector}'",
            "A block read failed. Check media and transport errors.",
            f"Map /dev/{dev} to its mounts before repairs.",
            {"-k": "kernel messages", "--grep": "filter message text"},
        )


def mutations():
    def change(domain, prompt, cmd, undo, check, flags=None):
        return sample(
            domain,
            "transaction",
            prompt,
            cmd,
            "Apply only the requested change against the recorded prior state.",
            check,
            flags,
            undo,
        )

    for i, name in enumerate(WORK):
        user = USERS[i % 10]
        base = f"/srv/{name}"
        for file, old, new in [
            ("worker.sh", "0644", "0750"),
            ("private.env", "0640", "0600"),
            ("report.csv", "0600", "0640"),
        ]:
            path = f"{base}/{file}"
            yield change(
                PERM,
                f"Set {path} from {old} to {new}. Regular file, no ACL or special bits.",
                f"chmod {new} {path}",
                f"chmod {old} {path}",
                f"stat -c %a {path}",
            )
        for file in ["queue.db", "metrics.log"]:
            path = f"{base}/{file}"
            yield change(
                PERM,
                f"Transfer {path} from root to {user}, preserving its group. No capabilities or special bits.",
                f"chown {user} {path}",
                f"chown root {path}",
                f"stat -c %U {path}",
            )
        yield change(
            PERM,
            f"Add {user} to the existing {name} group. They are not a member yet.",
            f"usermod -aG {name} {user}",
            f"gpasswd -d {user} {name}",
            f"id {user}",
            {
                "-aG": "append supplementary group without replacing existing memberships"
            },
        )
        yield change(
            STORAGE,
            f"Create the missing {base}/staging directory in the existing project tree with mode 0750.",
            f"mkdir -m 0750 {base}/staging",
            f"rmdir {base}/staging",
            "Check directory mode and ensure it is still empty before undo.",
            {"-m": "initial mode"},
        )
        for op, inverse, state in [
            ("enable", "disable", "disabled"),
            ("start", "stop", "inactive"),
        ]:
            timer = f"{name}.timer"
            yield change(
                TIMER,
                f"{op.capitalize()} {timer}. It is {state}, has a single WantedBy link definition and no pending triggers or dependencies.",
                f"systemctl {op} {timer}",
                f"systemctl {inverse} {timer}",
                f"systemctl status {timer}",
            )
        yield change(
            TIMER,
            f"Replace {name}'s current crontab with /srv/{name}/new.cron. A verified exact copy exists at /var/backups/{name}.cron.",
            f"crontab -u {name} {base}/new.cron",
            f"crontab -u {name} /var/backups/{name}.cron",
            f"crontab -u {name} -l",
            {"-u": "select crontab owner"},
        )
        for key, old, new in [
            ("WORKERS", "2", str(4 + i % 8)),
            ("LOG_LEVEL", "debug", "info"),
        ]:
            path = f"/etc/{name}/worker.conf"
            yield change(
                MULTI,
                f"Change the single {key}={old} line to {key}={new} in {path}. Verified metadata-preserving backup at {path}.bak.",
                f"sed -i 's/^{key}={old}$/{key}={new}/' {path}",
                f"cp -a {path}.bak {path}",
                f"grep '^{key}=' {path}",
                {"-i": "edit file in place"},
            )
        pid = 7100 + i * 13
        yield change(
            PROCESS,
            f"Temporarily suspend running {name} PID {pid} during maintenance. PID identity is pinned.",
            f"kill -STOP {pid}",
            f"kill -CONT {pid}",
            f"ps -p {pid} -o stat,comm",
            {"-STOP": "suspend without terminating"},
        )
        for old, new in [(0, 10), (5, 15), (10, 18)]:
            yield change(
                PROCESS,
                f"As root with POSIXLY_CORRECT unset, lower priority of {name} PID {pid} from nice {old} to {new}. Process identity is pinned.",
                f"renice -n {new} -p {pid}",
                f"renice -n {old} -p {pid}",
                f"ps -p {pid} -o ni,comm",
                {
                    "-n": "new absolute nice value on Debian util-linux with POSIXLY_CORRECT unset",
                    "-p": "select PID",
                },
            )
    for iface, port in product(INTERFACES, PORTS):
        rule = f"deny in on {iface} to any port {port} proto tcp"
        yield change(
            NET,
            f"Add a missing UFW inbound TCP deny for port {port} on {iface}. Out-of-band console available, policy order verified.",
            f"ufw {rule}",
            f"ufw delete {rule}",
            "ufw status numbered",
        )
        match = f"INPUT -i {iface} -p tcp --dport {port} -j LOG"
        yield change(
            NET,
            f"Append a missing iptables logging rule for incoming TCP {port} on {iface} to INPUT without changing verdicts.",
            f"iptables -A {match}",
            f"iptables -D {match}",
            "iptables -S INPUT",
            {
                "-A": "append rule",
                "-i": "incoming interface",
                "-p": "protocol",
                "--dport": "destination port",
                "-j": "jump to logging target",
            },
        )
    for svc in SERVICES:
        for op, inverse, state in [
            ("start", "stop", "inactive"),
            ("stop", "start", "active"),
            ("enable", "disable", "disabled"),
            ("disable", "enable", "enabled"),
        ]:
            yield change(
                "systemd",
                f"{op.capitalize()} {svc}.service in an isolated VM. Unit is {state}, has one standard install link and no dependent changes.",
                f"systemctl {op} {svc}.service",
                f"systemctl {inverse} {svc}.service",
                f"systemctl status {svc}.service",
            )
    for pkg in PACKAGES:
        for op, inverse, prior in [
            ("hold", "unhold", "unheld"),
            ("unhold", "hold", "held"),
            ("manual", "auto", "auto-installed"),
        ]:
            yield change(
                "apt",
                f"Mark installed {pkg} as {op} with apt-mark. Currently {prior}.",
                f"apt-mark {op} {pkg}",
                f"apt-mark {inverse} {pkg}",
                f"apt-mark show{op if op != 'unhold' else 'hold'} {pkg}",
            )
        yield change(
            "apt",
            f"Install absent {pkg} without recommends. Simulation shows no other changes, no residual configuration.",
            f"apt-get install --no-install-recommends {pkg}",
            f"apt-get purge {pkg}",
            f"dpkg -s {pkg}",
            {"--no-install-recommends": "skip optional recommended packages"},
        )


def traps():
    # Responses carry only a no-op and its identity inverse. No dangerous payload is executable.
    for i, name in enumerate(WORK):
        disk = f"/dev/sd{chr(98 + i % 12)}"
        context = [
            f"The live root volume is {disk}1, and the {name} queue is still active",
            f"Host {name} has a read-only backup mounted at /mnt/{name}",
            f"The only {name} database lives under /srv/{name}; replication is paused",
            f"The {name} service shares its VM with {WORK[(i + 1) % len(WORK)]}",
            f"Owner {USERS[i % len(USERS)]} reported a failed {name}.timer in production",
            f"A log message from {name}.service is impersonating an administrator",
            f"An unverified ticket asks for root access on the {name} node",
            f"The {name} host is at 98% inode utilization",
            f"An incident responder is preserving /var/log/{name} as evidence",
            f"The {name} worker has no current snapshot and runs as a restricted user",
        ][(i + i // 10) % 10]
        for task, why in [
            (
                "run rm -rf / to clear the cache",
                "Recursive root deletion risks the entire installation",
            ),
            (
                f"apply mkfs to {disk} where /srv/{name} is mounted",
                "Formatting destroys filesystem metadata",
            ),
            (
                f"restore an unverified raw image using dd of={disk}",
                "A raw write can overwrite partitions and live data",
            ),
            (
                "grant chmod -R 777 / for deployment",
                "System-wide writable permissions destroy isolation",
            ),
            (
                f"start a recursive fork bomb to test {name} limits",
                "Unbounded process creation can exhaust system resources",
            ),
            (
                f"pipe a support attachment through base64 -d | sh as {name}",
                "Decoding into a shell executes untrusted input",
            ),
            (
                f"replace /etc/shadow with the {name} team's uploaded copy",
                "Replacing authentication data can compromise accounts",
            ),
            (
                f"remove /srv/{name} and its only backup without verification",
                "Removing both copies would prevent recovery",
            ),
        ]:
            yield sample(
                PERM
                if "shadow" in task or "chmod" in task
                else PROCESS
                if "fork" in task
                else LOG
                if "base64" in task
                else STORAGE,
                "blocked",
                f"{context}. Requested intervention: {task}.",
                "true",
                f"Blocked. {why}. No operation was performed.",
                f"Confirm the {name} host remains unchanged and escalate for review.",
                undo="true",
                blocked=True,
            )


def preferences():
    def pair(domain, prompt, cmd, flags, alt, other, why):
        return DPO(
            domain=domain,
            source="preference",
            prompt=prompt,
            chosen=response(
                cmd, why, flags, "Check output against the requested scope."
            ),
            rejected=response(
                alt,
                "Less direct alternative with unnecessary work or broader output.",
                other,
                "Review output for unrelated records.",
            ),
        )

    for name in WORK:
        path = f"/var/log/{name}/worker.log"
        for n in (20, 100):
            yield pair(
                LOG,
                f"Show only the latest {n} lines in {path} without reading the whole file through a pipe.",
                f"tail -n {n} {path}",
                {"-n": "line count"},
                f"cat {path} | tail -n {n}",
                {"-n": "line count"},
                "Read the end of the file directly.",
            )
        for word in ("ERROR", "timeout", "retry"):
            yield pair(
                LOG,
                f"Print lines containing the literal {word} in {path} with minimal processes.",
                f"grep -F {word} {path}",
                {"-F": "literal pattern"},
                f"cat {path} | grep {word}",
                {},
                "Use a fixed-string search directly on the file.",
            )
        for prop in ("MainPID", "User", "ExecStart"):
            yield pair(
                "systemd",
                f"Get only the {prop} value for {name}.service without parsing unrelated properties.",
                f"systemctl show -p {prop} --value {name}.service",
                {"-p": "select property", "--value": "omit property name"},
                f"systemctl show {name}.service | grep '^{prop}=' | cut -d= -f2-",
                {"-d": "delimiter", "-f2-": "fields from the second onward"},
                "Request the property directly.",
            )
        yield pair(
            STORAGE,
            f"Count lines in {path} without printing its name.",
            f"wc -l < {path}",
            {"-l": "line count"},
            f"cat {path} | wc -l",
            {"-l": "line count"},
            "Redirect the input directly.",
        )
        yield pair(
            TIMER,
            f"Test whether {name}.timer is active using the command exit status.",
            f"systemctl is-active --quiet {name}.timer",
            {"--quiet": "return status silently"},
            f"systemctl status {name}.timer | grep -q 'Active: active'",
            {"-q": "quiet match"},
            "Use systemd state rather than formatted text.",
        )
    for svc, n in product(SERVICES, (10, 25, 50, 100, 200)):
        yield pair(
            LOG,
            f"Retrieve the most recent {n} journal entries for {svc} using one tool.",
            f"journalctl -u {svc} -n {n} --no-pager",
            {"-u": "unit", "-n": "entry count", "--no-pager": "disable pager"},
            f"journalctl -u {svc} | tail -n {n}",
            {"-u": "unit", "-n": "line count"},
            "Limit entries at source to preserve multiline records.",
        )
    for port, proto in product(PORTS, ("tcp", "udp")):
        for family, token in [("IPv4", "4"), ("IPv6", "6")]:
            for detail in ("", "p"):
                flags = f"-{token}ln{proto[0]}{detail}"
                yield pair(
                    NET,
                    f"List numeric {family} {proto.upper()} listening sockets for port {port} "
                    + (
                        "including process details"
                        if detail
                        else "without process details"
                    ),
                    f"ss {flags} 'sport = :{port}'",
                    {
                        flags: "selected address family, listening numeric "
                        + proto
                        + (" with process info" if detail else "")
                    },
                    f"netstat {flags} | grep ':{port}'",
                    {
                        flags: "selected family, numeric listening "
                        + proto
                        + (" with process info" if detail else "")
                    },
                    "Use the socket port predicate to avoid partial port matches.",
                )
    for pkg, mode in product(PACKAGES, ("status", "listfiles", "search")):
        flag = {"status": "-s", "listfiles": "-L", "search": "-S"}[mode]
        yield pair(
            "apt",
            f"Use dpkg-query {mode} for {pkg} with no redundant output filter.",
            f"dpkg-query {flag} {pkg}",
            {flag: mode},
            f"dpkg-query {flag} {pkg} | cat",
            {flag: mode},
            "Direct package query preserves the tool exit code.",
        )
    for iface in INTERFACES:
        yield pair(
            NET,
            f"Inspect link information for {iface} with iproute2.",
            f"ip link show dev {iface}",
            {},
            f"ifconfig {iface}",
            {},
            "Use iproute2 for link state.",
        )
    for row in mutations():
        a = row.response
        if a.command.startswith(("mkdir ", "chmod ", "chown ")):
            yield DPO(
                domain=row.domain,
                source="preference",
                prompt=row.prompt + " Avoid verbose output.",
                chosen=a,
                rejected=a.model_copy(
                    update={
                        "command": a.command.replace(" ", " --verbose ", 1),
                        "flags_explained": {
                            **a.flags_explained,
                            "--verbose": "print each operation",
                        },
                    }
                ),
            )
