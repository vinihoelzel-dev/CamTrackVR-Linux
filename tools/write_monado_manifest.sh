#!/usr/bin/env bash
# Gera bin/openxr_monado-dev.json com caminhos absolutos para os arquivos de bin/.
# Uso: tools/write_monado_manifest.sh [BIN_DIR]   (padrão: <raiz>/bin)
set -Eeuo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
BIN=$(cd -- "${1:-$ROOT/bin}" && pwd -P)
[[ -f $BIN/libopenxr_monado.so ]] || { echo "erro: $BIN/libopenxr_monado.so não existe" >&2; exit 1; }
libmonado=$(ls "$BIN"/libmonado.so.*.*.* 2>/dev/null | head -n1 || true)
{
  echo '{'
  echo '    "file_format_version": "1.0.0",'
  echo '    "runtime": {'
  echo '        "name": "Monado",'
  if [[ -n $libmonado ]]; then
    echo "        \"library_path\": \"$BIN/libopenxr_monado.so\","
    echo "        \"MND_libmonado_path\": \"$libmonado\""
  else
    echo "        \"library_path\": \"$BIN/libopenxr_monado.so\""
  fi
  echo '    }'
  echo '}'
} > "$BIN/openxr_monado-dev.json.tmp"
mv "$BIN/openxr_monado-dev.json.tmp" "$BIN/openxr_monado-dev.json"
