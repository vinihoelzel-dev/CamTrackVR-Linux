# Avisos de terceiros e origem do código

O código próprio deste repositório está sob a licença MIT (`LICENSE`). Este arquivo registra o que
vem de outros projetos ou foi gerado com ferramentas de IA.

## Dependências com código modificado (não ficam neste repositório)

| Projeto | Origem | Licença | Como entra |
|---|---|---|---|
| monado-phone (driver `phone` + app Android) | https://github.com/ttomf/monado-phone, fork do Monado (https://gitlab.freedesktop.org/monado/monado) | BSL-1.0 | clonado em `third_party/` por `./apply_patch.sh` (base `b7c244e`) |

As alterações do CamTrackVR sobre o monado-phone ficam em `orig_patch/monado-phone/*.patch`
(`git format-patch`). Esses patches contêm código derivado do monado-phone e **continuam sob a
licença BSL-1.0** do fork, não MIT.

## Dependências usadas sem alteração

- **xrizer v0.6** (https://github.com/Supreeeme/xrizer): release baixada e verificada por SHA-256
  (`camtrackvr/xrizer.py`). Licença não verificada neste repositório.
- **OpenVR SDK** (https://github.com/ValveSoftware/openvr): baixado pelo CMake do `steamvr_driver`
  em commit fixo. Licença não verificada.
- **MediaPipe** e os modelos `models/*.task` (Google; Apache-2.0 segundo a documentação do
  projeto, sem aviso embutido aqui). O `install.sh` baixa os modelos se faltarem.

## Código gerado com IA

- `tools/vulkan_compat/` (camada Vulkan para GPUs Maxwell 1) e partes do `steamvr_driver/` foram
  escritas com modelos de IA em sessões anteriores. A origem exata da camada Vulkan não está
  documentada (veio de `/tmp/opencode/vkcompat`) e não se sabe se houve adaptação de outro projeto.
  Serve só ao caminho SteamVR, hoje congelado.
- Comentários em `steamvr_driver/src` citam o comportamento do ALVR
  (https://github.com/alvr-org/ALVR, MIT) como referência; não foi identificado código copiado.
- O README do monado-phone declara uso de IA generativa no app Android e no depuramento.
