#!/usr/bin/env bash
# Build the pinned llama-server. CPU variants are chosen at run time.
set -euo pipefail
commit=372dc5ca157276beb6c67b2e92477e8d662e964a
work=${WORK:-/work}
out=$work/llama
if [ "$(cat "$out/COMMIT" 2>/dev/null)" = "$commit" ]; then exit 0; fi
if [ ! -d "$work/llama.cpp/.git" ]; then git init -q "$work/llama.cpp"; fi
cd "$work/llama.cpp"
git fetch -q --depth 1 https://github.com/ggml-org/llama.cpp.git "$commit"
git checkout -q --detach FETCH_HEAD
test "$(git rev-parse HEAD)" = "$commit"
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DBUILD_SHARED_LIBS=ON -DGGML_NATIVE=OFF -DGGML_BACKEND_DL=ON \
  -DGGML_CPU_ALL_VARIANTS=ON -DLLAMA_OPENSSL=OFF -DLLAMA_BUILD_TESTS=OFF \
  -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_UI=OFF -DLLAMA_USE_PREBUILT_UI=OFF \
  -DCMAKE_BUILD_WITH_INSTALL_RPATH=ON -DCMAKE_INSTALL_RPATH='$ORIGIN'
cmake --build build --target llama-server -j "${JOBS:-$(nproc)}"
cmake --build build -j "${JOBS:-$(nproc)}" --target \
  $(ninja -C build -t targets all | sed -n 's/^\(ggml-cpu-[a-z0-9_]*\): phony$/\1/p')
rm -rf "$out"
mkdir -p "$out"
cp -a build/bin/llama-server build/bin/*.so* "$out/"
strip --strip-unneeded "$out"/llama-server "$out"/*.so
cp LICENSE "$out/LICENSE"
echo "$commit" > "$out/COMMIT"
