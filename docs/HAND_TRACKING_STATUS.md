# Estado do hand tracking e visibilidade no SteamVR

## Resultado

**Hand tracking MediaPipe não chega atualmente ao driver SteamVR.** A dependência MediaPipe existe, mas o wrapper localizado é MediaPipe Pose/body (`camtrackvr/core/pose_estimator.py:1-10,26-60`), não detector de mãos. O app Android e o protocolo de rede existem em `android_hmd/`, mas não há Hand Landmarker nem publicação de mãos no SteamVR; ver `AGENT.md` §4.3.

O caminho body tracking → OSC para VRChat é descrito no projeto e o usuário reporta funcional. Esta verificação foi documental; sessão ao vivo não foi rodada. OSC para avatar VRChat não equivale a trackers registrados no SteamVR.

## O que o driver registra

O provider em `steamvr_driver/src/driver.cpp:742-764` cria e registra um HMD e dois `TrackedDeviceClass_Controller`, além de componentes opcionais de display redirect. Nesse trecho não registra `TrackedDeviceClass_GenericTracker`. Não foi encontrado caminho de hand landmarks, `CreateSkeletonComponent` ou entrada de esqueleto do SteamVR. O bridge virtual existente recebe DS4/mouse e gera controle virtual, não uma mão MediaPipe (`camtrackvr/steamvr/bridge.py`).

## Como observar sem vídeo de retorno no telefone

1. Para observar o que já existe de body/OSC: iniciar CamTrackVR (`./run.sh`), habilitar OSC no VRChat Desktop e observar avatar pela janela/mirror do VRChat. Isso valida OSC do avatar, não trackers SteamVR nem mãos.
2. Para observar controles virtuais: iniciar `python -m camtrackvr.steamvr.bridge`, usar DS4 ou mouse e observar lista/poses no SteamVR. Isso também não valida hand tracking.
3. Ver trackers dentro de VRChat requer runtime e cena VR. O compositor desta máquina tem logs anteriores de falha direct mode/DRM lease; teste visual atual **NÃO VERIFICADO**.

Os passos são procedimentos propostos, não executados nesta auditoria. Não houve alteração no body tracking, OSC ou 3DOF.

## Faltas para hand tracking real

- Modelo/API MediaPipe Hands ou Hand Landmarker alimentado por câmera.
- Transporte de landmarks/poses até o PC com timestamps e validade.
- Conversão para poses/esqueleto e publicação como input SteamVR ou trackers, com calibração de câmera e coordenadas.
- Teste mostrando mão/controlador no SteamVR ou aplicação compatível e registrando perda/latência.

Comandos: `rg -n "mediapipe|hand|skeleton|GenericTracker|OSC"` em `camtrackvr`, `phone_hand_tracking`, `android_hmd` e `steamvr_driver`, e leitura dos arquivos citados. Nenhuma inferência de mão detectada foi promovida a funcionalidade.
