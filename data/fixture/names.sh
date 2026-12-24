SERVICES=(mariadb:3306 haproxy:8404 grafana:3000 prometheus:9091 rabbitmq:5672 memcached:11211 mosquitto:1883 squid:3128 postfix:2525 dovecot:1143 influxdb:8086 tomcat:8080)
FAILED=(billing-api report-worker search-index mail-relay asset-sync)
TIMERS=(db-dump log-ship cert-renew stock-feed thumb-gen)
