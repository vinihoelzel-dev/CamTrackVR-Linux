# Changelog

Todas as mudanças notáveis deste repositório são documentadas aqui.

O formato é baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/).

## [Unreleased]

### Tracking de mãos no PC (2026-11-30)

- Corrigido o travamento da câmera auxiliar após ~80 frames: o app agora captura
  YUV_420_888 e comprime JPEG na CPU, em vez de usar o encoder JPEG de hardware
  do Redmi (limitado a 1 job, `ongoing job already reach max 1`). Padrão ajustado
  para 12 fps / JPEG q50.
- Corrigido `HandEstimator.convert_landmarks()` para aceitar containers de
  landmarks do MediaPipe (`NormalizedLandmark`), não apenas arrays numpy. Sem
  isso, qualquer mão detectada causava `float() argument ... not 'NormalizedLandmark'`.
- Validado no Redmi Note 8: 1835 frames seguidos sem travar câmera, ~10 fps
  estáveis, 0 erros; mão real detectada gerou pacotes de 261 bytes (21 landmarks)
  na UDP 5504, visíveis como `Hand-Tracking Left/Right` no `hello_xr`.
- Brilho da tela do app do fork reduzido de 100% para 65% por padrão,
  ajustável em Configurações → Tela (20–100%).
- Novo módulo `camtrackvr.hands`: recebe JPEG do celular (UDP 5505), executa
  MediaPipe HandLandmarker no PC e publica os 21 landmarks por mão em UDP 5504
  para o `monado-service`, sem alterar o driver.
- `python main.py --phone-hands` (ou `--source local` para testar com webcam).
- No fork do app: modo “Tracking de mãos no PC”, com envio JPEG por Camera2 em
  vez de MediaPipe no celular, reduzindo calor e consumo de bateria.
- Pipeline validada com webcam local (~24 fps) e emissor JPEG simulado (~15 fps).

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
