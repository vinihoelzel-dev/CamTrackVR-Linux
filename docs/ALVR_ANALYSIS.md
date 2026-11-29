# Análise do ALVR como referência para o vídeo Linux

> **Documento histórico.** Análise feita antes da decisão de 2026-11-29. O ALVR
> foi **rejeitado** por quebrar no sistema atual; ver `docs/VIDEO_DECISION.md`.
> Nada aqui deve ser lido como recomendação de adotar o ALVR.

## Escopo e estado local

Leitura somente do clone `../ALVR-ref`; nenhum código foi copiado e nenhum registro do SteamVR foi alterado. O clone está no commit `66ffca3685ebbd614c261a75bd834230e0160cb4` (`experiments-1374-g66ffca36`), com licença MIT em `../ALVR-ref/LICENSE:1-14`. A equivalência entre clone e instalação local v20.14.1 é **NÃO VERIFICADO**.

| Item | Evidência observada |
|---|---|
| GPU/driver | `nvidia-smi`: GeForce GTX 750 Ti 2 GB, driver 550.163.01; `glxinfo -B`: Intel HD Graphics 2500/Mesa 26.2.7 é o renderer OpenGL da sessão. |
| Sessão gráfica | X11, `DISPLAY=:0.0`, `WAYLAND_DISPLAY` vazio. |
| SteamVR | Logs identificam SteamVR 2.18.4. Logs do compositor registram `Failed to create direct mode surface` e `VRInitError_Compositor_CannotDRMLeaseDisplay`. |
| Instalação ALVR | v20.14.1 instalado; `vrcompositor` é symlink para `libexec/alvr/vrcompositor-wrapper`, e existe `vrcompositor.real`. |
| Execução ALVR | Não havia processo `alvr_dashboard`/`alvr_server` no inventário. Como o ALVR costuma ser iniciado nesta máquina é **NÃO VERIFICADO**. |
| Layer ativa | `VK_LAYER_ALVR_capture` aparece disponível nos logs; ativação efetiva não foi comprovada. |

Comandos de inventário: `nvidia-smi`, `glxinfo -B`, `printenv XDG_SESSION_TYPE DISPLAY WAYLAND_DISPLAY`, `loginctl show-session`, leitura dos logs `vrserver.txt`/`vrcompositor.txt`, `ps`, `vrpathreg show` e inspeção dos caminhos instalados. O symlink prova configuração instalada, não sucesso do compositor.

## 1. Interface OpenVR usada

No Linux, o ALVR não implementa `IVRDriverDirectModeComponent` nem captura handle de `IVRVirtualDisplay`. `HMD.cpp:158-175` sempre entrega `IVRDisplayComponent`, enquanto o componente direct mode só é retornado sob `#ifdef _WIN32` (`../ALVR-ref/alvr/server_openvr/cpp/alvr_server/HMD.cpp:158-175`). O README da layer diz que ela cria display WSI porque o SteamVR Linux não aceita dispositivos de saída baseados em software (`../ALVR-ref/alvr/vulkan_layer/README.md:5-10`).

## 2. Contorno Linux para DRM lease

O mecanismo principal é uma Vulkan WSI layer, não patch do `vrcompositor` nem `IVRVirtualDisplay`. Ela acrescenta display virtual às funções Vulkan de `VK_KHR_display`, cria surface headless e intercepta swapchain/present. O README avisa que há dependências/hacks específicos do SteamVR. Um wrapper injeta a layer e executa o binário original renomeado como `vrcompositor.real` (`alvr/vrcompositor_wrapper/src/main.rs:1-45`). O launcher Linux prepara wrapper e symlink (`alvr/dashboard/src/steamvr_launcher/linux_steamvr.rs:20-55`).

Um shim separado, `alvr_drm_lease_shim.so`, é pré-carregado apenas quando `WAYLAND_DISPLAY` existe; o wrapper também define `ALVR_SESSION_JSON` (`vrcompositor_wrapper/src/main.rs:27-41`). Portanto, na sessão X11 observada esse shim Wayland não é selecionado: o caminho esperado é a layer Vulkan. Os logs locais ainda mostram erro DRM lease. Se a layer foi realmente carregada no compositor e se o clone representa a instalação são **NÃO VERIFICADO**. Não há evidência de patch no binário do compositor. A instalação pelo launcher prepara wrapper, layer, manifest e shim; configuração manual equivalente não foi testada.

## 3. Acesso às imagens e sincronização

O compositor escreve numa swapchain criada pela WSI layer. Cada VkImage recebe memória exportável `VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_FD_BIT`; a layer exporta FDs das imagens e semáforos timeline e os envia ao servidor por Unix socket com `SCM_RIGHTS` (`alvr/vulkan_layer/wsi/headless/swapchain.cpp:68-80,98-112,146-195,200-245`). O protocolo de apresentação informa índice da imagem, número do frame, valor do semáforo e pose (`server_openvr/cpp/platform/linux/protocol.h:11-24`). O servidor confere UUID do dispositivo Vulkan e importa recursos; para AMD/Intel seleciona DMA-BUF e importa com modificador DRM, stride e offset (`server_openvr/cpp/platform/linux/FrameRender.cpp:10-43`, `server_openvr/cpp/platform/linux/Renderer.cpp:482-548`). Há importação do semáforo e espera pelo valor timeline antes de renderizar (`Renderer.cpp:190+`, `Renderer.cpp:568-575`; `CEncoder.cpp:224-246`).

Assim, não é uma importação genérica de handle OpenVR. Formato e dimensões vêm do `VkImageCreateInfo` negociado na inicialização; formato concreto do swapchain nesta máquina **NÃO VERIFICADO**.

## 4. Encoder e stream

`EncodePipeline::Create` tenta NVENC em GPU NVIDIA, VAAPI nas demais e usa software como fallback (`server_openvr/cpp/platform/linux/EncodePipeline.cpp:24-65`). Os pacotes codificados carregam NAL, PTS e sinalizador IDR (`:70-85`). A integração Rust configura codec/SPS/PPS e envia vídeo (`server_openvr/src/lib.rs:576-591,626+`). Não é RTP simples: usa protocolo ALVR, streams tipados e transporte negociado; os tipos incluem controle, vídeo, áudio, tracking, haptics e estatísticas (`alvr/packets/src/lib.rs:23-28,241-248`). Os módulos `alvr/sockets/` tratam transporte/sharding/FEC.

A documentação do ALVR recomenda NVIDIA GTX 1000 ou mais nova (`README.md:31-34`); a máquina tem GTX 750 Ti. Que NVENC funcione nesta GPU/driver ou que fallback cumpra latência é **NÃO VERIFICADO**.

## 5. Registro do HMD e coexistência com controles

O provider ALVR possui HMD, controles esquerdo/direito, hand trackers e generic trackers (`server_openvr/cpp/alvr_server/alvr_server.cpp:79-105`). `HMD.cpp` cria dispositivo HMD e opcionalmente proxy tracker (`server_openvr/cpp/alvr_server/HMD.cpp:1-45`). A instalação pode desativar outros drivers por padrão (`wiki/Installation-guide.md:85-87`).

Na opção de usar ALVR para vídeo, ele deve ser o HMD ativo. CamTrackVR teria de deixar de registrar seu HMD e publicar apenas controles/trackers, ou haverá conflito de HMDs. Também será preciso encaminhar a pose do telefone pelo caminho de tracking aceito pelo cliente ALVR. Isso é implicação arquitetural, não implementada nem testada. Nenhum registro foi alterado nesta análise.

## 6. Módulos potencialmente reaproveitáveis

- A WSI layer Linux é o componente mais ligado à captura, mas declara hacks e dependências de SteamVR; não é capturador independente.
- `Renderer`, `FrameRender`, `CEncoder` e pipelines FFmpeg são reutilizáveis em tese, porém acoplados a Vulkan context, FFI/settings ALVR e protocolo Unix de FDs.
- `client_core` concentra conexão e decode sem exigir código XR; expõe C ABI (`client_core/README.md:1-3`, `client_core/src/c_api.rs`). Pode servir como biblioteca JNI, integração não testada.
- Wrapper, layout de instalação, JSON de sessão e launcher são acoplados ao ciclo de instalação/dashboard ALVR.

Não foi copiado código; nenhum aviso de licença adicional foi necessário.

## 7. Cliente Android customizado

O protocolo aceita cliente próprio, mas não é endpoint H.264/RTP intercambiável. É necessário parear e negociar versão/capacidades, estabelecer streams, receber configuração de codec/SPS/PPS, reconstituir pacotes, decodificar e apresentar frames com metadados estéreo/projeção, enviar tracking/keepalive e tratar pedido de IDR e estatísticas. Audio e haptics podem ser opcionais conforme escopo. Usar `client_core` por JNI evita reimplementar parte da conexão, mas exige ponte nativa e renderer Android próprio. Integração customizada **NÃO VERIFICADO**.

## Comandos e resultado

Leitura: `git -C ../ALVR-ref rev-parse HEAD`, `git -C ../ALVR-ref status --short`, `rg`/`nl -ba` nos caminhos citados e comandos de inventário acima. Não houve build, alteração de código de produção nem teste de streaming. Referências são relativas ao clone no commit indicado.
