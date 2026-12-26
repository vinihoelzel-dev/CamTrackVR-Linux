#!/usr/bin/env bash
# CamTrackVR — lançador Linux.
#
# Sem argumentos abre o menu. Com argumentos executa um comando só (veja --help).
#
# Serviços em segundo plano rodam em sessão/process group próprios, são
# registrados em arquivos PID e podem ser parados por inteiro com
# `./start.sh stop`. O monado-service precisa de stdin aberto (ele registra
# stdin no epoll e encerra no EOF), então usamos um FIFO — sem processos
# "tail -f" órfãos.
set -Eeuo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
cd "$ROOT"

# Layout novo: ./apply_patch.sh + ./compile.sh geram bin/ (monado-service, libopenxr_monado.so,
# openxr_monado-dev.json) a partir de third_party/monado-phone. Sem bin/, cai no layout antigo
# (build manual em ~/src/monado-phone/build).
BIN_DIR=${CAMTRACKVR_BIN_DIR:-$ROOT/bin}
if [[ -x "$BIN_DIR/monado-service" && -f "$BIN_DIR/openxr_monado-dev.json" ]]; then
  MONADO_BUILD=${MONADO_BUILD:-$ROOT/third_party/monado-phone/build}
  MONADO_RUNTIME=${MONADO_RUNTIME:-$BIN_DIR/openxr_monado-dev.json}
  MONADO_SERVICE=${MONADO_SERVICE:-$BIN_DIR/monado-service}
  MONADO_REBUILD_HINT="./compile.sh monado"
  MONADO_FROM_BIN=1
else
  MONADO_BUILD=${MONADO_BUILD:-$HOME/src/monado-phone/build}
  MONADO_RUNTIME=${MONADO_RUNTIME:-$MONADO_BUILD/openxr_monado-dev.json}
  MONADO_SERVICE=${MONADO_SERVICE:-$MONADO_BUILD/src/xrt/targets/service/monado-service}
  MONADO_REBUILD_HINT="ninja -C \"$MONADO_BUILD\""
  MONADO_FROM_BIN=0
fi
# Diretório de trabalho dos processos do Monado.
if [[ -d "$MONADO_BUILD" ]]; then MONADO_WORKDIR=$MONADO_BUILD; else MONADO_WORKDIR=$BIN_DIR; fi

LOG_DIR=${CAMTRACKVR_LOG_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/camtrackvr/logs}
RUN_DIR=${CAMTRACKVR_RUN_DIR:-${XDG_RUNTIME_DIR:-/tmp}/camtrackvr-$UID}
MONADO_STDIN_FIFO=${CAMTRACKVR_MONADO_STDIN:-$RUN_DIR/monado.stdin}

XRIZER_LIBRARY=$HOME/.local/share/camtrackvr/compat/xrizer/current/bin/linux64/vrclient.so

# Argumentos extras para o tracking de mãos (ex.: "--delegate gpu --no-smoothing").
HANDS_ARGS=${CAMTRACKVR_HANDS_ARGS:-}

# Suavização One Euro das mãos. Nível: CAMTRACKVR_EURO > arquivo salvo por `./start.sh euro NIVEL`
# > padrão "muito-suave". Argumentos de CAMTRACKVR_HANDS_ARGS vêm depois e prevalecem.
EURO_FILE=${CAMTRACKVR_EURO_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/camtrackvr/euro_preset}
EURO_DEFAULT=muito-suave
EURO_LEVELS=(muito-suave suave padrao sensivel)

euro_flags() {  # $1 = nível -> imprime os argumentos
  case "$1" in
    muito-suave) echo "--smooth-min-cutoff 0.5 --smooth-beta 6" ;;
    suave)       echo "--smooth-min-cutoff 0.65 --smooth-beta 7" ;;
    padrao)      echo "--smooth-min-cutoff 0.8 --smooth-beta 8" ;;
    sensivel)    echo "--smooth-min-cutoff 1.2 --smooth-beta 12" ;;
    *) return 1 ;;
  esac
}

euro_current() {
  local level=${CAMTRACKVR_EURO:-}
  if [[ -z "$level" && -f "$EURO_FILE" ]]; then level=$(<"$EURO_FILE"); fi
  level=${level:-$EURO_DEFAULT}
  if ! euro_flags "$level" >/dev/null; then
    warn "nível de suavização inválido '$level'; usando $EURO_DEFAULT"
    level=$EURO_DEFAULT
  fi
  echo "$level"
}

# Preset de câmera das mãos passado como --hand-camera ao serviço.
# Valor: CAMTRACKVR_HAND_CAMERA > arquivo salvo por `./start.sh hand-camera 20|21` > padrão "20".
HAND_CAMERA_FILE=${CAMTRACKVR_HAND_CAMERA_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/camtrackvr/hand_camera}
HAND_CAMERA_DEFAULT=20
HAND_CAMERA_PRESETS=(20 21)

hand_camera_valid() {  # $1 = preset -> 0 se conhecido
  case "$1" in
    20|21) return 0 ;;
    *) return 1 ;;
  esac
}

hand_camera_current() {
  local preset=${CAMTRACKVR_HAND_CAMERA:-}
  if [[ -z "$preset" && -f "$HAND_CAMERA_FILE" ]]; then preset=$(<"$HAND_CAMERA_FILE"); fi
  preset=${preset:-$HAND_CAMERA_DEFAULT}
  if ! hand_camera_valid "$preset"; then
    warn "preset de câmera de mãos inválido '$preset'; usando $HAND_CAMERA_DEFAULT"
    preset=$HAND_CAMERA_DEFAULT
  fi
  echo "$preset"
}

hand_camera_label() {  # $1 = preset -> descrição curta
  case "$1" in
    20) echo "câmera 20 (2 MP, ~71,6° HFOV, focal 0,693)" ;;
    21) echo "câmera 21 (ultra-wide, ~95,6° HFOV, focal 0,454)" ;;
    *) return 1 ;;
  esac
}

# Delegate do MediaPipe das mãos passado como --delegate ao serviço.
# Valor: CAMTRACKVR_HANDS_DELEGATE > arquivo salvo por `./start.sh hands-delegate cpu|gpu` > "cpu".
# Com gpu, o launcher também exporta as variáveis Prime para o MediaPipe usar a NVIDIA.
HANDS_DELEGATE_FILE=${CAMTRACKVR_HANDS_DELEGATE_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/camtrackvr/hands_delegate}
HANDS_DELEGATE_DEFAULT=cpu
HANDS_DELEGATE_PRESETS=(cpu gpu)

hands_delegate_valid() {  # $1 = preset -> 0 se conhecido
  case "$1" in
    cpu|gpu) return 0 ;;
    *) return 1 ;;
  esac
}

hands_delegate_current() {
  local preset=${CAMTRACKVR_HANDS_DELEGATE:-}
  if [[ -z "$preset" && -f "$HANDS_DELEGATE_FILE" ]]; then preset=$(<"$HANDS_DELEGATE_FILE"); fi
  preset=${preset:-$HANDS_DELEGATE_DEFAULT}
  if ! hands_delegate_valid "$preset"; then
    warn "delegate de mãos inválido '$preset'; usando $HANDS_DELEGATE_DEFAULT"
    preset=$HANDS_DELEGATE_DEFAULT
  fi
  echo "$preset"
}

# Preenche HANDS_LAUNCH_PREFIX com o comando Python e, no delegate gpu, as
# variáveis Prime que fazem o EGL/GLES do MediaPipe escolher a NVIDIA.
build_hands_launch_prefix() {
  local delegate
  delegate=$(hands_delegate_current)
  if [[ "$delegate" == "gpu" ]]; then
    HANDS_LAUNCH_PREFIX=(env __NV_PRIME_RENDER_OFFLOAD=1 __GLX_VENDOR_LIBRARY_NAME=nvidia "$PYTHON")
  else
    HANDS_LAUNCH_PREFIX=("$PYTHON")
  fi
}

# Preenche o array global HANDS_CMD_ARGS: câmera + suavização + delegate + extras do usuário.
build_hands_args() {
  local level flags camera delegate
  level=$(euro_current)
  flags=$(euro_flags "$level")
  camera=$(hand_camera_current)
  delegate=$(hands_delegate_current)
  HANDS_CMD_ARGS=(--hand-camera "$camera" --delegate "$delegate")
  # shellcheck disable=SC2206  # divisão em palavras intencional
  HANDS_CMD_ARGS+=($flags)
  # shellcheck disable=SC2206
  [[ -n "$HANDS_ARGS" ]] && HANDS_CMD_ARGS+=($HANDS_ARGS)
  return 0
}

# Desempenho do Monado, salvo por `./start.sh perf` e aplicado sempre que o monado-service sobe:
#   comp  -> XRT_COMPOSITOR_SCALE_PERCENTAGE (passada interna do compositor; o padrão do Monado é 140)
#   scale -> screen_scale no config.cfg (alvo, resolução por olho do jogo e origem do stream)
#   hz    -> refresh_hz no config.cfg (ritmo do compositor e do jogo: 30, 45 ou 60)
#   bitrate -> bitrate_kbps no config.cfg (stream PC -> celular; faixa sugerida 14000-22000)
#   deblock -> deblock no config.cfg (filtro de blocos do x264: "off" ou "A,B"; 0,0 = força normal)
# Variáveis CAMTRACKVR_COMP_SCALE / CAMTRACKVR_SCREEN_SCALE / CAMTRACKVR_REFRESH_HZ /
# CAMTRACKVR_BITRATE / CAMTRACKVR_DEBLOCK sobrepõem o salvo.
PERF_FILE=${CAMTRACKVR_PERF_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/camtrackvr/perf}
MONADO_CONFIG=${CAMTRACKVR_MONADO_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/monado-phone/config.cfg}
PERF_DEFAULT_COMP=90
PERF_DEFAULT_SCALE=0.90
PERF_DEFAULT_HZ=60
PERF_DEFAULT_BITRATE=18000
PERF_DEFAULT_DEBLOCK=0,0

# Defaults efetivos do driver no PC. O phone_config.c usa os mesmos valores e
# validações; config.cfg existente pode ficar incompleto e os defaults são
# aplicados somente na leitura pelo driver.
declare -A MONADO_CONFIG_DEFAULTS=(
  [multicast_addr]="239.1.1.1"
  [port]="5500"
  [config_port]="5501"
  [stream_port]="5502"
  [pose_port]="5503"
  [hand_port]="5504"
  [stream_w]="1600"
  [stream_h]="768"
  [screen_w]="2400"
  [screen_h]="1080"
  [screen_w_m]="0.16"
  [screen_h_m]="0.07"
  [k1]="0"
  [k2]="0"
  [inter_lens]="0.060"
  [screen_to_lens]="0.050"
  [tray_to_lens]="0.035"
  [controller_emulation]="true"
  [hand_emulation]="true"
  [codec]="h264"
  [bitrate_kbps]="18000"
  [keyint]="30"
  [screen_scale]="0.90"
  [refresh_hz]="60"
  [deblock]="0,0"
  [arms]="false"
  [arm_autocal]="true"
  [arm_timeout_ms]="750"
  [arm_port]="5507"
  [position_source]="phone"
  [position_port]="5506"
  [position_timeout_ms]="250"
)
MONADO_CONFIG_KEYS=(multicast_addr port config_port stream_port pose_port hand_port stream_w stream_h screen_w screen_h
  screen_w_m screen_h_m k1 k2 inter_lens screen_to_lens tray_to_lens controller_emulation hand_emulation codec
  bitrate_kbps keyint screen_scale refresh_hz deblock arms arm_autocal arm_timeout_ms arm_port
  position_source position_port position_timeout_ms)

perf_valid() {  # $1 = chave, $2 = valor
  case "$1" in
    comp)  [[ $2 =~ ^[0-9]+$ ]] && (( 10#$2 >= 50 && 10#$2 <= 140 )) ;;
    scale) [[ $2 =~ ^(0\.[5-9][0-9]?|1(\.0+)?)$ ]] ;;
    hz)    [[ $2 == 30 || $2 == 45 || $2 == 60 ]] ;;
    bitrate) [[ $2 =~ ^[0-9]+$ ]] && (( 10#$2 >= 2000 && 10#$2 <= 40000 )) ;;
    deblock) [[ $2 == off || $2 =~ ^-?[0-6],-?[0-6]$ ]] ;;
    *) return 1 ;;
  esac
}

perf_get() {  # $1 = chave -> valor efetivo (variável > arquivo > padrão)
  local key=$1 val="" env def
  case "$key" in
    comp)  env=${CAMTRACKVR_COMP_SCALE:-};   def=$PERF_DEFAULT_COMP ;;
    scale) env=${CAMTRACKVR_SCREEN_SCALE:-}; def=$PERF_DEFAULT_SCALE ;;
    hz)    env=${CAMTRACKVR_REFRESH_HZ:-};   def=$PERF_DEFAULT_HZ ;;
    bitrate) env=${CAMTRACKVR_BITRATE:-};    def=$PERF_DEFAULT_BITRATE ;;
    deblock) env=${CAMTRACKVR_DEBLOCK:-};    def=$PERF_DEFAULT_DEBLOCK ;;
    *) return 1 ;;
  esac
  if [[ -n "$env" ]]; then
    val=$env
  elif [[ -f "$PERF_FILE" ]]; then
    val=$(sed -n "s/^$key=//p" "$PERF_FILE" | tail -n 1)
  fi
  val=${val:-$def}
  if ! perf_valid "$key" "$val"; then
    warn "valor inválido $key='$val'; usando $def"
    val=$def
  fi
  echo "$val"
}

kv_set() {  # $1 = arquivo, $2 = chave, $3 = valor (substitui ou acrescenta key=value)
  local file=$1 key=$2 value=$3
  mkdir -p "$(dirname "$file")"
  local lock_fd
  exec {lock_fd}> "$file.lock"
  flock -x "$lock_fd"
  touch "$file"
  if grep -q "^$key=" "$file"; then
    sed -i "s|^$key=.*|$key=$value|" "$file"
  else
    if [[ -s "$file" ]] && [[ -n "$(tail -c1 "$file")" ]]; then
      printf '\n' >> "$file"
    fi
    printf '%s=%s\n' "$key" "$value" >> "$file"
  fi
  flock -u "$lock_fd"
  exec {lock_fd}>&-
}

monado_config_valid() {  # $1 = chave, $2 = valor
  local key=$1 value=$2
  case "$key" in
    multicast_addr) [[ -n "$value" ]] ;;
    port|config_port|stream_port|pose_port|hand_port|arm_port|position_port)
      [[ $value =~ ^[0-9]+$ ]] && (( 10#$value >= 1 && 10#$value <= 65535 )) ;;
    stream_w|stream_h|screen_w|screen_h)
      [[ $value =~ ^[0-9]+$ ]] && (( 10#$value >= 64 && 10#$value <= 8192 )) ;;
    screen_w_m|screen_h_m|inter_lens|screen_to_lens|tray_to_lens)
      [[ $value =~ ^(0\.[0-9]+|1(\.0+)?)$ ]] && awk -v v="$value" 'BEGIN { exit !(v >= 0.01 && v <= 1.0) }' ;;
    k1|k2)
      [[ $value =~ ^-?[0-9]+(\.[0-9]+)?$ ]] && awk -v v="$value" 'BEGIN { exit !(v >= -1 && v <= 1) }' ;;
    controller_emulation|hand_emulation|arms|arm_autocal)
      [[ $value == true || $value == false || $value == 1 || $value == 0 ]] ;;
    codec) [[ $value == h264 || $value == h265 ]] ;;
    bitrate_kbps) [[ $value =~ ^[0-9]+$ ]] && (( 10#$value >= 2000 && 10#$value <= 40000 )) ;;
    keyint) [[ $value =~ ^[0-9]+$ ]] && (( 10#$value >= 1 && 10#$value <= 300 )) ;;
    screen_scale)
      [[ $value =~ ^(0\.[0-9]+|1(\.0+)?)$ ]] &&
        awk -v v="$value" 'BEGIN { exit !(v >= 0.5 && v <= 1.0) }' ;;
    refresh_hz) [[ $value == 30 || $value == 45 || $value == 60 ]] ;;
    deblock) [[ $value == off || $value =~ ^-?[0-6],-?[0-6]$ ]] ;;
    arm_timeout_ms)
      [[ $value =~ ^[0-9]+$ ]] && (( 10#$value >= 50 && 10#$value <= 2000 )) ;;
    position_source) [[ $value == phone || $value == webcam ]] ;;
    position_timeout_ms)
      [[ $value =~ ^[0-9]+$ ]] && (( 10#$value >= 50 && 10#$value <= 2000 )) ;;
    *) return 1 ;;
  esac
}

monado_config_raw() {  # $1 = chave -> último valor carregado; retorna 1 se ausente
  local key=$1
  [[ -f "$MONADO_CONFIG" ]] || return 1
  grep -q "^$key=" "$MONADO_CONFIG" || return 1
  local value
  value=$(sed -n "s/^$key=//p" "$MONADO_CONFIG" | tail -n 1)
  value=${value%$'\r'}
  printf '%s\n' "$value"
}

cmd_config() {
  local key raw effective status origin
  info "Configuração efetiva do driver Monado: $MONADO_CONFIG"
  info "Valores carregados, defaults aplicados e problemas encontrados (somente leitura)"
  for key in "${MONADO_CONFIG_KEYS[@]}"; do
    raw=""
    if raw=$(monado_config_raw "$key"); then
      if monado_config_valid "$key" "$raw"; then
        effective=$raw
        status="carregado"
        origin="config.cfg"
      else
        effective=${MONADO_CONFIG_DEFAULTS[$key]}
        status="inválido"
        origin="default (valor inválido '$raw')"
      fi
    else
      effective=${MONADO_CONFIG_DEFAULTS[$key]}
      status="ausente"
      origin="default"
    fi
    printf '%-22s = %-10s [%s; %s]\n' "$key" "$effective" "$status" "$origin"
  done
  if [[ -f "$MONADO_CONFIG" ]]; then
    while IFS='=' read -r key raw; do
      key=${key%$'\r'}
      raw=${raw%$'\r'}
      [[ -n "$key" && "$key" != \#* ]] || continue
      if [[ ! " ${MONADO_CONFIG_KEYS[*]} " =~ " $key " ]]; then
        printf '%-22s = %-10s [desconhecido; carregado do config.cfg]\n' "$key" "$raw"
      fi
    done < "$MONADO_CONFIG"
  fi
  return 0
}

# Braços pela webcam (future.md 2b.C): o MediaPipe Pose na webcam manda pulsos/cotovelos ao Monado
# (UDP 5507), que os usa num controle só enquanto o celular não vê aquela mão.
# Salvo em ~/.config/camtrackvr/arms: enabled (on/off), camera, rotate (0/90/180/270), width, height
# (resolução da webcam) e altura (sua altura em cm: corrige o tamanho do braço do MediaPipe).
ARMS_FILE=${CAMTRACKVR_ARMS_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/camtrackvr/arms}

arms_valid() {  # $1 = chave, $2 = valor
  case "$1" in
    enabled) [[ $2 == on || $2 == off ]] ;;
    camera)  [[ $2 =~ ^[0-9]+$ ]] ;;
    rotate)  [[ $2 == 0 || $2 == 90 || $2 == 180 || $2 == 270 ]] ;;
    width|height) [[ $2 =~ ^[0-9]+$ ]] && (( 10#$2 >= 160 && 10#$2 <= 1920 )) ;;
    altura)  [[ $2 =~ ^[0-9]+$ ]] && (( 10#$2 >= 120 && 10#$2 <= 220 )) ;;
    *) return 1 ;;
  esac
}

arms_get() {  # $1 = chave -> valor salvo ou padrão
  local key=$1 val="" def
  case "$key" in
    enabled) def=off ;; camera) def=0 ;; rotate) def=0 ;; width) def=640 ;; height) def=480 ;;
    altura) def=170 ;;
    *) return 1 ;;
  esac
  [[ -f "$ARMS_FILE" ]] && val=$(sed -n "s/^$key=//p" "$ARMS_FILE" | tail -n 1)
  val=${val:-$def}
  arms_valid "$key" "$val" || { warn "valor inválido em $ARMS_FILE: $key='$val'; usando $def"; val=$def; }
  echo "$val"
}

arms_enabled() { [[ $(arms_get enabled) == on ]]; }

# Grava screen_scale/refresh_hz no config do driver e exporta a escala do compositor.
# Um XRT_COMPOSITOR_SCALE_PERCENTAGE já definido no ambiente é respeitado.
apply_perf_settings() {
  local comp scale hz bitrate deblock
  comp=$(perf_get comp); scale=$(perf_get scale); hz=$(perf_get hz)
  bitrate=$(perf_get bitrate); deblock=$(perf_get deblock)
  kv_set "$MONADO_CONFIG" screen_scale "$scale"
  kv_set "$MONADO_CONFIG" refresh_hz "$hz"
  kv_set "$MONADO_CONFIG" bitrate_kbps "$bitrate"
  kv_set "$MONADO_CONFIG" deblock "$deblock"
  if arms_enabled; then kv_set "$MONADO_CONFIG" arms true; else kv_set "$MONADO_CONFIG" arms false; fi
  export XRT_COMPOSITOR_SCALE_PERCENTAGE=${XRT_COMPOSITOR_SCALE_PERCENTAGE:-$comp}
  info "  desempenho: compositor ${XRT_COMPOSITOR_SCALE_PERCENTAGE}%, screen_scale $scale, $hz Hz," \
       "stream ${bitrate} kbit/s, deblock $deblock"
}

# Mantém o stdin do serviço aberto sem EOF e sem processo auxiliar.
# $1 = fifo, resto = comando.
MONADO_STDIN_WRAPPER='
fifo=$1
shift
rm -f "$fifo"
mkfifo "$fifo" || { echo "erro: não foi possível criar $fifo" >&2; exit 1; }
exec 9<>"$fifo"          # segura as duas pontas: o filho nunca vê EOF
exec "$@" < "$fifo"      # o PID registrado é o próprio serviço
'

PYTHON=${PYTHON:-}
PYTHON_OVERRIDE=${PYTHON:-}
STARTED_MONADO=0
STARTED_HANDS=0
STARTED_ARMS=0

mkdir -p "$LOG_DIR"
mkdir -p -m 700 "$RUN_DIR"

# ---------------------------------------------------------------- mensagens

info() { printf '%s\n' "$*"; }
ok()   { printf '  ok: %s\n' "$*"; }
warn() { printf 'aviso: %s\n' "$*" >&2; }
err()  { printf 'erro: %s\n' "$*" >&2; }
die()  { err "$*"; exit 1; }

require_file() { [[ -f "$1" ]] || die "arquivo não encontrado: $1"; }
require_exec() { [[ -x "$1" ]] || die "executável não encontrado: $1"; }

# ------------------------------------------------------------------- python

find_python() {
  local candidate resolved
  if [[ -n "${PYTHON_OVERRIDE:-}" ]]; then
    resolved=$(command -v -- "$PYTHON_OVERRIDE" 2>/dev/null || true)
    if [[ -n "$resolved" ]]; then
      PYTHON=$resolved
      return 0
    fi
  fi
  if [[ -x "$ROOT/.venv/bin/python" ]]; then
    PYTHON=$ROOT/.venv/bin/python
    return 0
  fi
  for candidate in python3.11 python3.12 python3.13 python3.14 python3; do
    resolved=$(command -v -- "$candidate" 2>/dev/null || true)
    if [[ -n "$resolved" ]]; then
      PYTHON=$resolved
      return 0
    fi
  done
  PYTHON=
  return 1
}

ensure_python() {
  find_python || true
  [[ -n "${PYTHON:-}" ]] || die "Python 3.11+ não encontrado. Execute ./install.sh."
  "$PYTHON" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' \
    || die "Python 3.11+ é necessário (encontrado: $("$PYTHON" -V 2>&1))."
}

ensure_environment() {
  if [[ -z "${PYTHON_OVERRIDE:-}" && ! -x "$ROOT/.venv/bin/python" ]]; then
    info "Ambiente virtual ausente; executando ./install.sh..."
    ./install.sh
  fi
  ensure_python
}

# -------------------------------------------------------- serviços em segundo plano

pid_file()  { printf '%s/%s.pid' "$RUN_DIR" "$1"; }

read_pid() {
  local file
  file=$(pid_file "$1")
  [[ -r "$file" ]] && cat "$file" || true
}

# Procura em /proc um serviço nosso que perdeu o arquivo de PID (ou nunca o teve). Compara o
# argv real (não usa pgrep -f, que casaria shells cujo texto de comando contém o nome).
#   monado: argv[0] == $MONADO_SERVICE
#   hands:  python* main.py ... --phone-hands (sem --calibrate-palm)
#   arms:   python* main.py ... --pose-arms
discover_pid() {
  local name=$1 d args base
  for d in /proc/[0-9]*; do
    [[ -r "$d/cmdline" ]] || continue
    mapfile -d '' args < "$d/cmdline" 2>/dev/null || continue
    (( ${#args[@]} )) || continue
    case "$name" in
      monado)
        [[ "${args[0]}" == "$MONADO_SERVICE" ]] || continue ;;
      hands)
        base=${args[0]##*/}
        [[ "$base" == python* && "${args[1]:-}" == main.py ]] || continue
        [[ " ${args[*]} " == *" --phone-hands "* && " ${args[*]} " != *" --calibrate-palm "* ]] || continue ;;
      arms)
        base=${args[0]##*/}
        [[ "$base" == python* && "${args[1]:-}" == main.py && " ${args[*]} " == *" --pose-arms "* ]] || continue ;;
      *) return 1 ;;
    esac
    echo "${d#/proc/}"
    return 0
  done
  return 1
}

is_running() {
  local pid
  pid=$(read_pid "$1")
  if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
    return 0
  fi
  rm -f "$(pid_file "$1")"   # pid file ausente ou obsoleto
  # O serviço pode estar vivo sem arquivo de PID: recupera o PID para status/stop/start.
  pid=$(discover_pid "$1" || true)
  if [[ -n "$pid" ]]; then
    printf '%s\n' "$pid" > "$(pid_file "$1")"
    return 0
  fi
  return 1
}

stop_managed() {
  local name=$1 pid i
  pid=$(read_pid "$name")
  rm -f "$(pid_file "$name")"
  [[ -n "$pid" ]] || return 0
  kill -0 "$pid" 2>/dev/null || return 0

  info "Parando $name (pid $pid)..."
  # setsid => pid também é o pgid; mata a árvore inteira.
  kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
  for i in {1..30}; do
    kill -0 "$pid" 2>/dev/null || return 0
    sleep 0.1
  done
  kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null || true
  return 0
}

stop_started_services() {
  [[ $STARTED_MONADO -eq 1 ]] && stop_managed monado
  [[ $STARTED_HANDS -eq 1 ]] && stop_managed hands
  [[ $STARTED_ARMS -eq 1 ]] && stop_managed arms
  rm -f "$MONADO_STDIN_FIFO"
}

stop_all_services() {
  stop_managed monado
  stop_managed hands
  stop_managed arms
  rm -f "$MONADO_STDIN_FIFO"
}

spawn() {
  local name=$1 pid log
  shift
  log="$LOG_DIR/$name.log"
  : >"$log"

  if command -v setsid >/dev/null 2>&1; then
    setsid "$@" >"$log" 2>&1 &
  else
    "$@" >"$log" 2>&1 &
  fi
  pid=$!
  printf '%s\n' "$pid" >"$(pid_file "$name")"

  sleep 0.3
  if ! kill -0 "$pid" 2>/dev/null; then
    rm -f "$(pid_file "$name")"
    err "$name não iniciou; veja $log"
    return 1
  fi
  ok "$name iniciado (pid $pid, log $log)"
}

start_hands_background() {
  ensure_python
  if is_running hands; then
    ok "tracking de mãos já em execução (pid $(read_pid hands))"
    return 0
  fi
  build_hands_args
  build_hands_launch_prefix
  info "  mãos: suavização One Euro '$(euro_current)', câmera '$(hand_camera_current)', delegate '$(hands_delegate_current)'"
  if ! spawn hands "${HANDS_LAUNCH_PREFIX[@]}" main.py --phone-hands "${HANDS_CMD_ARGS[@]}"; then
    warn "tracking de mãos não iniciou; seguindo sem ele."
    return 0
  fi
  STARTED_HANDS=1
}

start_arms_background() {
  arms_enabled || return 0
  ensure_python
  if is_running arms; then
    ok "braços pela webcam já em execução (pid $(read_pid arms))"
    return 0
  fi
  info "  braços: webcam $(arms_get camera), $(arms_get width)x$(arms_get height), rotação $(arms_get rotate)," \
       "altura $(arms_get altura) cm"
  if ! spawn arms "$PYTHON" main.py --pose-arms --camera "$(arms_get camera)" \
      --width "$(arms_get width)" --height "$(arms_get height)" --rotate "$(arms_get rotate)" \
      --height-cm "$(arms_get altura)"; then
    warn "braços pela webcam não iniciaram; seguindo sem eles."
    return 0
  fi
  STARTED_ARMS=1
}

# O Monado só procura o celular na inicialização: se o app não estiver aberto
# nesse momento ele sobe com um HMD simulado e o jogo não mostra nada no celular.
wait_monado_phone() {
  local log="$LOG_DIR/monado.log" i
  for i in {1..40}; do
    if grep -q "Phone HMD" "$log" 2>/dev/null; then
      ok "o Monado encontrou o celular (Phone HMD)"
      return 0
    fi
    grep -q "no phone found" "$log" 2>/dev/null && break
    if ! is_running monado; then
      err "monado-service encerrou; veja $log"
      return 1
    fi
    sleep 0.5
  done
  warn "o Monado NÃO encontrou o celular (subiu com HMD simulado)."
  warn "abra o app no celular e rode: ./start.sh restart-monado"
  return 1
}

# O modelo do MediaPipe leva ~40 s para carregar; só depois as mãos funcionam.
wait_hands_ready() {
  local log="$LOG_DIR/hands.log" i
  is_running hands || return 1
  info "Aguardando o modelo de mãos carregar (~40 s)..."
  for i in {1..240}; do
    if grep -q "hand_estimator_ready" "$log" 2>/dev/null; then
      ok "tracking de mãos pronto"
      return 0
    fi
    if ! is_running hands; then
      err "tracking de mãos encerrou; veja $log"
      return 1
    fi
    sleep 0.5
  done
  warn "tracking de mãos ainda carregando após 120 s; veja $log"
  return 1
}

# O jogo (via xrizer) carrega libopenxr_monado.so e fala IPC com o
# monado-service. Se só o serviço foi recompilado, o cliente fica defasado e o
# xrizer falha com ERROR_RUNTIME_UNAVAILABLE (VRChat: Init_InterfaceNotFound).
check_monado_build_sync() {
  # Com bin/, o compile.sh gera serviço e cliente juntos; o alvo do manifesto do CMake aparece
  # sempre como pendente no ninja -n, então a checagem só vale para o build manual antigo.
  (( MONADO_FROM_BIN )) && return 0
  command -v ninja >/dev/null 2>&1 || return 0
  [[ -f "$MONADO_BUILD/build.ninja" ]] || return 0
  local pending
  pending=$(ninja -C "$MONADO_BUILD" -n monado-service \
      src/xrt/targets/openxr/libopenxr_monado.so 2>/dev/null || true)
  if [[ -n "$pending" && "$pending" != *"no work to do"* ]]; then
    warn "build do Monado desatualizado (cliente OpenXR e serviço fora de sincronia)."
    warn "jogos podem falhar ao abrir em VR; rode: $MONADO_REBUILD_HINT"
  fi
}

start_monado_background() {
  require_exec "$MONADO_SERVICE"
  require_file "$MONADO_RUNTIME"
  check_monado_build_sync
  if is_running monado; then
    ok "monado-service já em execução (pid $(read_pid monado))"
    return 0
  fi
  apply_perf_settings
  spawn monado bash -c "$MONADO_STDIN_WRAPPER" _ "$MONADO_STDIN_FIFO" "$MONADO_SERVICE" || return 1
  STARTED_MONADO=1
  wait_monado_phone || true
}

# Ctrl+C vai para o filho; o menu continua depois que ele termina.
run_foreground() {
  local status=0
  trap '' INT
  ( trap - INT; exec "$@" ) || status=$?
  trap 'exit 130' INT
  return "$status"
}

run_ui() { run_foreground "$@" || true; }

# ------------------------------------------------------------------- xrizer

ensure_xrizer() {
  if [[ -f "$XRIZER_LIBRARY" ]]; then
    ok "xrizer já instalado"
    return 0
  fi
  info "xrizer não encontrado; instalando a versão oficial..."
  ensure_python
  "$PYTHON" tools/xrizer_cli.py install
}

# ------------------------------------------------------------------ comandos

cmd_webcam()         { ensure_environment; run_ui "$PYTHON" main.py "$@"; }
cmd_synthetic()      { ensure_environment; run_ui "$PYTHON" main.py --synthetic "$@"; }
cmd_preview()        { ensure_environment; run_ui "$PYTHON" main.py --no-osc "$@"; }
cmd_hands()          { ensure_environment; build_hands_args; build_hands_launch_prefix; run_ui "${HANDS_LAUNCH_PREFIX[@]}" main.py --phone-hands "${HANDS_CMD_ARGS[@]}" "$@"; }
cmd_calibrate_palm() {
  local distance="${1:-}"
  [[ -n "$distance" ]] || die "uso: ./start.sh calibrate-palm DISTANCIA_EM_METROS (ex.: 0.40, câmera até a palma)"
  ensure_environment
  is_running hands \
    && die "o serviço de mãos está rodando e ocupa a porta 5505; rode './start.sh stop' antes."
  local camera delegate
  camera=$(hand_camera_current)
  delegate=$(hands_delegate_current)
  local -a extra=(--hand-camera "$camera" --delegate "$delegate")
  # shellcheck disable=SC2206  # divisão em palavras intencional
  [[ -n "$HANDS_ARGS" ]] && extra+=($HANDS_ARGS)
  build_hands_launch_prefix
  run_foreground "${HANDS_LAUNCH_PREFIX[@]}" main.py --phone-hands --calibrate-palm "$distance" "${extra[@]}"
}
cmd_euro() {
  local level=${1:-}
  if [[ -z "$level" ]]; then
    local cur; cur=$(euro_current)
    info "Suavização One Euro das mãos (atual: $cur)"
    local l
    for l in "${EURO_LEVELS[@]}"; do
      info "  $([[ $l == "$cur" ]] && echo '*' || echo ' ') $l  ($(euro_flags "$l"))"
    done
    info "Troque com: ./start.sh euro NIVEL   (vale na próxima vez que o serviço de mãos iniciar;"
    info "para aplicar já: ./start.sh restart-hands)"
    return 0
  fi
  euro_flags "$level" >/dev/null || die "nível inválido '$level'. Use: ${EURO_LEVELS[*]}"
  mkdir -p "$(dirname "$EURO_FILE")"
  printf '%s\n' "$level" > "$EURO_FILE"
  ok "suavização salva: $level ($(euro_flags "$level"))"
  is_running hands && info "O serviço de mãos está rodando: aplique com ./start.sh restart-hands"
  return 0
}
cmd_hand_camera() {
  local preset=${1:-}
  if [[ -z "$preset" ]]; then
    local cur
    cur=$(hand_camera_current)
    info "Câmera de mãos (--hand-camera, atual: $cur):"
    local p
    for p in "${HAND_CAMERA_PRESETS[@]}"; do
      info "  $([[ $p == "$cur" ]] && echo '*' || echo ' ') $p  $(hand_camera_label "$p")"
    done
    info "Troque com: ./start.sh hand-camera 20|21   (vale na próxima vez que o serviço de mãos iniciar;"
    info "para aplicar já: ./start.sh restart-hands)"
    return 0
  fi
  hand_camera_valid "$preset" >/dev/null || die "preset de câmera inválido '$preset'. Use: ${HAND_CAMERA_PRESETS[*]}"
  mkdir -p "$(dirname "$HAND_CAMERA_FILE")"
  printf '%s\n' "$preset" > "$HAND_CAMERA_FILE"
  ok "câmera de mãos salva: $preset ($(hand_camera_label "$preset"))"
  is_running hands && info "O serviço de mãos está rodando: aplique com ./start.sh restart-hands"
  return 0
}
cmd_hands_delegate() {
  local preset=${1:-}
  if [[ -z "$preset" ]]; then
    local cur
    cur=$(hands_delegate_current)
    info "Delegate do MediaPipe das mãos (--delegate, atual: $cur):"
    info "  cpu  inferência no processador (XNNPACK)"
    info "  gpu  inferência na GPU NVIDIA (exporta __NV_PRIME_RENDER_OFFLOAD=1 e __GLX_VENDOR_LIBRARY_NAME=nvidia)"
    info "Troque com: ./start.sh hands-delegate cpu|gpu   (vale na próxima vez que o serviço de mãos iniciar;"
    info "para aplicar já: ./start.sh restart-hands)"
    return 0
  fi
  hands_delegate_valid "$preset" >/dev/null || die "delegate inválido '$preset'. Use: ${HANDS_DELEGATE_PRESETS[*]}"
  mkdir -p "$(dirname "$HANDS_DELEGATE_FILE")"
  printf '%s\n' "$preset" > "$HANDS_DELEGATE_FILE"
  ok "delegate de mãos salvo: $preset"
  is_running hands && info "O serviço de mãos está rodando: aplique com ./start.sh restart-hands"
  return 0
}
cmd_perf() {
  local key=${1:-} value=${2:-}
  if [[ -z "$key" ]]; then
    info "Desempenho do Monado (vale quando o monado-service sobe)"
    info "  comp  $(perf_get comp)%   escala interna do compositor (50-140; Monado puro usa 140)"
    info "  scale $(perf_get scale)   screen_scale: resolução do alvo/jogo/stream (0.50-1.00)"
    info "  hz    $(perf_get hz)      refresh_hz: ritmo do compositor e do jogo (30, 45 ou 60)"
    info "  bitrate $(perf_get bitrate)  kbit/s do stream para o celular (2000-40000; sugerido 14000-22000)"
    info "  deblock $(perf_get deblock)    filtro de blocos do x264 ('off' ou 'A,B' de -6 a 6; 0,0 = normal)"
    info "Troque com: ./start.sh perf comp 88 | perf scale 0.88 | perf hz 45 | perf bitrate 20000 | perf deblock off"
    info "Aplicar: ./start.sh restart-monado (scale/hz mudam a resolução e o ritmo do jogo: reabra o jogo)"
    return 0
  fi
  [[ -n "$value" ]] \
    || die "uso: ./start.sh perf [comp PCT | scale FATOR | hz 30|45|60 | bitrate KBPS | deblock off|A,B]"
  perf_valid "$key" "$value" \
    || die "valor inválido para $key: '$value' (comp 50-140, scale 0.50-1.00, hz 30|45|60," \
           "bitrate 2000-40000, deblock off|A,B)"
  kv_set "$PERF_FILE" "$key" "$value"
  ok "salvo: $key=$value"
  is_running monado && info "O Monado está rodando: aplique com ./start.sh restart-monado e reabra o jogo"
  return 0
}

# Linha de "Opções de inicialização" do Steam para o VRChat (xrizer + Monado), com os caminhos
# resolvidos a partir de onde este repositório está. Usa um atalho fixo sem espaços
# (~/.local/share/camtrackvr/monado-bin -> bin/) para a linha do Steam não mudar se o repositório
# for movido; nesse caso basta rodar este comando de novo (atualiza o atalho e o manifesto).
cmd_launch_options() {
  local nvidia=1 gamemode=1 arg
  for arg in "$@"; do
    case "$arg" in
      --no-nvidia) nvidia=0 ;;
      --no-gamemode) gamemode=0 ;;
      *) die "uso: ./start.sh launch-options [--no-nvidia] [--no-gamemode]" ;;
    esac
  done
  if (( gamemode )) && ! command -v gamemoderun >/dev/null 2>&1; then
    warn "gamemoderun não encontrado (sudo pacman -S gamemode); linha gerada sem o GameMode"
    gamemode=0
  fi
  [[ -x "$BIN_DIR/monado-service" && -f "$BIN_DIR/libopenxr_monado.so" ]] \
    || die "bin/ não tem o Monado compilado; rode ./apply_patch.sh && ./compile.sh primeiro"
  local link=${CAMTRACKVR_LINK:-$HOME/.local/share/camtrackvr/monado-bin}
  mkdir -p "$(dirname "$link")"
  ln -sfn "$(cd "$BIN_DIR" && pwd -P)" "$link"
  "$ROOT/tools/write_monado_manifest.sh" "$BIN_DIR"
  local xr="$HOME/.local/share/camtrackvr/compat/xrizer/current"
  local xr_config="$HOME/.local/share/camtrackvr/compat/xrizer/openvr_config"
  [[ -f "$xr_config/openvr/openvrpaths.vrpath" ]] \
    || warn "registro OpenVR isolado do xrizer ausente; rode ./start.sh xrizer-install antes de abrir o jogo"
  local line=""
  (( nvidia )) && line="__NV_PRIME_RENDER_OFFLOAD=1 __VK_LAYER_NV_optimus=NVIDIA_only __GLX_VENDOR_LIBRARY_NAME=nvidia "
  line+="PRESSURE_VESSEL_IMPORT_OPENXR_1_RUNTIMES=1 XR_RUNTIME_JSON=\"$link/openxr_monado-dev.json\" "
  line+="PRESSURE_VESSEL_FILESYSTEMS_RW=\"\$XDG_RUNTIME_DIR/monado_comp_ipc\" "
  line+="VR_OVERRIDE=\"$xr\" XDG_CONFIG_HOME=\"$xr_config\" "
  # GameMode: governor 'performance' (CPU no clock máximo) e prioridade maior só enquanto o jogo roda.
  (( gamemode )) && line+="gamemoderun "
  line+="%command%"
  info "Cole em: Steam -> VRChat -> Propriedades -> Opções de inicialização"
  info "(atalho: $link -> $(readlink "$link"))"
  info ""
  printf '%s\n' "$line"
}

# earlyoom ajustado para zram: decide só pela RAM disponível (-s 100 ignora o swap, porque com
# zram grande e dados pouco compressíveis a RAM acaba antes do swap e o PC travaria sem nunca
# chegar ao limite de swap), mata o VRChat primeiro e poupa o Monado, as mãos e o desktop.
EARLYOOM_DEFAULTS=/etc/default/earlyoom
EARLYOOM_WANTED="-r 3600 -n -m 5 -s 100,100 --prefer '(^|/)VRChat\.exe\$' --avoid '(^|/)(init|systemd|Xorg|Xwayland|sshd|monado-service|python|kwin_x11|kwin_wayland|plasmashell|gnome-shell|pipewire|wireplumber)\$'"

cmd_oom_setup() {
  command -v earlyoom >/dev/null 2>&1 || die "earlyoom não instalado: sudo pacman -S earlyoom"
  local current
  current=$(sed -n 's/^EARLYOOM_ARGS=//p' "$EARLYOOM_DEFAULTS" 2>/dev/null | tail -n1)
  info "atual:    ${current:-(nenhum)}"
  info "proposto: \"$EARLYOOM_WANTED\""
  if [[ "${1:-}" != "--apply" ]]; then
    info "Aplique com: ./start.sh oom-setup --apply   (pede sudo; guarda cópia em $EARLYOOM_DEFAULTS.camtrackvr.bak)"
    return 0
  fi
  [[ -f "$EARLYOOM_DEFAULTS" && ! -f "$EARLYOOM_DEFAULTS.camtrackvr.bak" ]] \
    && sudo cp "$EARLYOOM_DEFAULTS" "$EARLYOOM_DEFAULTS.camtrackvr.bak"
  printf '# Gerado por CamTrackVR (./start.sh oom-setup). Original em %s.camtrackvr.bak\nEARLYOOM_ARGS="%s"\n' \
    "$EARLYOOM_DEFAULTS" "$EARLYOOM_WANTED" | sudo tee "$EARLYOOM_DEFAULTS" >/dev/null || die "falha ao gravar $EARLYOOM_DEFAULTS"
  sudo systemctl enable --now earlyoom && sudo systemctl restart earlyoom || die "falha ao reiniciar o earlyoom"
  ok "earlyoom reconfigurado e ativo"
}

cmd_arms() {
  if (( $# == 0 )); then
    info "Braços pela webcam (fallback quando o celular perde a mão), em $ARMS_FILE:"
    info "  enabled $(arms_get enabled)   camera $(arms_get camera)   rotate $(arms_get rotate)" \
         "  width $(arms_get width)   height $(arms_get height)   altura $(arms_get altura) cm"
    info "Troque com: ./start.sh arms on | arms off | arms camera N | arms rotate 0|90|180|270 | arms altura 175"
    info "            (arms width 640 | arms height 480 = resolução da webcam)"
    return 0
  fi
  local key=$1 value=${2:-}
  case "$key" in
    on|off) value=$key; key=enabled ;;
  esac
  arms_valid "$key" "$value" \
    || die "uso: ./start.sh arms [on | off | camera N | rotate 0|90|180|270 | altura CM | width PX | height PX]"
  kv_set "$ARMS_FILE" "$key" "$value"
  ok "salvo: $key=$value"
  if [[ $key == enabled ]]; then
    if arms_enabled; then kv_set "$MONADO_CONFIG" arms true; else kv_set "$MONADO_CONFIG" arms false; fi
    is_running monado && info "Reinicie o Monado para o driver ler arms=$( arms_enabled && echo true || echo false ): ./start.sh restart-monado"
    if arms_enabled; then
      is_running arms || info "Inicie os braços com: ./start.sh restart-arms (ou pelo fluxo headless)"
    else
      stop_managed arms
    fi
  else
    is_running arms && info "Aplique com: ./start.sh restart-arms"
  fi
  return 0
}

cmd_restart_arms() {
  arms_enabled || die "os braços pela webcam estão desligados: ./start.sh arms on"
  stop_managed arms
  start_arms_background || return 1
  STARTED_ARMS=0   # pedido explícito: sobrevive ao fim deste script
}

cmd_position() {
  if (( $# == 0 )); then
    local source
    source=$(monado_config_raw position_source || echo phone)
    info "Posição da cabeça no driver: position_source=$source ($MONADO_CONFIG)"
    info "Troque com: ./start.sh position on|off   (aplique com restart-monado)"
    info "No PC, rode a interface com: CAMTRACKVR_HMD_POSITION=1 ./start.sh webcam"
    return 0
  fi
  case "$1" in
    on|webcam)  kv_set "$MONADO_CONFIG" position_source webcam; ok "position_source=webcam" ;;
    off|phone)  kv_set "$MONADO_CONFIG" position_source phone;  ok "position_source=phone" ;;
    *) die "uso: ./start.sh position [on|off]" ;;
  esac
  is_running monado && info "Aplique com: ./start.sh restart-monado"
  return 0
}

cmd_restart_hands() {
  ensure_python
  stop_managed hands
  start_hands_background || return 1
  STARTED_HANDS=0   # pedido explícito: sobrevive ao fim deste script
}
cmd_phone_camera()   { ensure_environment; run_ui "$PYTHON" main.py --phone-camera "$@"; }
cmd_test()           { ensure_environment; run_foreground "$PYTHON" -m pytest "$@"; }
cmd_install()        { ./install.sh; find_python || true; }

cmd_probe() {
  ensure_environment
  run_foreground "$PYTHON" tools/probe_openvr_compat.py \
    --runtime-json "$MONADO_RUNTIME" "$@"
}

cmd_monado() {
  require_exec "$MONADO_SERVICE"
  require_file "$MONADO_RUNTIME"

  if [[ "${1:-}" == "-d" || "${1:-}" == "--background" ]]; then
    start_monado_background || return 1
    STARTED_MONADO=0   # pedido explícito: sobrevive ao fim deste script
    info "Use './start.sh stop' para encerrar."
    return 0
  fi

  is_running monado \
    && die "monado-service já roda em segundo plano (pid $(read_pid monado)); use './start.sh stop'."

  info "Monado:  $MONADO_SERVICE"
  info "Runtime: $MONADO_RUNTIME"
  info "Pareie o celular no app do HMD. Ctrl+C encerra."
  apply_perf_settings
  ( cd "$MONADO_WORKDIR" &&
      run_foreground bash -c "$MONADO_STDIN_WRAPPER" _ "$MONADO_STDIN_FIFO" "$MONADO_SERVICE" )
  rm -f "$MONADO_STDIN_FIFO"
}

cmd_hello_xr() {
  require_file "$MONADO_RUNTIME"
  command -v hello_xr >/dev/null 2>&1 \
    || die "hello_xr não está no PATH (instale o pacote openxr)."
  is_running monado \
    || warn "monado-service não está rodando; inicie './start.sh monado -d' antes."
  info "O hello_xr usa o Monado e o celular já pareado."
  read -r -p "Enter para iniciar (Ctrl+C cancela)... " _ || exit 130
  ( cd "$MONADO_WORKDIR" &&
      run_foreground env XR_RUNTIME_JSON="$MONADO_RUNTIME" \
        hello_xr -g Vulkan2 -s Local )
}

cmd_xrizer_install() { ensure_environment; "$PYTHON" tools/xrizer_cli.py install; }
cmd_xrizer_check()   { ensure_environment; "$PYTHON" tools/xrizer_cli.py check; }
cmd_xrizer_remove()  { ensure_environment; "$PYTHON" tools/xrizer_cli.py remove; }

cmd_xrizer_launch() {
  ensure_environment
  [[ "${1:-}" == "--" ]] && shift
  (( $# > 0 )) || die "uso: ./start.sh xrizer-launch -- /caminho/do/jogo [args]"
  run_foreground "$PYTHON" tools/xrizer_cli.py launch \
    --runtime-json "$MONADO_RUNTIME" -- "$@"
}

# Ordem segura: o app do celular precisa estar aberto ANTES de o Monado iniciar.
start_stack() {
  ensure_environment
  info "Dica: abra o app no celular antes (o Monado só descobre o celular ao iniciar)."
  start_hands_background
  start_arms_background
  start_monado_background
  ensure_xrizer
}

cmd_default() {
  start_stack
  if is_running arms; then
    warn "os braços pela webcam estão usando a webcam: o body tracking da interface não vai abri-la"
    warn "(use ./start.sh headless, ou ./start.sh arms off)."
  fi

  info ""
  info "Fluxo padrão ativo:"
  info "  mãos:   $LOG_DIR/hands.log"
  info "  monado: $LOG_DIR/monado.log"
  info "  pareie o celular no app do HMD e mantenha esta janela aberta."
  info ""
  run_ui "$PYTHON" main.py
}

# Mesmo fluxo do default, sem a interface Qt (main.py): sobe mãos + Monado +
# xrizer e fica supervisionando até Ctrl+C, que encerra o que este comando iniciou.
cmd_headless() {
  start_stack
  wait_hands_ready || true

  local -a watch=()
  local name
  for name in monado hands arms; do
    is_running "$name" && watch+=("$name")
  done
  (( ${#watch[@]} > 0 )) || die "nenhum serviço está rodando."

  info ""
  info "Fluxo sem interface ativo (${watch[*]}). Ctrl+C encerra."
  info "  mãos:   $LOG_DIR/hands.log"
  info "  monado: $LOG_DIR/monado.log"
  info "  agora abra o jogo (Steam, com as Launch Options do xrizer)."
  info ""

  local -a still=()
  while (( ${#watch[@]} > 0 )); do
    sleep 2
    still=()
    for name in "${watch[@]}"; do
      if is_running "$name"; then
        still+=("$name")
      else
        warn "$name encerrou; veja $LOG_DIR/$name.log"
      fi
    done
    watch=(${still[@]+"${still[@]}"})
  done
  err "todos os serviços encerraram."
  return 1
}

# O Monado só descobre o celular ao iniciar: reinicie-o com o app já aberto.
cmd_restart_monado() {
  require_exec "$MONADO_SERVICE"
  require_file "$MONADO_RUNTIME"
  stop_managed monado
  rm -f "$MONADO_STDIN_FIFO"
  start_monado_background || return 1
  STARTED_MONADO=0   # pedido explícito: sobrevive ao fim deste script
  info "Jogos abertos perdem a sessão VR: feche e abra de novo."
  info "Se a imagem do celular não voltar, feche e reabra o app dele."
}

cmd_status() {
  find_python || true
  info "CamTrackVR"
  info "  raiz:    $ROOT"
  info "  python:  ${PYTHON:-<não encontrado>}"
  info "  monado:  $MONADO_SERVICE"
  info "  runtime: $MONADO_RUNTIME"
  info "  logs:    $LOG_DIR"
  info "  run:     $RUN_DIR"
  info "  mãos:    câmera $(hand_camera_current) (--hand-camera), delegate $(hands_delegate_current) (--delegate)"
  [[ -n "$HANDS_ARGS" ]] && info "  mãos:    argumentos extras: $HANDS_ARGS"

  local name pid
  for name in monado hands arms; do
    if is_running "$name"; then
      info "  $name: rodando (pid $(read_pid "$name"))"
    else
      info "  $name: parado"
    fi
  done

  # Estado do celular e do tracking, quando os serviços estão no ar.
  if is_running monado; then
    if grep -q "Phone HMD" "$LOG_DIR/monado.log" 2>/dev/null; then
      info "  celular no Monado: encontrado (Phone HMD)"
    elif grep -q "Simulated HMD" "$LOG_DIR/monado.log" 2>/dev/null; then
      warn "celular NÃO encontrado pelo Monado (HMD simulado): abra o app e rode ./start.sh restart-monado"
    fi
    if command -v ss >/dev/null 2>&1; then
      local link
      link=$(ss -tn state established '( sport = :5501 )' 2>/dev/null | tail -n +2 | wc -l)
      if (( link > 0 )); then
        info "  celular conectado (config TCP 5501): sim"
      else
        info "  celular conectado (config TCP 5501): não (abra/recarregue o app)"
      fi
    fi
  fi
  if is_running hands; then
    local last
    last=$(grep -o 'hands in=[^ ]* out=[^ ]* fps=[^ ]*' "$LOG_DIR/hands.log" 2>/dev/null | tail -n 1 || true)
    if [[ -n "$last" ]]; then
      info "  mãos: $last"
    elif grep -q "hand_estimator_ready" "$LOG_DIR/hands.log" 2>/dev/null; then
      info "  mãos: modelo pronto, aguardando imagens do celular"
    else
      info "  mãos: carregando o modelo..."
    fi
  fi
  if is_running arms; then
    local arms_last
    arms_last=$(grep -o 'arms fps=.*' "$LOG_DIR/arms.log" 2>/dev/null | tail -n 1 || true)
    info "  braços: ${arms_last:-carregando o modelo...}"
  fi
  if arms_enabled && is_running monado && ! grep -q "phone arms: enabled" "$LOG_DIR/monado.log" 2>/dev/null; then
    warn "braços ligados, mas o Monado subiu sem eles: ./start.sh restart-monado"
  fi
  if pgrep -f '[V]RChat.exe' >/dev/null 2>&1; then
    info "  VRChat: rodando"
  fi

  [[ -x "$MONADO_SERVICE" ]] || warn "monado-service não encontrado"
  [[ -f "$MONADO_RUNTIME" ]] || warn "runtime OpenXR não encontrado"
}

cmd_stop() { stop_all_services; }

cmd_logs() {
  local name=${1:-monado} file
  file="$LOG_DIR/$name.log"
  [[ -f "$file" ]] || die "log não encontrado: $file"
  run_foreground tail -n 200 -f "$file"
}

# --------------------------------------------------------------------- menu

usage() {
  cat <<'EOF'
Uso: ./start.sh [comando] [argumentos]

Sem argumentos abre o menu interativo.

Comandos:
  default, all      instala se preciso + mãos + Monado + xrizer + interface
  headless, nogui   o mesmo fluxo, sem a interface Qt (supervisiona até Ctrl+C)
  webcam            interface Qt com rastreamento corporal (webcam)
  synthetic         interface Qt com esqueleto sintético
  preview           interface Qt sem envio OSC
  hands             tracking de mãos no PC (celular 5505 -> 5504)
  phone-camera      prévia apenas da câmera do celular
  monado [-d]       monado-service em primeiro plano (-d = segundo plano)
  restart-monado    reinicia o monado-service (abra o app do celular antes)
  euro [NIVEL]      mostra/escolhe a suavização das mãos: muito-suave (padrão), suave, padrao, sensivel
  hand-camera [20|21]  mostra/escolhe a câmera das mãos (--hand-camera; 20 padrão, 21 ultra-wide)
  hands-delegate [cpu|gpu]  mostra/escolhe o delegate do MediaPipe das mãos (padrão cpu)
  perf [CHAVE VALOR]  mostra/ajusta o desempenho do Monado: comp PCT (90), scale FATOR (0.90), hz 30|45|60 (60),
                    bitrate KBPS (18000), deblock off|A,B (0,0)
  config            mostra a configuração efetiva do driver (somente leitura)
  launch-options    imprime a linha de Opções de inicialização do Steam (VRChat + xrizer + Monado + GameMode;
                    --no-nvidia, --no-gamemode)
  oom-setup [--apply]  mostra/aplica o earlyoom ajustado para zram (mata o VRChat antes do PC travar)
  restart-hands     reinicia só o serviço de mãos (aplica a suavização escolhida)
  arms [on|off|CHAVE VALOR]  braços pela webcam quando o celular perde a mão: camera N, rotate 0|90|180|270,
                    altura CM (sua altura; corrige o comprimento do braço)
  restart-arms      reinicia só os braços pela webcam
  position [on|off] posição da cabeça pela webcam no driver (position_source=webcam|phone);
                    na interface, use CAMTRACKVR_HMD_POSITION=1
  calibrate-palm D  mede o tamanho da sua palma (mão espalmada a D metros da câmera, ex.: 0.40)
  hello-xr          hello_xr usando o runtime do Monado
  probe             diagnóstico OpenVR/xrizer/OpenComposite
  test              executa pytest
  install           executa ./install.sh
  xrizer-install    instala/atualiza o xrizer oficial
  xrizer-check      verifica a instalação do xrizer
  xrizer-remove     remove a instalação isolada do xrizer
  xrizer-launch     executa um jogo: xrizer-launch -- /caminho/jogo [args]
  status            serviços, celular conectado e estado do tracking de mãos
  stop              para monado/hands iniciados em segundo plano
  logs [monado|hands]  acompanha o log (monado por padrão)
  -h, --help        mostra esta ajuda

Variáveis:
  MONADO_BUILD      diretório do build do Monado (padrão third_party/monado-phone/build, ou
                    ~/src/monado-phone/build se bin/ não existir)
  CAMTRACKVR_BIN_DIR  pasta com monado-service/openxr_monado-dev.json (padrão ./bin)
  MONADO_SERVICE    binário do monado-service
  MONADO_RUNTIME    openxr_monado-dev.json
  PYTHON            interpretador Python (padrão: .venv/bin/python)
  XRT_LOG           nível de log do Monado (ex.: debug)
  CAMTRACKVR_LOG_DIR  diretório de logs
  CAMTRACKVR_RUN_DIR  diretório de PIDs/FIFO
  CAMTRACKVR_EURO   nível de suavização das mãos (sobrepõe o salvo por `./start.sh euro`)
  CAMTRACKVR_HAND_CAMERA  preset da câmera de mãos, 20|21 (sobrepõe `./start.sh hand-camera`)
  CAMTRACKVR_HANDS_DELEGATE  delegate do MediaPipe, cpu|gpu (sobrepõe `./start.sh hands-delegate`)
  CAMTRACKVR_HANDS_ARGS  argumentos extras do tracking de mãos (ex.: "--no-smoothing")
  CAMTRACKVR_COMP_SCALE / CAMTRACKVR_SCREEN_SCALE / CAMTRACKVR_REFRESH_HZ / CAMTRACKVR_BITRATE /
  CAMTRACKVR_DEBLOCK  sobrepõem o salvo por `./start.sh perf` (XRT_COMPOSITOR_SCALE_PERCENTAGE também vale)
EOF
}

print_menu() {
  cat <<'EOF'

CamTrackVR
  D) Fluxo padrão (instala se preciso + mãos + Monado + xrizer + interface)
  H) Fluxo sem interface (mãos + Monado + xrizer, sem a janela Qt)
  1) Interface com webcam
  2) Interface sintética
  3) Interface só prévia (sem OSC)
  4) Mãos no PC (celular -> 5505 -> 5504)
  5) Prévia da câmera do celular
  6) monado-service em primeiro plano
  7) hello_xr
  8) Diagnóstico OpenVR/xrizer
  9) Testes
 10) Instalar ambiente
 11) xrizer: instalar/atualizar
 12) xrizer: verificar
 13) xrizer: remover
 14) xrizer: executar um jogo
  e) Suavização das mãos (One Euro): escolher o nível
  c) Câmera das mãos (--hand-camera: 20 padrão, 21 ultra-wide)
  g) Delegate das mãos (--delegate: cpu ou gpu NVIDIA)
  m) Reiniciar só o serviço de mãos
  p) Desempenho do Monado (compositor, screen_scale, Hz, bitrate, deblock)
  s) Status dos serviços
  r) Reiniciar o Monado (abra o app do celular antes)
  x) Parar serviços em segundo plano
  0) Sair
EOF
}

interactive_menu() {
  local choice
  while true; do
    print_menu
    read -r -p "> " choice || exit 0
    case "$choice" in
      D|d|default|all) cmd_default || true ;;
      H|h|headless|nogui) cmd_headless || true ;;
      1) cmd_webcam || true ;;
      2) cmd_synthetic || true ;;
      3) cmd_preview || true ;;
      4) cmd_hands || true ;;
      5) cmd_phone_camera || true ;;
      6) cmd_monado || true ;;
      7) cmd_hello_xr || true ;;
      8) cmd_probe || true ;;
      9) cmd_test || true ;;
      10) cmd_install || true ;;
      11) cmd_xrizer_install || true ;;
      12) cmd_xrizer_check || true ;;
      13) cmd_xrizer_remove || true ;;
      14)
        local -a game=()
        read -r -p "Comando do jogo: " -a game || continue
        (( ${#game[@]} > 0 )) || { warn "comando vazio"; continue; }
        cmd_xrizer_launch "${game[@]}" || true
        ;;
      e|E|euro)
        cmd_euro
        read -r -p "Nível (muito-suave|suave|padrao|sensivel, Enter mantém): " level || continue
        [[ -n "$level" ]] && { cmd_euro "$level" || true; } ;;
      c|C|hand-camera)
        cmd_hand_camera
        read -r -p "Câmera (20|21, Enter mantém): " hcam || continue
        [[ -n "$hcam" ]] && { cmd_hand_camera "$hcam" || true; } ;;
      g|G|hands-delegate)
        cmd_hands_delegate
        read -r -p "Delegate (cpu|gpu, Enter mantém): " hdel || continue
        [[ -n "$hdel" ]] && { cmd_hands_delegate "$hdel" || true; } ;;
      m|M|restart-hands) cmd_restart_hands || true ;;
      p|P|perf)
        cmd_perf
        read -r -p "Ajuste (ex.: 'comp 88', 'hz 45', 'bitrate 20000', 'deblock off'; Enter mantém): " pkey pval || continue
        [[ -n "${pkey:-}" ]] && { cmd_perf "$pkey" "${pval:-}" || true; } ;;
      s|S|status) cmd_status ;;
      r|R|restart-monado) cmd_restart_monado || true ;;
      x|X|stop) cmd_stop ;;
      0|q|Q) exit 0 ;;
      *) warn "opção inválida: $choice" ;;
    esac
    info ""
  done
}

# --------------------------------------------------------------------- main

main() {
  case "${1:-}" in
    "" ) interactive_menu ;;
    -h|--help|help) usage ;;
    default|all) cmd_default ;;
    headless|nogui) cmd_headless ;;
    webcam) shift; cmd_webcam "$@" ;;
    synthetic) shift; cmd_synthetic "$@" ;;
    preview) shift; cmd_preview "$@" ;;
    hands) shift; cmd_hands "$@" ;;
    phone-camera) shift; cmd_phone_camera "$@" ;;
    monado) shift; cmd_monado "$@" ;;
    restart-monado) cmd_restart_monado ;;
    restart-hands) cmd_restart_hands ;;
    launch-options) shift; cmd_launch_options "$@" ;;
    oom-setup) shift; cmd_oom_setup "$@" ;;
    arms) shift; cmd_arms "$@" ;;
    restart-arms) cmd_restart_arms ;;
    position) shift; cmd_position "$@" ;;
    euro) shift; cmd_euro "$@" ;;
    hand-camera) shift; cmd_hand_camera "$@" ;;
    hands-delegate) shift; cmd_hands_delegate "$@" ;;
    perf) shift; cmd_perf "$@" ;;
    config) cmd_config ;;
    calibrate-palm) shift; cmd_calibrate_palm "$@" ;;
    hello-xr) cmd_hello_xr ;;
    probe) shift; cmd_probe "$@" ;;
    test) shift; cmd_test "$@" ;;
    install) cmd_install ;;
    xrizer-install) cmd_xrizer_install ;;
    xrizer-check) cmd_xrizer_check ;;
    xrizer-remove) cmd_xrizer_remove ;;
    xrizer-launch) shift; cmd_xrizer_launch "$@" ;;
    status) cmd_status ;;
    stop) cmd_stop ;;
    logs) shift; cmd_logs "$@" ;;
    *) err "comando desconhecido: $1"; usage >&2; exit 2 ;;
  esac
}

cleanup() {
  local status=$?
  trap - EXIT INT TERM
  stop_started_services
  exit "$status"
}

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

main "$@"
