# Contribuindo

Obrigado por contribuir com o CamTrackVR Linux. Este documento cobre o básico
para rodar os testes, compilar e manter a documentação.

## Antes de começar

- Leia o `README.md` e o `AGENT.md`; o estado atual está em `docs/STATE.md` e o
  guia de build em `docs/DEVELOPMENT.md`.
- Não altere configurações do SteamVR ou do registro sem fazer backup primeiro.
- Não comite `.venv`, APKs, `.so`, logs, dumps, `third_party/`, `bin/` ou
  configurações locais.
- O fork em `third_party/monado-phone` pode estar deliberadamente sujo com
  trabalho em andamento; não o limpe nem rode `apply_patch.sh --reset` sem
  preservar os patches.

## Ambiente

- Linux x86_64.
- Python 3.11 a 3.14.
- CMake 3.24+, Ninja, GStreamer (x264) e headers Vulkan para o Monado.
- JDK e Android SDK caso você vá compilar o app.

```sh
./install_deps.sh     # pacotes do sistema + venv
./apply_patch.sh      # fork monado-phone + patches
./compile.sh          # Monado + APK -> bin/
```

## Testes

```sh
./test.sh
.venv/bin/python tools/verify_geometry.py --synthetic
QT_QPA_PLATFORM=offscreen .venv/bin/python tools/ui_smoke.py
bash -n start.sh
```

Para verificar rapidamente os módulos Python:

```sh
python -m compileall -q camtrackvr tests
```

Testes direcionados de C/Bash (configuração e script de start):

```sh
./test.sh tests/test_phone_config.py tests/test_start_script.py
```

## Driver SteamVR (legado)

O caminho atual é o Monado. O driver OpenVR continua no repositório como
legado; o build padrão usa os headers do OpenVR baixados pelo CMake:

```sh
cmake -S steamvr_driver -B build/steamvr-driver \
  -DCMAKE_BUILD_TYPE=Release \
  -DCAMTRACKVR_ENABLE_DIRECT_MODE_PROBE=ON \
  -DCAMTRACKVR_ENABLE_DIRECT_MODE_CAPTURE=ON \
  -DCAMTRACKVR_BUILD_SCENE_PROBE=ON
cmake --build build/steamvr-driver -j2
```

O diretório `build/` é ignorado pelo Git.

## Documentação

- `README.md` é a porta de entrada; `AGENT.md` tem as regras para agentes.
- `docs/` contém cinco documentos: `STATE.md` (estado), `ARCHITECTURE.md`,
  `DEVELOPMENT.md`, `ROADMAP.md` e `REFERENCE.md` (histórico e medições).
- `CHANGELOG.md` registra mudanças; `NOTICE.md`, licenças e origens.
- Não crie `README.md` em subpastas. Atualize `docs/STATE.md` quando o estado
  mudar e registre evidências em vez de afirmações.

## Commits

- Use mensagens curtas no imperativo, por exemplo: `fix: corrige timestamp RTP`.
- Agrupe mudanças relacionadas; não inclua artefatos de build.
- Antes de enviar, rode `./test.sh` e `git diff --check`.
- O repositório pode não ter remote configurado; confirme antes de fazer push.
