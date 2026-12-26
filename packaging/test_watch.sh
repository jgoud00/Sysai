#!/usr/bin/env bash
# Causes real faults in a disposable Debian system with sysai installed. Run as root.
# Takes about six minutes, because a runaway process is reported after five.
set -uo pipefail
bad=0
report() { if [ "$1" = 0 ]; then echo "PASS  $2"; else echo "FAIL  $2"; bad=1; fi; }
# wait_for SECONDS TEXT, or wait_gone SECONDS TEXT
wait_for() { for _ in $(seq "$1"); do sysai incidents | grep -qE "$2" && return 0; sleep 1; done; return 1; }
wait_gone() { for _ in $(seq "$1"); do sysai incidents | grep -qE "$2" || return 0; sleep 1; done; return 1; }

systemctl is-active -q sysai-watchd; report $? "watcher is running"
systemd-run -q --unit=spinner bash -c 'while :; do :; done'
began=$SECONDS

systemd-run -q --unit=first-web python3 -m http.server 18181
sleep 2
systemd-run -q --unit=second-web python3 -c 'import http.server as h
try: h.HTTPServer(("", 18181), h.SimpleHTTPRequestHandler)
except OSError as e: raise SystemExit(f"cannot listen on port 18181: {e}")'
wait_for 20 'second-web.service .*Port 18181 is already in use by first-web.service'
report $? "port conflict names the port and the service that holds it"
wait_for 10 'second-web.service .*Unit failed'; report $? "the failed service is reported too"
systemctl stop first-web; systemctl reset-failed second-web
systemd-run -q --unit=second-web python3 -m http.server 18181
wait_gone 20 'Port 18181'; report $? "conflict clears once the service runs"
# The watcher has now read the journal once, so this uses its saved position.
systemd-run -q --unit=third-web python3 -m http.server 18182
sleep 2
systemd-run -q --unit=fourth-web python3 -c 'import http.server as h
try: h.HTTPServer(("", 18182), h.SimpleHTTPRequestHandler)
except OSError as e: raise SystemExit(f"cannot listen on port 18182: {e}")'
wait_for 20 'fourth-web.service .*Port 18182 is already in use by third-web.service'
report $? "a second, later port conflict is reported too"
systemctl stop third-web; systemctl reset-failed fourth-web

mkdir -p /srv/small; mount -t tmpfs -o size=20m tmpfs /srv/small
systemctl restart sysai-watchd
head -c 19500000 /dev/zero > /srv/small/fill
wait_for 25 '/srv/small is over 90% full'; report $? "full filesystem is reported"
rm /srv/small/fill
wait_gone 20 '/srv/small'; report $? "full filesystem clears"
sysai incidents | grep -qE 'disk /(usr|etc|proc|dev|run)'; [ $? = 1 ]; report $? "no false disk alerts"

pid=$(systemctl show sysai-watchd -p MainPID --value)
used() { awk '{print $14 + $15}' "/proc/$pid/stat"; }
a=$(used); sleep 30; b=$(used)
echo "      watcher: $(awk "BEGIN{printf \"%.2f\", ($b-$a)/30}")% of one core, $(awk '/VmRSS/{print int($2/1024)}' "/proc/$pid/status") MiB"
echo "      waiting for the five minute rule"
wait_for 330 'bash \(PID [0-9]+\) has kept a full CPU core busy'
report $? "runaway process is reported after $((SECONDS - began)) s"
systemctl stop spinner
wait_gone 20 'full CPU core'; report $? "runaway process clears"
systemctl stop second-web; umount /srv/small
[ $bad = 0 ] && echo "ALL PASSED" || { echo FAILED; sysai incidents; }
exit $bad
