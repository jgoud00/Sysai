# Build and test tools. The packages target the same Debian release.
FROM debian:trixie
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential cmake ninja-build git ca-certificates python3 dpkg-dev lintian \
    live-build xorriso mtools dosfstools squashfs-tools isolinux syslinux-common \
    qemu-system-x86 qemu-utils ovmf python3-pexpect file \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
