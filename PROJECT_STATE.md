# Estado atual do projeto CamTrackVR-Linux

Atualizado em 2026-12-23 (notas de 2026-12-24/26).

## Atualizações recentes (2026-12-24/26)

- **Mãos:** decisão de manter o tracking **no PC** como caminho principal; o
  modo no celular fica experimental/suspenso. Motivo: teto de ~6–8 resultados/s
  do MediaPipe no Redmi Note 8 (não é rede/resolução; GPU delegate confirmado,
  CPU/XNNPACK pior). Benchmarks do PC: 18 fps em CPU (~1 núcleo) e 30 fps em
  GPU NVIDIA (~0,47 núcleo + ~31% da GPU). Detalhes em `docs/REFERENCE.md` §B.9
  e `docs/ROADMAP.md` §6.
- **ARCore:** bloqueado por agora — a unidade de referência está sem a câmera
  principal; não é possível desenvolver/validar ARCore nesta unidade.
- **Artefatos locais (fora do git):** APK de teste, build estável anterior,
  `experiment.diff` e benchmarks em `bin/` / `bin/hand_bench_artifacts/`.
  O fonte do fork foi restaurado sem o experimento de conversão otimizada;
  `./compile.sh app` sobrescreve `bin/MonadoPhone-camtrackvr.apk`.
- **Posição por webcam:** patch `0014-driver-webcam-head-position.patch` e
  `camtrackvr/position/` são trabalho local parcial, ainda fora da série
  validada/confirmada deste snapshot.

## Estado de roadmap

- CT-02 Configuration Reliability: aprovado pelo SubQ Savant.
- CT-03 UDP Pose Receiver Hardening: aprovado pelo SubQ Savant.
- CT-05 Tracking Timeout & Invalidation: aprovado pelo SubQ Savant.
- CT-06 Camera Lifecycle & Arbitration: implementação concluída; aguardando nova revisão independente.
- CT-04, CT-09 e outras tarefas futuras não foram iniciadas.

## Implementação atual

### CT-02

- Defaults centralizados por domínio.
- Validação e fallback previsível no driver.
- Diagnóstico `./start.sh config`.
- Persistência atomicamente protegida.
- Patch reproduzível `0010`.

### CT-03

- Parser de pose de 40 bytes com tamanho exato.
- Validação de tracking, finitude, quaternion e origem por IP.
- Buffer de 41 bytes para distinguir datagrama maior.
- Patch reproduzível `0011`.

### CT-05

- Timeout monotônico independente para pose, mãos e braços.
- Pose: 500 ms.
- Mãos: 750 ms.
- Braços: 750 ms por padrão.
- Invalidação sem reutilizar histórico antigo.
- Patch reproduzível `0012`.

### CT-06

- Lifecycle Android com geração de sessão.
- `Camera2HandSource`, `PhoneFrameSender` e `ArCorePose` protegidos contra callbacks antigos.
- Política explícita ARCore / PC frames / Camera2.
- Reconfiguração em runtime com stop-before-start.
- `CameraSourceCoordinator` serializa alternâncias rápidas.
- `CameraRegistry` Python usa ownership por token e lock de arquivo entre processos.
- `CameraCapture` possui estados CLOSED/OPENING/OPEN/RUNNING/STOPPING/ERROR.
- Patch reproduzível `0013`.

## Séries de patches

O diretório `orig_patch/monado-phone/` contém, nesta ordem:

1. `0010-config-centralize-defaults-and-validation.patch`
2. `0011-driver-harden-udp-pose-receiver.patch`
3. `0012-driver-invalidate-stale-tracking.patch`
4. `0013-android-camera-lifecycle.patch`

Além desses, existe localmente `0014-driver-webcam-head-position.patch`
(parcial, sem validação física; não incluído na reconstrução validada acima).

Os patches são reproduzidos em clone temporário por `apply_patch.sh`. A árvore atual do fork permanece deliberadamente suja; não descarte nem committe essas alterações locais.

## Validações registradas

- Suite Python completa: 131 testes aprovados.
- JUnit Android `testDebugUnitTest`: aprovado.
- Build Android `./compile.sh app`: aprovado.
- Build Monado `./compile.sh monado`: aprovado.
- `bash -n start.sh`: aprovado.
- `git diff --check`, `git diff --cached --check` e diff do fork: aprovados.
- Reconstrução dos 13 patches em clone temporário: aprovada.

## Validação ADB

Dispositivo físico usado:

- Modelo: Redmi Note 8.
- Android: 17.
- Serial: `d79a68df`.

Resultados:

- ARCore ligado: câmera 0 conectada.
- ARCore desligado: câmera 0 desconectada.
- Camera2 mãos: câmera 20 conectada.
- ARCore ligado durante Camera2: câmera 20 desconectada antes da câmera 0 conectar.
- Alternância rápida: eventos sequenciais, sem dois clientes ativos simultaneamente.
- `handTrackingOnPc`: troca Camera2 → PhoneFrameSender.
- Desabilitar hand tracking: nenhum cliente de câmera ativo.
- Reabilitar: câmera 20 reconecta.
- Background/foreground: câmera 0 desconecta e reconecta.

## Continuação recomendada

1. Executar nova revisão independente do CT-06.
2. Não iniciar CT-04 até o CT-06 ser aprovado.
3. Antes de continuar, verificar `git status` e preservar alterações preexistentes fora do escopo.
4. Revalidar `apply_patch.sh` em clone temporário após qualquer mudança no fork.
5. Reexecutar os testes e builds descritos acima.

## Limitações

- Não foi testado uso físico simultâneo de duas câmeras; o projeto adota exclusividade explícita.
- A validação ADB depende do dispositivo conectado e do PC respondendo ao discovery.
- ARCore não é viável nesta unidade enquanto a câmera principal estiver ausente/quebrada; o teste de ADB acima apenas verifica o ciclo de abertura da câmera 0.
- Não há autenticação criptográfica nova no receptor pose.
- Não foram implementados CT-04, CT-09 ou CT-10.
