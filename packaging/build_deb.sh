#!/usr/bin/env bash
# Build sysai (code and llama-server) and sysai-model (weights) into dist/.
set -euo pipefail
cd "$(dirname "$0")/.."
bash packaging/build_llama.sh
version=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml)
work=${WORK:-/work}
mkdir -p dist

root=$work/sysai-deb
rm -rf "$root"
lib=$root/usr/lib/sysai
mkdir -p "$lib/python" "$root/usr/bin" "$root/DEBIAN" "$root/usr/share/doc/sysai" \
  "$root/usr/lib/systemd/system" "$root/usr/lib/sysusers.d" "$root/usr/share/sysai"
# Text goes through sed so a Windows checkout cannot ship CRLF files.
put() { sed 's/\r$//' "$1" > "$2"; }
for path in app/*.py daemon/*.py daemon/response.gbnf guard/*.py \
  cockpit/__init__.py cockpit/server.py cockpit/static/index.html; do
  mkdir -p "$lib/python/$(dirname "$path")"
  put "$path" "$lib/python/$path"
done
# Debian has no bashlex package, so ship the tested release.
(cd packaging/vendor && sha256sum -c SHA256SUMS)
python3 -m zipfile -e packaging/vendor/bashlex-0.18-py2.py3-none-any.whl "$work/bashlex"
cp -r "$work/bashlex/bashlex" "$lib/python/bashlex"
launcher() {
  cat > "$1" <<PY
#!/usr/bin/python3 -I
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, "/usr/lib/sysai/python")
from $2 import main

sys.exit(main())
PY
}
launcher "$root/usr/bin/sysai" app.cli
launcher "$root/usr/bin/sysai-tui" app.sysai_tui
launcher "$root/usr/bin/sysai-cockpit" cockpit.server
launcher "$lib/sysaid" daemon.sysaid
launcher "$lib/sysai-watchd" daemon.watchd
cp -a "$work/llama" "$lib/llama"
rm "$lib/llama/LICENSE"
for unit in sysai sysai-llama sysai-watchd; do
  put "daemon/$unit.service" "$root/usr/lib/systemd/system/$unit.service"
done
cat > "$root/usr/lib/sysusers.d/sysai.conf" <<'C'
g sysai -
u sysai-watchd - "SysAI incident watcher"
C
put shell/aish.sh "$root/usr/share/sysai/aish.sh"
{
  echo 'SysAI, https://github.com/jgoud00/Sysai'
  echo 'GPL version 3. See /usr/share/common-licenses/GPL-3.'
  echo
  echo 'llama-server is built from https://github.com/ggml-org/llama.cpp'
  echo "at commit $(cat "$work/llama/COMMIT"), under this license:"
  echo
  cat "$work/llama/LICENSE"
  echo
  echo 'python/bashlex is release 0.18 of https://github.com/idank/bashlex,'
  echo 'GPL version 3 or later. See /usr/share/common-licenses/GPL-3.'
} > "$root/usr/share/doc/sysai/copyright"
for script in postinst prerm postrm; do
  put "packaging/debian/$script" "$root/DEBIAN/$script"
done
# Resolve library packages from the binaries themselves.
mkdir -p "$work/shlibs/debian"
echo 'Source: sysai' > "$work/shlibs/debian/control"
libs=$(cd "$work/shlibs" && dpkg-shlibdeps -O --ignore-missing-info \
  -l"$lib/llama" "$lib/llama/llama-server" "$lib/llama"/*.so 2>/dev/null |
  sed -n 's/^shlibs:Depends=//p')
test -n "$libs"
finish() {
  find "$1" -type d -exec chmod 755 {} +
  find "$1" -type f -exec chmod 644 {} +
  chmod 755 "$1"/DEBIAN/p* 2>/dev/null || true
  (cd "$1" && find usr -type f -exec md5sum {} + > DEBIAN/md5sums)
  chmod 644 "$1/DEBIAN/md5sums"
}
finish "$root"
chmod 755 "$root"/usr/bin/* "$lib/sysaid" "$lib/sysai-watchd" "$lib/llama/llama-server"
cat > "$root/DEBIAN/control" <<C
Package: sysai
Version: $version
Architecture: amd64
Maintainer: SysAI Project <root@localhost>
Section: admin
Priority: optional
Installed-Size: $(du -sk --exclude=DEBIAN "$root" | cut -f1)
Depends: python3 (>= 3.11), python3-pydantic (>= 2.7), python3-fastapi, python3-uvicorn, systemd, iproute2, procps, $libs
Recommends: sysai-model
Description: offline Linux administration assistant
 A local language model suggests commands. A guard allows only known safe
 commands and reversible changes, and every change needs approval and a snapshot.
C
dpkg-deb --root-owner-group -Zxz --build "$root" "dist/sysai_${version}_amd64.deb"

model=models/sysai-Q4_K_M.gguf
want=f97405448180cc7fcc724c352c50342deb49c053a06bdb670a7dd2e0579afde6
if [ "${SKIP_MODEL:-0}" = 1 ]; then exit 0; fi
root=$work/model-deb
rm -rf "$root"
mkdir -p "$root/usr/share/sysai/models" "$root/usr/share/doc/sysai-model" "$root/DEBIAN"
cp "$model" "$root/usr/share/sysai/models/"
echo "$want  $root/usr/share/sysai/models/sysai-Q4_K_M.gguf" | sha256sum -c -
put packaging/debian/model.copyright "$root/usr/share/doc/sysai-model/copyright"
put data/NOTICE.md "$root/usr/share/doc/sysai-model/NOTICE.md"
put packaging/debian/model.postinst "$root/DEBIAN/postinst"
finish "$root"
cat > "$root/DEBIAN/control" <<C
Package: sysai-model
Version: 1.0
Architecture: all
Maintainer: SysAI Project <root@localhost>
Section: admin
Priority: optional
Installed-Size: $(du -sk --exclude=DEBIAN "$root" | cut -f1)
Enhances: sysai
Description: language model weights for sysai
 Qwen3.5-4B fine-tuned for Debian administration, quantized to Q4_K_M.
C
# Weights do not compress.
dpkg-deb --root-owner-group -Znone --build "$root" dist/sysai-model_1.0_all.deb
rm -rf "$root"
