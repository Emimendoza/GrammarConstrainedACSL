#!/usr/bin/env bash
set -euo pipefail
# Extract the official relocatable bundle locally. The upstream installer also
# creates home-directory links; --noexec avoids those unrelated writes.
destination=${1:?usage: install-frama-c.sh destination cache-directory}
cache_dir=${2:?usage: install-frama-c.sh destination cache-directory}
if [[ -x "$destination/bin/frama-c" ]]; then
    "$destination/bin/frama-c" -version | grep -E '^33\.0 \(Arsenic\)$'
    exit 0
fi
if [[ $(uname -s) != Linux || $(uname -m) != x86_64 ]]; then
    echo 'The bundled installer requires Linux x86_64; provide Frama-C 33.0 via FRAMAC instead.' >&2
    exit 1
fi
if [[ -e "$destination" ]]; then
    echo "Incomplete destination exists: $destination; use a fresh destination." >&2
    exit 1
fi
mkdir -p "$cache_dir" "$(dirname "$destination")"
archive="$cache_dir/frama-c-linux-x86-64-33.0-Arsenic.run"
if [[ ! -f "$archive" ]]; then
    curl -fSL --retry 2 --max-time 300 \
        https://frama-c.com/download/frama-c-linux-x86-64-33.0-Arsenic.run \
        -o "$archive.part"
    mv "$archive.part" "$archive"
fi
printf '%s  %s\n' c754c31bb32d151acf7db3bcfdc5181b076bdbff813b19049e984f639eba3735 "$archive" | sha256sum -c -
sh "$archive" --quiet --noexec --target "$destination"
"$destination/bin/frama-c" -version | grep -E '^33\.0 \(Arsenic\)$'
