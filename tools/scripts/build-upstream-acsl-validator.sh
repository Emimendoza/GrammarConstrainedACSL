#!/usr/bin/env bash
set -euo pipefail

build_dir=${1:?usage: build-upstream-acsl-validator.sh build_dir [cmake flags]}
shift
readonly rev=b1b770d90d94cad9e9ea5b993bdbc383a522fb28
readonly archive_sha=ae8556670b17c25931cd39eb7c95617650eaf6091bbcff206750583ddde1acb4
readonly url="https://codeload.github.com/ggml-org/llama.cpp/tar.gz/$rev"

mkdir -p "$build_dir/bin"
build_dir=$(cd "$build_dir" && pwd)
source_dir="$build_dir/source-$rev"
archive="$build_dir/llama.cpp-$rev.tar.gz"
tmp=$(mktemp -d "$build_dir/fetch.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT

verify() {
    printf '%s  %s\n' "$archive_sha" "$1" | sha256sum -c -
}

# Use the pinned archive rather than a possibly modified working tree. GitHub's
# download-as-source archives exclude submodule contents.
if [[ ! -f "$archive" ]]; then
    curl --fail --silent --show-error --location --proto '=https' \
        --retry 2 --max-time 120 "$url" -o "$tmp/llama.tar.gz"
    verify "$tmp/llama.tar.gz"
    mv "$tmp/llama.tar.gz" "$archive"
else
    verify "$archive"
fi
if [[ ! -d "$source_dir" ]]; then
    mkdir "$tmp/source"
    tar -xzf "$archive" --strip-components=1 -C "$tmp/source"
    test -f "$tmp/source/CMakeLists.txt"
    mv "$tmp/source" "$source_dir"
fi

cmake -S "$source_dir" -B "$build_dir/llama.cpp" "$@" \
    -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DLLAMA_BUILD_TESTS=ON \
    -DGGML_NATIVE=OFF -DGGML_OPENMP=OFF -DLLAMA_OPENSSL=OFF
cmake --build "$build_dir/llama.cpp" --parallel "${CMAKE_BUILD_PARALLEL_LEVEL:-2}" \
    --target test-gbnf-validator
cp "$build_dir/llama.cpp/bin/test-gbnf-validator" "$tmp/gbnf-validator"
mv "$tmp/gbnf-validator" "$build_dir/bin/gbnf-validator"
