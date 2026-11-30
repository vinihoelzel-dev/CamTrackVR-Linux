# Contribuindo

Obrigado por contribuir com o CamTrackVR Linux. Este documento cobre apenas o
básico para executar os testes e montar o driver SteamVR localmente.

## Antes de começar

- Leia o `README.md` e o `AGENT.md`. O arquivo `Não_toque_antigo.md` é histórico
  e deve permanecer intacto.
- Não altere configurações do SteamVR ou do registro sem fazer backup primeiro.
- Não comite `.venv`, APKs, `.so`, logs, dumps ou configurações locais.

## Ambiente

- Linux x86_64.
- Python 3.11 a 3.14.
- CMake 3.24+ e compilador C++17 para o driver.
- Android SDK caso você vá compilar o app.

## Testes

```sh
./test.sh
```

Para verificar rapidamente os módulos Python:

```sh
python -m compileall -q camtrackvr tests
```

## Driver SteamVR

O build padrão usa os headers do OpenVR baixados pelo CMake:

```sh
cmake -S steamvr_driver -B build/steamvr-driver \
  -DCMAKE_BUILD_TYPE=Release \
  -DCAMTRACKVR_ENABLE_DIRECT_MODE_PROBE=ON \
  -DCAMTRACKVR_ENABLE_DIRECT_MODE_CAPTURE=ON \
  -DCAMTRACKVR_BUILD_SCENE_PROBE=ON
cmake --build build/steamvr-driver -j2
```

O diretório `build/` é ignorado pelo Git.

## Commits

- Use mensagens curtas no imperativo, por exemplo: `fix: corrige timestamp RTP`.
- Agrupe mudanças relacionadas; não inclua artefatos de build.
- Antes de enviar, rode `./test.sh` e `git diff --check`.
- O repositório pode não ter remote configurado; confirme antes de fazer push.
