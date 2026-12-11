#!/usr/bin/env bash
set -euo pipefail
root=${1:-_build/provers}
mkdir -p "$root/bin" "$root/downloads"
if [[ ! -f "$root/downloads/alt-ergo" ]]; then
 curl -fSL --retry 2 https://github.com/OCamlPro/alt-ergo/releases/download/v2.6.5/alt-ergo-v2.6.5-x86_64-linux-musl -o "$root/downloads/alt-ergo"
fi
if [[ ! -f "$root/downloads/cvc5.zip" ]]; then
 curl -fSL --retry 2 https://github.com/cvc5/cvc5/releases/download/cvc5-1.2.1/cvc5-Linux-x86_64-static.zip -o "$root/downloads/cvc5.zip"
fi
printf '%s  %s\n' 3bc59972fedd570da07c0a3b9a9e778f7c20050edecb1a1ce3290d63f64a20d3 "$root/downloads/alt-ergo" 6d44abc233980a14d72cc5809287d27c3335b1d6ee863381d0b5ffcbd0d8de56 "$root/downloads/cvc5.zip" | sha256sum -c -
cp "$root/downloads/alt-ergo" "$root/bin/alt-ergo"
python3 - "$root" <<'PY'
from pathlib import Path
import sys,zipfile
root=Path(sys.argv[1])
with zipfile.ZipFile(root/'downloads/cvc5.zip') as archive: archive.extractall(root/'cvc5')
p=root/'cvc5/cvc5-Linux-x86_64-static/bin/cvc5';p.chmod(0o755)
link=root/'bin/cvc5';link.unlink(missing_ok=True);link.symlink_to('../cvc5/cvc5-Linux-x86_64-static/bin/cvc5')
PY
chmod +x "$root/bin/alt-ergo"
