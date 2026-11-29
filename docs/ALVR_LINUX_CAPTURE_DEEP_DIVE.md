# ALVR Linux capture: wrapper, DRM lease shim e Vulkan layer

> **Documento histórico.** Análise feita antes da decisão de 2026-11-29. O ALVR
> foi **rejeitado** por quebrar no sistema atual; ver `docs/VIDEO_DECISION.md`.
> O texto serve como registro técnico, não como recomendação.

**Fonte:** clone `../ALVR-ref`, commit `66ffca3685ebbd614c261a75bd834230e0160cb4` (`experiments-1374-g66ffca36`). `../ALVR-ref/LICENSE:1-14` licencia o projeto sob MIT (copyright polygraphene 2018–2019 e alvr-org 2020–2024). A instalação da máquina é v20.14.1; correspondência exata com este commit **NÃO VERIFICADO**.

## 1. Instalação e invocação pelo SteamVR

`maybe_wrap_vrcompositor_launcher()` encontra `SteamVR/bin/linux64/vrcompositor`, move o executável original a `vrcompositor.real` (ou remove um symlink anterior) e cria um symlink `vrcompositor` para o wrapper (`alvr/dashboard/src/steamvr_launcher/linux_steamvr.rs:20-55`). O wrapper descobre o caminho do manifest a partir do caminho do próprio symlink e define `VK_LAYER_PATH`; para Vulkan anterior a 1.3.234 define `VK_INSTANCE_LAYERS=VK_LAYER_ALVR_capture`, e para loader novo define `VK_LOADER_LAYERS_ENABLE=VK_LAYER_ALVR_capture,VK_LAYER_MESA_device_select` e `VK_LOADER_LAYERS_DISABLE=*`. Também desabilita Fossilize, MangoHud, vkBasalt e OBS capture. Por fim, faz `execvp(argv0 + ".real", ...)` (`alvr/vrcompositor_wrapper/src/main.rs:3-25,44-45`).

O wrapper **só** define `LD_PRELOAD` com `alvr_drm_lease_shim.so` e `ALVR_SESSION_JSON` quando `WAYLAND_DISPLAY` está definido (`main.rs:27-41`). O manifest `alvr/vulkan_layer/layer/alvr_x86_64.json:1-40` nomeia `VK_LAYER_ALVR_capture`, aponta para `libalvr_vulkan_layer.so` relativo ao manifest e anuncia extensões de display/headless/surface. Na máquina há symlink instalado para o wrapper, layer e manifest instalados; isso não prova por si que layer foi carregada/ativa.

## 2. O que o DRM lease shim intercepta

O shim está em `alvr/vrcompositor_wrapper/drm-lease-shim.cpp` (não em diretório separado `drm-lease-shim/`). Os símbolos/funções interceptados são:

- `SDL_LoadFunction` (`:185-203`) detecta pedidos de `wl_proxy_add_listener` e `wl_proxy_marshal_flags`, substituindo-os por hooks.
- `wl_proxy_add_listener` (`:84-133`) responde ao `wl_registry` anunciando um global falso `wp_drm_lease_device_v1`, e invoca callbacks sintéticos de device, connector e lease. Connector recebe nome/descrição artificiais e o connector ID obtido por libdrm; callback de lease recebe o DRM FD aberto pelo shim.
- `wl_proxy_marshal_flags` (`:135-183`) fabrica o bind do dispositivo, `create_lease_request`, `request_connector` e `submit`, retornando objetos fake. Portanto a conversa do protocolo Wayland DRM lease é simulada, não é um lease Wayland concedido pelo compositor.
- `drmModeGetConnector` (`:205-225`) chama a função real e, se obteve connector, altera o resultado para um modo cuja largura é `eye_resolution_width * 2` e altura é `eye_resolution_height`, lidas de `ALVR_SESSION_JSON` (`:212-224`). `open_drm_fd()` enumera `/dev/dri/card*`, abre o primeiro cartão com `O_RDONLY`, usa `drmModeGetResources` e escolhe o primeiro connector (`:66-82`).

Ao construtor da biblioteca, o shim registra que foi carregado e remove `LD_PRELOAD` do ambiente para evitar herdá-lo por processos filhos (`:228-233`).

**Interpretação:** isto tenta satisfazer o caminho de inicialização Wayland que procura dispositivo/connector/lease e um modo de exibição compatível. A layer Vulkan fornece depois display/surface virtual e captura. O shim não “força modo janela” por uma variável SDL/X11 que o código mostre; ele falsifica o protocolo de lease Wayland e modo retornado por libdrm. A explicação causal exata para eliminar `CannotDRMLeaseDisplay` é inferida do shim e do propósito da layer, não comprovada num runtime desta máquina (**NÃO VERIFICADO**). Na sessão local X11, `WAYLAND_DISPLAY` está vazio; portanto o próprio wrapper não ativa esse shim. O erro visto nos logs X11 não demonstra que o shim falhou: ele não foi solicitado nesse caminho.

## 3. Captura em `vkQueuePresentKHR`, formato, memória e pose

O manifest registra layer global `VK_LAYER_ALVR_capture`. A layer intercepta `vkCreateSwapchainKHR`, `vkGetSwapchainImagesKHR`, acquire e `vkQueuePresentKHR` (`alvr/vulkan_layer/layer/layer.cpp:369-382`; `layer/swapchain_api.cpp:42-71,87-117,120-150`). Para swapchain pertencente à surface ALVR, o `QueuePresent` chama `sc->queue_present(...)`; para swapchain alheia, encaminha a chamada ao driver Vulkan (`swapchain_api.cpp:127-150`). O WSI virtual apresenta display ALVR e cria surface headless (`layer/device_api.cpp:20-36,113-124`).

As imagens são VkImages normais da swapchain WSI. `swapchain_base.cpp:194` deriva `image_format` do `VkSwapchainCreateInfoKHR::imageFormat`; `headless/swapchain.cpp:68-112` cria as imagens com esse formato/extent e memória exportável como `VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_FD_BIT`. A layer oferece formatos suportados, inclusive `VK_FORMAT_B8G8R8A8_UNORM` e `VK_FORMAT_R8G8B8A8_UNORM` (`headless/surface_properties.cpp:96-131`), mas o formato efetivamente escolhido pelo compositor é herdado da criação da swapchain e não pode ser fixado universalmente a partir desse código. O `init_packet` transmite `VkImageCreateInfo`, UUID Vulkan e índice de memória (`server_openvr/cpp/platform/linux/protocol.h:18-23`).

O handle das imagens no IPC é **OPAQUE_FD**, não DMA-BUF: o código cria/exporta FDs de memória (`headless/swapchain.cpp:98-112,146-161`) e três semáforos timeline exportáveis por OPAQUE_FD (`:163-195`), transmitindo os seis FDs com `SCM_RIGHTS` (`:200-244`). No servidor, `Renderer::AddImage` importa imagem e semáforo com os mesmos tipos (`server_openvr/cpp/platform/linux/Renderer.cpp:193-242`). DMA-BUF aparece no caminho separado de exportação de imagens **de saída** para encoder/VAAPI, com formato DRM, modificador, offsets e strides (`Renderer.cpp:482-548`); não confundir isso com o handle recebido da swapchain. O servidor suporta seleção de handle de saída conforme GPU/encoder (`Renderer.cpp:350-368`).

A layer escreve no IPC um pacote com índice de imagem, contador de frame, valor do semáforo timeline e matriz pose (`headless/swapchain.cpp:302-315`; protocolo `protocol.h:11-16`). `CEncoder` procura a pose correspondente em `PoseHistory::GetBestPoseMatch`, ignora frame sem correspondência e passa timestamp da pose a `render.Render` (`CEncoder.cpp:224-253`). O matching compara somente os nove elementos de rotação 3×3 da matriz, selecionando menor distância quadrática; posição não participa (`PoseHistory.cpp:42-69`). Logo, chamar isso de “timestamp match” é impreciso: é nearest match angular à pose renderizada/presentada. Semáforo timeline sincroniza disponibilidade da imagem (`Renderer.cpp:672-689`).

O ALVR não implementa async reprojection nesta layer de captura. O driver configura opções SteamVR Linux para Vulkan async compute e habilitação/desabilitação da reprojeção assíncrona conforme settings (`server_openvr/cpp/alvr_server/HMD.cpp:91-104`). Isso significa que reprojeção, se habilitada e efetivamente suportada/configurada pelo compositor, ocorre antes do present interceptado; o ALVR associa o frame apresentado a uma pose histórica para timestamp e encaminhamento/relato. O comentário no código diz que a reprojeção Linux é desabilitada por padrão? **NÃO VERIFICADO** — o código apenas define o bool como `!m_enableLinuxAsyncReprojection`; o valor do setting determina. Se reprojeção ocorre e como o compositor mantém a pose de reprojeção na swapchain não foi validado na máquina.

## 4. GPU híbrida, PRIME e Steam Linux Runtime

O launcher detecta iGPU + NVIDIA. Para essa combinação, recomenda launch options tanto para SteamVR (`vrmonitor.sh`) quanto para **cada jogo**: `__GLX_VENDOR_LIBRARY_NAME=nvidia __NV_PRIME_RENDER_OFFLOAD=1` mais `VK_DRIVER_FILES=/usr/share/vulkan/icd.d/nvidia_icd.json` (ou `.x86_64.json`); fallback de código é `__VK_LAYER_NV_optimus=NVIDIA_only` (`linux_steamvr.rs:177-198`). Para outro dGPU Intel/AMD recomenda `DRI_PRIME=1` (`:199-202`). Essas variáveis têm de alcançar os processos que criam contextos gráficos: deixar a tela física na iGPU não equivale a executar compositor/jogo na NVIDIA.

O Steam Linux Runtime encapsula pelo menos o lançamento do `vrstartup.sh` via `steamrt64/steam-launch-wrapper`, reaper e `SteamLinuxRuntime_sniper/_v2-entry-point`. Logs locais `~/.local/share/Steam/logs/console-linux.txt` em 2026-11-28 mostram SteamVR invocado com `__NV_PRIME_RENDER_OFFLOAD=1 __GLX_VENDOR_LIBRARY_NAME=nvidia` antes do wrapper runtime (linhas de log 3536–3547 e 3840–3851, números dependem de rotação). Isso prova que as opções foram passadas no lançamento registrado, não que o processo dentro do container escolheu a NVIDIA nem que o jogo herdou as mesmas opções. Para jogos, só o launcher do ALVR documenta/recomenda pôr as variáveis em launch options de todos eles; configuração efetiva dos jogos locais **NÃO VERIFICADO**. Os logs de 27-11 mostram também execução anterior de SteamVR sem essas variáveis. Qualquer filtro/propagação de env pelo Steam Linux Runtime e GPU Vulkan selecionada dentro dele **NÃO VERIFICADO**.

Estado observado em 2026-11-28: sessão X11, `DISPLAY=:0.0`, `WAYLAND_DISPLAY` vazio; `nvidia-smi` reporta GTX 750 Ti 2 GB, driver 550.163.01 e CUDA 12.4, com apenas Xorg usando 2 MiB naquele instante; `nvcc` não está instalado. `glxinfo -B` reportou Intel HD Graphics 2500/Mesa como renderer OpenGL da sessão. A máquina não tem compositor ALVR/SteamVR ativo no momento da inspeção. Os logs `vrcompositor.txt` registram repetidamente `VRInitError_Compositor_CannotDRMLeaseDisplay`; layer é listada como disponível, mas isso não comprova ativação.

## 5. Independência e licença

| Módulo | Independência do protocolo ALVR | Reuso potencial e ressalvas |
|---|---|---|
| Wrapper | Alta em relação ao protocolo de vídeo; não trata pacotes ALVR. | Ideia de symlink/env injection é reutilizável, mas caminhos, layout, nomes da layer e chamada `.real` são acoplados ao instalador ALVR/SteamVR. A operação substitui o symlink do compositor do SteamVR e requer integração cuidadosa com update/restore. |
| DRM lease shim | Alta em relação ao protocolo de vídeo. | Específico de Wayland/SDL/libdrm e protocolo `wp_drm_lease`; inclui escolhas frágeis (primeiro `/dev/dri/card*`, primeiro connector, modo sintético) e depende do JSON de sessão ALVR. Não tem efeito no X11 com este wrapper. |
| Vulkan WSI layer | Captura/IPC é separável do transporte de rede, mas não independente de ALVR em runtime. | Virtual display/swapchain/export de imagem não depende do protocolo de streaming remoto em si, mas comunica por socket privado `/alvr-ipc`, usa structs C++/Vk ABI e depende de configuração/HMD/pose ALVR. README assume hacks de SteamVR (`alvr/vulkan_layer/README.md:5-10`). Para outro consumidor, trocar IPC/configuração/pose e validar ABI é trabalho real. |

MIT permite reutilização/modificação/distribuição desde que preservado aviso de copyright e licença (`../ALVR-ref/LICENSE:1-14`). Antes de copiar arquivos, manter os cabeçalhos originais e registrar arquivo/commit/licença em `docs/THIRD_PARTY.md`; verificar também licenças de dependências/trechos incorporados. Esta análise não copiou código. Módulos serem MIT não elimina dependências técnicas do SteamVR, Wayland, SDL, libdrm e Vulkan.

## Comandos e reprodutibilidade local

Executados: `git -C ../ALVR-ref rev-parse HEAD`; `rg -n`/`nl -ba` nos arquivos acima; `nvidia-smi`; `nvidia-smi --query-gpu=name,driver_version --format=csv,noheader`; `nvcc --version`; leitura de variáveis do ambiente; consulta aos logs `console-linux.txt`, `vrserver.txt`, `vrcompositor.txt`; `ps -eww`; `readlink -f` no compositor instalado. `nvcc` retornou `command not found`; a versão CUDA mostrada pelo `nvidia-smi` é capacidade/runtime reportada pelo driver e não prova toolkit instalado.

Não foi iniciado SteamVR/ALVR nem jogo nesta análise. Não houve teste de imagem, frame ou seleção de GPU em container. Todos esses itens são **NÃO VERIFICADO**.
