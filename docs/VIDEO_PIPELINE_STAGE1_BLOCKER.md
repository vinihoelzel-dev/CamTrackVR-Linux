# Etapa 1 — bloqueio de acesso aos pixels no SteamVR/Linux

## Resultado

O probe `IVRVirtualDisplay` compila no Linux, mas a captura dos pixels ainda
está bloqueada. Não existe base suficiente para escolher com segurança uma
importação `VkImage`, GL ou DMA-BUF a partir do handle recebido, nem foi
observado um callback `Present` neste ambiente que permitisse testar um
consumidor. Por isso, esta etapa não entrega PNGs e não deve ser tratada como
pipeline de vídeo funcional.

## Evidências locais

- O SDK OpenVR fixado pelo CMake define `PresentInfo_t::backbufferTextureHandle`
  como `SharedTextureHandle_t`, um `uint64_t`. O struct não inclui tipo do
  recurso, formato, dimensão, layout Vulkan nem sincronização.
- O SDK inclui `IVRIPCResourceManagerClient_003`, com `RefResource`,
  `ReceiveSharedFd`, `GetDmabufFormats` e `ImportDmabuf`. A documentação dessas
  funções cobre recursos IPC e importação de DMA-BUF; não especifica que o
  handle de backbuffer de `Present` seja um DMA-BUF exportável, nem fornece os
  metadados necessários para importar o backbuffer como imagem.
- O log SteamVR local (`~/.local/share/Steam/logs/vrserver.txt`) registra que o
  probe foi ativado em 2026-11-28 05:48:14 e ficou "waiting for compositor
  frames". Não há registro de `Present` ou de handle nesse log. Isso não prova
  que o callback falha: não há cena real registrada nessa sessão. A cena
  sintética executada às 09:49 usou o driver normal, sem o dispositivo
  `DisplayRedirect`. Na inspeção atual há `vrserver` e `vrmonitor`, mas não um
  `vrcompositor` ou aplicação de cena ativos. O driver de produção carregado às
  10:11 não inclui o dispositivo `DisplayRedirect` do probe opcional.
- O build opcional compila com sucesso usando:
  `cmake --build /tmp/camtrackvr-driver-display-probe -j2`.
- Tentei carregar o probe temporário no runtime nesta sessão. A troca de
  registro foi revertida e `vrpathreg show` confirma novamente o caminho
  original de produção. O reinício via cliente Steam não iniciou o runtime;
  `vrstartup.sh` iniciou o `vrserver` com o driver normal, mas o log de
  2026-11-28 11:29:12 registra `timeout - vrcompositor process is not running`.
  A tentativa de abrir a cena sintética disponível (`camtrackvr_scene_probe
  --seconds 3`) terminou com `VR_Init: Shared IPC Compositor Init Failed
  (303)`. O log local `vrcompositor.txt` registra `CHmdWindowSDL: Failed to
  create direct mode surface`, `VR requires direct mode` e
  `VRInitError_Compositor_CannotDRMLeaseDisplay`. Logo, não houve uma sessão
  controlada com probe + cena nem teste de handle. Não removi nem alterei o
  registro externo `alvr_server`.
- A documentação do OpenVR descreve o objetivo do callback e encaminha para o
  exemplo Valve `virtual_display`. Esse exemplo abre o handle como uma textura
  D3D11 compartilhada no Windows, portanto não define o caminho Linux.
- O issue público ValveSoftware/SteamVR-for-Linux #409 relata falhas de
  `IVRVirtualDisplay` no Linux (erros de compositor 303/307). É um relato
  upstream, não prova isolada da causa neste computador.

## Próxima decisão técnica

Antes de implementar um dumper, é necessário produzir um frame com o
`DisplayRedirect` ativo no runtime Linux e confirmar, por documentação ou
experimento isolado, como o recurso é sincronizado e exportado para o processo
do driver. Se o handle continuar opaco ou o callback não funcionar nesse
runtime, a alternativa a avaliar é uma captura suportada da saída do
compositor/desktop (por exemplo PipeWire ou screencopy), mantendo claro que ela
pode não equivaler ao backbuffer final por olho do SteamVR. `IVRDriverDirectModeComponent`
precisa de uma avaliação separada; não é uma substituição automática para o
backbuffer já composto.

O estado de 3DOF, o sender de teste e o renderizador Android não foram
modificados.

## Referências

- [OpenVR Driver API — `IVRVirtualDisplay`](https://github.com/ValveSoftware/openvr/blob/master/docs/Driver_API_Documentation.md#ivrvirtualdisplay)
- [Exemplo Valve `virtual_display` (implementação D3D11)](https://github.com/ValveSoftware/virtual_display)
- [ValveSoftware/SteamVR-for-Linux issue #409](https://github.com/ValveSoftware/SteamVR-for-Linux/issues/409)
