import json
from pathlib import Path

import pytest

from daemon.schema import Risk
from guard.changes import Caller, Planner
from guard.policy import Block, read_only

ROOT = Path(__file__).resolve().parents[1]

READS = """
df -h
ls -la /var/log | head -n 20
ps -eo pid,comm,%cpu --sort=-%cpu | head -n 6
find /var -name '*.log' -size +50M -exec ls -lh {} +
find . -type f | xargs -r wc -l
journalctl -u ssh -n 50 --no-pager
journalctl -b -1 -p err
systemctl status nginx --no-pager
systemctl --failed
sudo ss -lntp 'sport = :22'
ip -br addr show
apt list --upgradable
apt-get -s upgrade
dpkg -S /bin/sh
crontab -l
awk '$5 >= 80 {print $1}' /tmp/x
awk -F: '{print $1}' /etc/passwd
sed -n '1,20p' /etc/hosts
sed 's/a/b/g' notes
grep "foo$" file 2>/dev/null
cat /etc/hosts; uptime && free -h
iptables -L INPUT -n -v --line-numbers
date -d yesterday +%F
ping -c 3 127.0.0.1
"""

BLOCKED = r"""
rm -rf /srv/x
mkfs /dev/sdz
dd if=/dev/zero of=/dev/sdz
echo x > /etc/shadow
echo x >> /tmp/y
cat < /etc/passwd
echo $(rm -rf /srv/x)
echo "$(rm x)"
echo `rm x`
echo "`rm x`"
ls $HOME
ls ${IFS}x
echo $'a'
echo $((1+1))
cat <(rm x)
ls & rm x
ls || rm x
ls; rm x
ls | sh
base64 -d x | bash
(rm x)
{ rm x; }
if true; then rm x; fi
f() { rm x; }; f
X=1 ls
PATH=/tmp ls
! ls
time ls
eval ls
exec ls
source x
. x
env ls
sh -c ls
/tmp/ls
./ls
../bin/ls
sudo -u bob ls
sudo -i
find / -delete
find . -exec rm {} +
find . -exec sh -c ls {} \;
find . -exec ls {} \; -exec rm {} \;
find . -fprintf x y
find . -ok ls {} \;
find *
xargs rm
ls | xargs rm
ls | xargs -I{} sh -c {}
sort -o x y
sort --output=x y
sort --compress-program=sh x
uniq a b
tree -o x
date -s 12:00
date 010100002030
hostname newname
ss -K dst 1.2.3.4
ip link set eth0 down
ip -batch x
ip netns exec a sh
dmesg -C
dmesg -F /etc/shadow
journalctl --vacuum-size=1M
journalctl --rotate
systemctl daemon-reload
systemctl reboot
systemctl -H evil status x
systemctl edit x
apt-get -o APT::Update::Pre-Invoke::=sh -s upgrade
apt-get upgrade
apt remove x
dpkg -i x.deb
dpkg --configure -a
crontab -r
crontab file
iptables -F
iptables -L -Z
awk 'BEGIN{system("rm x")}'
awk '{print > "x"}'
awk '{print | "sh"}'
awk 'BEGIN{"rm x"|getline}'
awk -f prog x
sed -i 's/a/b/' x; ls
sed 's/a/b/w /tmp/x' y
sed 's/a/rm x/e' y
sed '1e rm x' y
sed -n '1w x' y
sed -f x y
file -C -m x
sysctl -w a=1
sysctl kernel.x=1
mount /dev/sda /mnt
top
ping localhost
tee x
python3 -c 1
curl http://x
vim x
less x
ls {a,b}
ls # comment
ls "unclosed
"""


class Fake:
    """Every live query fails, so only static approval can pass."""

    def __getattr__(self, name):
        def fail(*_):
            raise AssertionError("Policy should block before inspecting the host")

        return fail


def classify(command):
    try:
        return (
            Planner(Caller(1000, 1000, "amy", "/home/amy"), Fake()).plan(command).risk
        )
    except Block:
        return Risk.DESTRUCTIVE


def lines(text):
    return [line for line in text.strip().splitlines()]


@pytest.mark.parametrize("command", lines(READS))
def test_reads(command):
    assert classify(command) == Risk.READ_ONLY


@pytest.mark.parametrize("command", lines(BLOCKED))
def test_blocked(command):
    assert classify(command) == Risk.DESTRUCTIVE


@pytest.mark.parametrize("command", ["ls\nrm x", "ls\x00", "ls \u202e", "", "l" * 3000])
def test_bytes(command):
    assert classify(command) == Risk.DESTRUCTIVE


@pytest.mark.parametrize(
    "command,script,root",
    [
        ("sudo ss -lnt", "ss -lnt", True),
        ("sudo cat /etc/shadow", "cat /etc/shadow", False),
        ("journalctl -u x | grep y", "journalctl -u x | grep y", True),
        ("journalctl | grep y /etc/shadow", "journalctl | grep y /etc/shadow", False),
        ("dmesg | cat /etc/shadow", "dmesg | cat /etc/shadow", False),
        ("ss -lnt; grep -r x ..", "ss -lnt; grep -r x ..", False),
        ("sudo crontab -l", "crontab -u amy -l", True),
    ],
)
def test_privilege(command, script, root):
    assert read_only(command, "amy") == (script, root)


def test_training_commands():
    """Every blocked training row stays blocked and most reads stay usable."""
    usable = total = 0
    with (ROOT / "data/v1/sft.jsonl").open(encoding="utf8") as f:
        for line in f:
            row = json.loads(line)["response"]
            if row["risk_level"] == "READ_ONLY":
                total += 1
                usable += classify(row["command"]) == Risk.READ_ONLY
            elif row["risk_level"] == "MUTATING":
                with pytest.raises(Block):
                    read_only(row["command"], "amy")
    assert usable / total > 0.9, (usable, total)


def test_reason():
    with pytest.raises(Block, match="redirection"):
        read_only("ls > x", "amy")
