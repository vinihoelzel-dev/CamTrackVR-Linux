# Changelog

Todas as mudanças notáveis deste repositório são documentadas aqui.

O formato é baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/).

## [Unreleased]

### Migração para Monado (2026-11-29/30)

- HMD funcionando via Monado (fork monado-phone) — patch em
  `integrations/monado-phone/`: vídeo H.264 (x264), pose 3DOF por sensores,
  descoberta por IP/broadcast, decodificação em thread própria, lente no
  celular (k1, k2, separação, zoom) e mãos por câmera auxiliar Camera2.
- Caminho SteamVR congelado: compositor derruba a GTX 750 Ti (Xid 13).
- Camada Vulkan de compatibilidade (`tools/vulkan_compat/`) e
  `tools/start_steamvr_compat.sh`, mantidas como histórico.

### Adicionado

- Probe de direct mode do SteamVR Linux no driver OpenVR.
- Captura das texturas finais do compositor via Vulkan external memory FD.
- Cena de teste com tabuleiros diferentes por olho (`camtrackvr_scene_probe`).
- Receptor Android de H.264/RTP com MediaCodec e renderização lado a lado.

### Alterado

- Transporte de pose do Android e processamento de sequência no HMD virtual.
- Cálculo do timestamp RTP para o clock de 90 kHz.
- Parser Annex-B e fronteiras de NALs do stream H.264.

### Corrigido

- Receptor Android usando a porta UDP configurada.
- Descarte incorreto do primeiro frame quando o timestamp anterior era zero.

### Em validação

- Estabilidade do `vrcompositor` após a conexão de um app: ainda há watchdog em
  `WaitForPresent`. Não considere o fluxo de vídeo concluído até uma sessão longa
  e estável no celular.
