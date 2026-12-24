#!/bin/bash
# Build-time layout of the fixture. Everything here is made up.
set -euo pipefail
source /fixture/names.sh
cc -O1 -o /tmp/svc /fixture/svc.c
units=/etc/systemd/system
for entry in "${SERVICES[@]}"; do
  name=${entry%%:*} port=${entry##*:}
  install -m755 /tmp/svc "/usr/local/bin/$name"
  printf '[Unit]\nDescription=%s test service\nAfter=network.target\n[Service]\nExecStart=/usr/local/bin/%s %s\nUser=daemon\nWorkingDirectory=/\n[Install]\nWantedBy=multi-user.target\n' \
    "$name" "$name" "$port" > "$units/$name.service"
  systemctl enable "$name" 2>/dev/null
done
for name in haproxy squid; do
  mkdir -p "$units/$name.service.d"
  printf '[Service]\nLimitNOFILE=4096\n' > "$units/$name.service.d/limits.conf"
done
i=0
for name in "${FAILED[@]}"; do
  i=$((i + 1))
  start="/bin/sh -c 'echo \"<3>startup failed: cannot read config\" >&2; exit $i'"
  [ $i = 2 ] && start=/usr/local/bin/missing-worker
  printf '[Unit]\nDescription=%s\n[Service]\nExecStart=%s\n[Install]\nWantedBy=multi-user.target\n' \
    "$name" "$start" > "$units/$name.service"
  systemctl enable "$name" 2>/dev/null
done
for name in "${TIMERS[@]}"; do
  printf '[Unit]\nDescription=%s job\n[Service]\nType=oneshot\nExecStart=/bin/echo %s finished\n' \
    "$name" "$name" > "$units/$name.service"
  printf '[Timer]\nOnBootSec=1\nOnCalendar=daily\nPersistent=true\n[Install]\nWantedBy=timers.target\n' \
    > "$units/$name.timer"
  systemctl enable "$name.timer" 2>/dev/null
done
for user in amy ben chloe; do useradd -m "$user"; done
for group in project printing media; do groupadd "$group"; done
usermod -aG project,media amy
usermod -aG sysai amy
echo '15 3 * * * /usr/local/bin/tidy' | crontab -u amy -
echo '0 * * * * root echo db-dump >/dev/null' > /etc/cron.d/db-dump
echo '* * * * * root true' > /etc/cron.d/minute
mkdir -p /var/lib/media/{raw,thumbs} /srv/projects/{web,api} /opt/builds/{old,new} \
  /var/spool/exports/{daily,weekly} /data/{warehouse,tmp} /etc/app
for dir in /var/lib/media/raw /srv/projects/web /opt/builds/old /var/spool/exports/weekly /data/warehouse; do
  head -c 26000000 /dev/zero | tr '\0' x > "$dir/bundle.bin"
  head -c 7000000 /dev/zero | tr '\0' y > "$(dirname "$dir")/part.bin"
done
echo 'mode=live' > /srv/projects/site.conf
printf '#!/bin/sh\ntrue\n' > /opt/builds/release.sh
echo ledger > /data/ledger.db
echo 'debug: false' > /etc/app/service.yaml
chown -R amy:project /srv/projects
chmod 640 /data/ledger.db
setfacl -m u:ben:r /srv/projects/site.conf /data/ledger.db
touch /data/tmp/open.txt /srv/projects/orphan
chmod 666 /data/tmp/open.txt
chown 4242:4242 /srv/projects/orphan
for app in shop crm wiki; do
  mkdir -p "/var/log/$app"
  for i in $(seq 120); do
    printf '2026-01-05 10:%02d:31 INFO request done\n' $((i % 60))
    [ $((i % 7)) = 0 ] && printf '2026-01-05 10:%02d:32 ERROR payment gateway timeout\n' $((i % 60))
    [ $((i % 11)) = 0 ] && printf '2026-01-05 10:%02d:33 ERROR cannot render template\n' $((i % 60))
    [ $((i % 5)) = 0 ] && printf '2026-01-05 10:%02d:34 WARN cache miss rate high\n' $((i % 60))
    true
  done > "/var/log/$app/app.log"
  for i in $(seq 200); do
    code=200; [ $((i % 9)) = 0 ] && code=404; [ $((i % 23)) = 0 ] && code=502
    printf '10.0.0.%d - - [05/Jan/2026:10:22:%02d +0000] "GET /p/%d HTTP/1.1" %d 512\n' \
      $((i % 6 + 1)) $((i % 60)) "$i" "$code"
  done > "/var/log/$app/access.log"
done
