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

O binário original continua presente em
`SteamVR/bin/linux64/vrcompositor.real` (e `vrcompositor-launcher.sh`). A
restauração do compositor original e a remoção do `alvr_server` do registro
**não foram executadas**: exigem confirmação explícita do usuário, conforme a
regra 8 do `AGENT.md`. Enquanto isso, o compositor falha com
`VRInitError_Compositor_CannotDRMLeaseDisplay`.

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

1. Obter confirmação do usuário para restaurar o `vrcompositor` original e
   remover `alvr_server` do registro.
2. Diagnosticar o `CannotDRMLeaseDisplay` sem ALVR. A sessão X11 roda na Intel HD
   Graphics 2500 (Mesa), embora exista uma GTX 750 Ti; o compositor tenta
   direct mode no RandR output `0x42` e falha. Testar o SteamVR com offload
   explícito para a NVIDIA (`AGENT.md`, Correção 3).
3. Só depois reavaliar o probe `IVRVirtualDisplay`.
