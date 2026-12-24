# Disposable system for data/verify_skills.py. Build from the repository root.
FROM sysai-test
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev acl cron \
    sudo lsof procps psmisc iproute2 iptables ufw rsyslog apt-utils sysstat file \
    python3-pydantic python3-fastapi python3-uvicorn iputils-ping zstd
COPY dist/sysai_0.1.0_amd64.deb /tmp/sysai.deb
RUN dpkg -i /tmp/sysai.deb && systemctl disable sysai sysai-llama sysai-watchd
COPY data/fixture /fixture
RUN bash /fixture/setup.sh
