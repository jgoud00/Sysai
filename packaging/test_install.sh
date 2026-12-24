#!/usr/bin/env bash
# Run inside a disposable Debian container or VM with systemd, as root.
# Installs the packages and makes real changes to that system.
set -euo pipefail
dist=${1:-/src/dist}
ok() { echo "PASS  $*"; }
fail() { echo "FAIL  $*"; exit 1; }
apt-get update -qq
apt-get install -y -qq --no-install-recommends "$dist"/sysai_*_amd64.deb \
  "$dist"/sysai-model_*.deb cron sudo acl >/tmp/install.log 2>&1 || { tail -20 /tmp/install.log; fail install; }
id amy >/dev/null 2>&1 || useradd -m amy; usermod -aG sysai amy
id eve >/dev/null 2>&1 || useradd -m eve; groupadd -f project
for i in $(seq 90); do
  systemctl is-active -q sysai-llama && journalctl -u sysai-llama -o cat | grep -q 'listening' && break
  sleep 1
done
for u in sysai sysai-llama sysai-watchd; do systemctl is-active -q $u || { journalctl -u $u | tail -20; fail "$u"; }; done
ok "three services are active"
[ "$(stat -c '%a %U %G' /run/sysai.sock)" = "660 root sysai" ] || fail "socket mode"
runuser -u eve -- sysai status >/dev/null 2>&1 && fail "outsider was allowed"
runuser -u amy -- ls /run/sysai-llama >/dev/null 2>&1 && fail "model socket is exposed"
ok "only group members can connect"
# The model picks the wording, so the change test uses the real daemon with a
# scripted model. Everything after the model is the installed code.
exec /usr/bin/python3 -I /src/packaging/test_changes.py
