#!/usr/bin/env bash
# Instala/confere as dependências para compilar e rodar o CamTrackVR + Monado.
#
#   ./install_deps.sh            instala o que faltar (pede sudo) e prepara o venv Python
#   ./install_deps.sh --check    só relata o que falta, sem instalar nada
#   ./install_deps.sh --no-python    não roda ./install.sh (venv + modelos)
#
# Pacotes de sistema: Arch/Manjaro (pacman, testado) e Debian/Ubuntu (apt, NÃO
# testado). Em outras distribuições o script só lista o que é preciso.
# O Android SDK não vem dos repositórios: o script apenas confere e explica.
set -Eeuo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
CHECK_ONLY=0
DO_PYTHON=1
for arg in "$@"; do
  case "$arg" in
    --check) CHECK_ONLY=1 ;;
    --no-python) DO_PYTHON=0 ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "erro: argumento desconhecido: $arg" >&2; exit 2 ;;
  esac
done

# Compilar o Monado (driver phone) e rodar o stream H.264 (x264enc/rtph264pay/h264parse).
ARCH_PKGS=(
  base-devel git cmake ninja python
  eigen glslang vulkan-headers vulkan-icd-loader libglvnd
  libusb systemd-libs v4l-utils
  libx11 libxcb dbus glib2 sdl2-compat libjpeg-turbo
  gstreamer gst-plugins-base gst-plugins-good gst-plugins-bad gst-plugins-ugly gst-libav
  jdk-openjdk
)
DEB_PKGS=(
  build-essential git cmake ninja-build python3 python3-venv
  libeigen3-dev glslang-tools libvulkan-dev libgl-dev
  libusb-1.0-0-dev libudev-dev libv4l-dev
  libx11-dev libxcb1-dev libdbus-1-dev libglib2.0-dev libsdl2-dev libjpeg-turbo8-dev
  libgstreamer1.0-dev libgstreamer-plugins-base1.0-dev
  gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly gstreamer1.0-libav
  default-jdk
)

missing=()
if command -v pacman >/dev/null 2>&1; then
  manager=pacman
  for p in "${ARCH_PKGS[@]}"; do
    # grupos (base-devel) não aparecem em -Q; confere os membros
    pacman -Q "$p" >/dev/null 2>&1 || pacman -Qg "$p" >/dev/null 2>&1 || missing+=("$p")
  done
elif command -v apt-get >/dev/null 2>&1; then
  manager=apt
  for p in "${DEB_PKGS[@]}"; do
    dpkg -s "$p" >/dev/null 2>&1 || missing+=("$p")
  done
else
  manager=none
fi

echo "== Pacotes de sistema (gerenciador: $manager) =="
case $manager in
  none)
    echo "Distribuição não suportada pelo script. Instale o equivalente de:"
    printf '  %s\n' "${ARCH_PKGS[@]}"
    ;;
  *)
    if (( ${#missing[@]} == 0 )); then
      echo "ok: nenhum pacote faltando"
    else
      echo "faltando: ${missing[*]}"
      if (( CHECK_ONLY )); then
        :
      elif [[ $manager == pacman ]]; then
        sudo pacman -S --needed "${missing[@]}"
      else
        echo "aviso: instalação via apt não foi testada" >&2
        sudo apt-get install -y "${missing[@]}"
      fi
    fi
    ;;
esac

echo
echo "== Android SDK (para compilar o app do celular) =="
sdk=""
for c in "${ANDROID_HOME:-}" "${ANDROID_SDK_ROOT:-}" "$HOME/Android/Sdk" /opt/android-sdk; do
  if [[ -n $c && -d $c/platforms ]] && compgen -G "$c/platforms/android-3[6-9]*" >/dev/null; then
    sdk=$c; break
  fi
done
if [[ -n $sdk ]]; then
  echo "ok: $sdk"
else
  echo "não encontrado (precisa de plataforma android-36 ou mais nova)."
  echo "  Instale o Android Studio ou as command-line tools do Android SDK e rode:"
  echo "    sdkmanager \"platforms;android-37.0\" \"build-tools;36.0.0\" platform-tools"
  echo "  depois exporte ANDROID_HOME apontando para o SDK."
fi

if (( DO_PYTHON && ! CHECK_ONLY )); then
  echo
  echo "== Python (venv, requirements, modelos do MediaPipe) =="
  "$ROOT/install.sh"
fi

echo
echo "Próximos passos: ./apply_patch.sh  &&  ./compile.sh"
if (( ${#missing[@]} )) && (( CHECK_ONLY )); then exit 1; fi
