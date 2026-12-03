#!/usr/bin/env bash
# Compila as dependências de third_party/ e coloca o resultado em bin/.
#
#   ./compile.sh [monado|app|all] [--jobs N] [--clean]
#
#   monado  monado-service, libopenxr_monado.so, libmonado.so e o manifesto
#           openxr_monado-dev.json (com caminhos apontando para bin/)
#   app     APK do celular (gradle assembleDebug) -> bin/MonadoPhone-camtrackvr.apk
#   all     os dois (padrão)
#
# Rode ./apply_patch.sh antes. O build do Monado é incremental; --clean apaga o
# diretório de build antes. Variáveis: THIRD_PARTY_DIR, BIN_DIR, ANDROID_HOME.
set -Eeuo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
SRC=${THIRD_PARTY_DIR:-$ROOT/third_party}/monado-phone
BIN=${BIN_DIR:-$ROOT/bin}
BUILD=$SRC/build

TARGET=all
CLEAN=0
cores=$(nproc 2>/dev/null || echo 2)
JOBS=$(( cores > 1 ? cores - 1 : 1 ))

while (( $# )); do
  case "$1" in
    monado|app|all) TARGET=$1 ;;
    --jobs) JOBS=${2:?--jobs precisa de um número}; shift ;;
    --clean) CLEAN=1 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "erro: argumento desconhecido: $1" >&2; exit 2 ;;
  esac
  shift
done

die() { echo "erro: $*" >&2; exit 1; }
[[ -d $SRC/.git ]] || die "$SRC não existe; rode ./apply_patch.sh primeiro"
mkdir -p "$BIN"

build_monado() {
  command -v cmake >/dev/null || die "cmake não encontrado"
  local generator=()
  command -v ninja >/dev/null && generator=(-G Ninja)
  (( CLEAN )) && rm -rf "$BUILD"
  echo "==> Monado: configurando ($BUILD)"
  cmake -S "$SRC" -B "$BUILD" "${generator[@]}" \
    -DCMAKE_BUILD_TYPE=RelWithDebInfo -DBUILD_TESTING=OFF >/dev/null
  echo "==> Monado: compilando com -j$JOBS (pode levar bastante na primeira vez)"
  nice cmake --build "$BUILD" --target monado-service openxr_monado monado -j "$JOBS"

  local service=$BUILD/src/xrt/targets/service/monado-service
  local openxr=$BUILD/src/xrt/targets/openxr/libopenxr_monado.so
  [[ -x $service && -f $openxr ]] || die "build terminou sem gerar monado-service/libopenxr_monado.so"
  local libmonado
  libmonado=$(ls "$BUILD"/src/xrt/targets/libmonado/libmonado.so.*.*.* 2>/dev/null | head -n1 || true)

  install -m 755 "$service" "$BIN/monado-service"
  install -m 755 "$openxr" "$BIN/libopenxr_monado.so"
  [[ -n $libmonado ]] && install -m 755 "$libmonado" "$BIN/$(basename "$libmonado")"
  {
    echo '{'
    echo '    "file_format_version": "1.0.0",'
    echo '    "runtime": {'
    echo '        "name": "Monado",'
    if [[ -n $libmonado ]]; then
      echo "        \"library_path\": \"$BIN/libopenxr_monado.so\","
      echo "        \"MND_libmonado_path\": \"$BIN/$(basename "$libmonado")\""
    else
      echo "        \"library_path\": \"$BIN/libopenxr_monado.so\""
    fi
    echo '    }'
    echo '}'
  } > "$BIN/openxr_monado-dev.json"
  echo "==> Monado: $BIN/monado-service, libopenxr_monado.so, openxr_monado-dev.json"
}

find_android_sdk() {
  local c
  for c in "${ANDROID_HOME:-}" "${ANDROID_SDK_ROOT:-}" "$HOME/Android/Sdk" /opt/android-sdk; do
    [[ -n $c && -d $c/platforms ]] || continue
    # o app usa a plataforma mais nova instalada (compileSdk do build.gradle.kts)
    if compgen -G "$c/platforms/android-3[6-9]*" >/dev/null; then echo "$c"; return 0; fi
  done
  return 1
}

build_app() {
  [[ -x $SRC/app/gradlew ]] || die "$SRC/app/gradlew não encontrado"
  command -v java >/dev/null || die "java (JDK) não encontrado"
  local sdk
  sdk=$(find_android_sdk) || die "Android SDK com plataforma android-36+ não encontrado (defina ANDROID_HOME)"
  echo "==> App: gradle assembleDebug (SDK $sdk)"
  ( cd "$SRC/app" && ANDROID_HOME=$sdk ANDROID_SDK_ROOT=$sdk ./gradlew assembleDebug -q )
  local apk=$SRC/app/app/build/outputs/apk/debug/app-debug.apk
  [[ -f $apk ]] || die "APK não foi gerado"
  install -m 644 "$apk" "$BIN/MonadoPhone-camtrackvr.apk"
  echo "==> App: $BIN/MonadoPhone-camtrackvr.apk"
}

case $TARGET in
  monado) build_monado ;;
  app) build_app ;;
  all) build_monado; build_app ;;
esac
