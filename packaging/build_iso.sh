#!/usr/bin/env bash
# Build a Debian live ISO with both packages. Needs root and a Linux filesystem.
set -euo pipefail
cd "$(dirname "$0")/.."
src=$PWD
version=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml)
work=${WORK:-/work}/iso
mkdir -p "$work"
cd "$work"
lb clean --all >/dev/null 2>&1 || true
rm -rf config
lb config \
  --distribution trixie \
  --architectures amd64 \
  --archive-areas main \
  --binary-images iso-hybrid \
  --bootloaders "syslinux grub-efi" \
  --debian-installer none \
  --apt-recommends false \
  --apt-indices false \
  --memtest none \
  --chroot-squashfs-compression-type zstd \
  --security true \
  --updates true \
  --image-name sysai \
  --iso-application SysAI \
  --iso-volume SYSAI \
  --bootappend-live "boot=live components hostname=sysai username=user console=ttyS0,115200 console=tty0"
put() { sed 's/\r$//' "$src/packaging/iso/$1" > "config/$2"; }
mkdir -p config/includes.chroot/etc/live/config.conf.d
put packages.list package-lists/sysai.list.chroot
put sysai.conf includes.chroot/etc/live/config.conf.d/sysai.conf
put motd includes.chroot/etc/motd
put 0100-check.hook.chroot hooks/normal/0100-sysai-check.hook.chroot
put 0100-menu.hook.binary hooks/normal/0100-sysai-menu.hook.binary
chmod +x config/hooks/normal/0100-sysai-*
cp "$src/dist/sysai_${version}_amd64.deb" "$src/dist/sysai-model_1.0_all.deb" \
  config/packages.chroot/
lb build
iso=$(ls sysai-*.iso)
cp "$iso" "$src/dist/sysai-$version-amd64.iso"
cd "$src/dist"
sha256sum "sysai-$version-amd64.iso" "sysai_${version}_amd64.deb" \
  sysai-model_1.0_all.deb > SHA256SUMS
cat SHA256SUMS
