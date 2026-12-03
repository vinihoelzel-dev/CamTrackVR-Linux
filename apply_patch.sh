#!/usr/bin/env bash
# Clona as dependências com código modificado (third_party/) na versão-base
# registrada em orig_patch/<repo>/SOURCE e aplica os patches do CamTrackVR.
#
#   ./apply_patch.sh            clona (se preciso) e aplica; não faz nada se já aplicado
#   ./apply_patch.sh --reset    volta ao commit-base e reaplica (descarta commits locais
#                               da branch camtrackvr; alterações não commitadas barram)
set -Eeuo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
THIRD_PARTY=${THIRD_PARTY_DIR:-$ROOT/third_party}
BRANCH=camtrackvr
RESET=0

for arg in "$@"; do
  case "$arg" in
    --reset) RESET=1 ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) echo "erro: argumento desconhecido: $arg" >&2; exit 2 ;;
  esac
done

apply_repo() {
  local name=$1
  local patch_dir=$ROOT/orig_patch/$name
  local dest=$THIRD_PARTY/$name
  [[ -f $patch_dir/SOURCE ]] || { echo "erro: $patch_dir/SOURCE não existe" >&2; return 1; }

  local url base
  url=$(grep -E '^MONADO_PHONE_URL=' "$patch_dir/SOURCE" | cut -d= -f2-)
  base=$(grep -E '^MONADO_PHONE_BASE=' "$patch_dir/SOURCE" | cut -d= -f2-)
  [[ -n $url && -n $base ]] || { echo "erro: SOURCE incompleto em $patch_dir" >&2; return 1; }

  shopt -s nullglob
  local patches=("$patch_dir"/0*.patch)
  shopt -u nullglob
  (( ${#patches[@]} )) || { echo "erro: nenhum patch em $patch_dir" >&2; return 1; }

  if [[ ! -d $dest/.git ]]; then
    echo "==> clonando $url em $dest"
    mkdir -p "$THIRD_PARTY"
    git clone --quiet "$url" "$dest"
  fi
  git -C "$dest" cat-file -e "$base^{commit}" 2>/dev/null || git -C "$dest" fetch --quiet origin
  git -C "$dest" cat-file -e "$base^{commit}" 2>/dev/null \
    || { echo "erro: commit-base $base não encontrado em $url" >&2; return 1; }

  if [[ -n $(git -C "$dest" status --porcelain --untracked-files=no) ]]; then
    echo "erro: $dest tem alterações não commitadas; commite ou descarte antes" >&2
    return 1
  fi

  local current ahead
  current=$(git -C "$dest" branch --show-current)
  if [[ $current == "$BRANCH" ]] && git -C "$dest" merge-base --is-ancestor "$base" HEAD 2>/dev/null; then
    ahead=$(git -C "$dest" rev-list --count "$base..HEAD")
    if (( RESET == 0 )); then
      if (( ahead == ${#patches[@]} )); then
        echo "==> $name: patches já aplicados (${#patches[@]})"
        return 0
      fi
      echo "erro: $name: a branch $BRANCH tem $ahead commit(s) além da base, esperado ${#patches[@]}." >&2
      echo "      Use --reset para reaplicar (os commits atuais continuam no reflog)." >&2
      return 1
    fi
  fi

  echo "==> $name: base $base + ${#patches[@]} patch(es)"
  git -C "$dest" checkout --quiet -B "$BRANCH" "$base"

  local ident=()
  git -C "$dest" config user.name >/dev/null || ident+=(-c user.name=camtrackvr-apply)
  git -C "$dest" config user.email >/dev/null || ident+=(-c user.email=camtrackvr@localhost)
  if ! git -C "$dest" "${ident[@]}" am --quiet --3way "${patches[@]}"; then
    git -C "$dest" am --abort 2>/dev/null || true
    echo "erro: falha ao aplicar patches em $name (base $base)" >&2
    return 1
  fi
  echo "==> $name: aplicado em $(git -C "$dest" rev-parse --short HEAD)"
}

apply_repo monado-phone
