#!/usr/bin/env sh
# Build the phone HMD APK with the pinned JDK 17 + Gradle 8.11.1 toolchain.
#
# The toolchain is downloaded once into ~/.cache/camtrackvr-android-toolchain.
# Override its location with CAMTRACKVR_ANDROID_TOOLCHAIN and the SDK with
# ANDROID_HOME (default: ~/Android/Sdk).
set -eu

HERE="$(cd "$(dirname "$0")" && pwd)"
TOOLCHAIN="${CAMTRACKVR_ANDROID_TOOLCHAIN:-$HOME/.cache/camtrackvr-android-toolchain}"
GRADLE="$TOOLCHAIN/gradle-8.11.1/bin/gradle"
JDK="$(find "$TOOLCHAIN" -maxdepth 1 -type d -name 'jdk-17*' 2>/dev/null | head -n 1)"

if [ ! -x "$GRADLE" ]; then
    echo "Gradle 8.11.1 not found at $GRADLE" >&2
    echo "Download it into $TOOLCHAIN (gradle-8.11.1-bin.zip)." >&2
    exit 2
fi
if [ -z "$JDK" ]; then
    echo "JDK 17 not found in $TOOLCHAIN" >&2
    exit 2
fi

export JAVA_HOME="$JDK"
export PATH="$JAVA_HOME/bin:$PATH"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Android/Sdk}"
unset ANDROID_SDK_ROOT

cd "$HERE"
if [ "$#" -eq 0 ]; then
    set -- assembleDebug
fi
exec "$GRADLE" --no-daemon "$@"
