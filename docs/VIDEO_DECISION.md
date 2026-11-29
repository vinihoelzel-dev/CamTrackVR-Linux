# Decisão de arquitetura para devolver vídeo ao telefone

## Decisão (2026-11-29)

**ALVR rejeitado.** O usuário informou que o ALVR quebra no sistema atual. A
opção de adotar o servidor ALVR (antiga opção A) está descartada e não deve ser
recomendada por nenhum documento deste repositório.

Essa decisão mantém o escopo original do `AGENT.md`: o ALVR não é dependência,
servidor, cliente, fallback nem solução de streaming.

## Estado do ambiente

Apesar da decisão, o runtime ainda aponta para o ALVR:

```text
vrcompositor -> ~/.local/share/ALVR-Launcher/.../alvr/vrcompositor-wrapper
External Drivers:
    alvr_server : ~/.local/share/ALVR-Launcher/.../lib64/alvr
    camtrackvr : ~/.local/share/camtrackvr/steamvr-driver/drivers/camtrackvr
```

**Correção 2 concluída em 2026-11-29:**
- `vrcompositor` restaurado para o binário original (`vrcompositor-launcher.sh` / `vrcompositor.real`)
- `alvr_server` removido do `vrpathreg`
- Registro confirma apenas `camtrackvr`

O binário original continua presente em
`SteamVR/bin/linux64/vrcompositor.real` (e `vrcompositor-launcher.sh`).

## Bloqueio do compositor (descoberto em 2026-11-29)

O compositor SteamVR **não inicia** devido a incompatibilidade de GPU:

| Componente | GPU |
|---|---|
| Sessão X11 / `glxinfo` | **Intel HD Graphics 2500 (iGPU)** |
| Monitor (HDMI-1) | **NVIDIA GTX 750 Ti (dGPU, card1)** |
| `vrcompositor` (Vulkan) | Tenta direct mode no RandR output 0x42 (NVIDIA) |

O compositor encontra o display na NVIDIA (32 modes, 1920x1080@75Hz máx), mas **não consegue obter DRM lease** porque o X server roda na Intel e não tem DRM master na NVIDIA.

Tentativas já feitas (todas falharam com `CannotDRMLeaseDisplay`):
- Offload explícito (`__NV_PRIME_RENDER_OFFLOAD=1 __GLX_VENDOR_LIBRARY_NAME=nvidia VK_DRIVER_FILES=...`)
- `VALVE_SKIP_RUNTIME_SAFETY=1` para bypassar Steam Linux Runtime
- `preferredRefreshRate: 60` no `steamvr.vrsettings`

**Solução necessária:** o X server deve rodar na NVIDIA como GPU primária de display. Isso exige:
1. Criar `/etc/X11/xorg.conf.d/99-nvidia-primary.conf` com layout que use NVIDIA como `Screen0`.
2. Reiniciar o X server (logout/login ou reboot).

Configuração sugerida em `/tmp/xorg-nvidia-primary.conf`.

## Consequências

- O caminho de vídeo precisa ser próprio do CamTrackVR
  (`IVRVirtualDisplay`/`DisplayRedirect`), não um fork do ALVR.
- O bloqueio imediato não é o protocolo de vídeo: é fazer o compositor do
  SteamVR iniciar neste Linux sem ALVR (`AGENT.md`, Correção 3).
- A captura do backbuffer composto continua **NÃO VERIFICADA**
  (`docs/VIDEO_PIPELINE_STAGE1_BLOCKER.md`).

## Registro histórico da comparação

A tabela abaixo foi escrita antes da decisão e fica como registro. As opções B e
C continuam tecnicamente em aberto; a opção A está rejeitada.

| Opção | Situação |
|---|---|
| A. Servidor ALVR para vídeo; CamTrackVR só controles/trackers | **Rejeitada em 2026-11-29**: quebra no sistema atual e contraria o escopo. |
| B. Portar somente a captura ALVR ao driver, mantendo RTP/H.264 e o app | Em aberto, mas acoplada a código ALVR; risco alto de fork. |
| C. PipeWire/screencopy da janela SteamVR para validar o restante | Em aberto apenas como diagnóstico; não é caminho final de VR. |

## Próximo passo

1. Configurar Xorg para usar NVIDIA como GPU primária (`/etc/X11/xorg.conf.d/99-nvidia-primary.conf`).
2. Reiniciar X e validar que o compositor sobe.
3. Só depois reavaliar o probe `IVRVirtualDisplay`.
