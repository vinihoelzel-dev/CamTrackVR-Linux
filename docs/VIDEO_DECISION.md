# Decisão de arquitetura para devolver vídeo ao telefone

## Evidência que condiciona a escolha

O ALVR do clone `../ALVR-ref` contorna a saída de software no Linux com Vulkan WSI, captura swapchain por exportação de recursos/FDs e sincronização por semáforo timeline (`docs/ALVR_ANALYSIS.md`, §§1–3). Ele não usa `IVRDriverDirectModeComponent` no Linux. A instalação local tem o wrapper ALVR ligado por symlink, mas os logs SteamVR ainda mostram `VRInitError_Compositor_CannotDRMLeaseDisplay`; layer efetivamente carregada e execução de um jogo através dela são **NÃO VERIFICADO**. A GPU é GTX 750 Ti, abaixo da recomendação documentada pelo ALVR; encoder e latência locais **NÃO VERIFICADO**.

## Comparação

| Opção | Prós | Contras / riscos | Esforço estimado |
|---|---|---|---|
| **A. ALVR server para vídeo; CamTrackVR só controles/trackers; app Android adapta cliente ALVR** | Reutiliza o caminho Linux de display/captura, importação, sincronização, encoder e protocolo. `client_core` oferece C ABI para reduzir reimplementação de rede/decode. Evita criar protocolo de streaming paralelo. | App atual terá de implementar protocolo ALVR ou integrar `client_core` via JNI e renderer próprio. ALVR passa a ser o HMD ativo; CamTrackVR precisa parar de registrar HMD e publicar apenas controles/trackers, e a pose do telefone precisa chegar ao cliente ALVR. Compatibilidade da instalação local e desempenho da GTX 750 Ti não comprovados. | **2–4 semanas**, estimativa de engenharia **NÃO VERIFICADO**. |
| **B. Portar somente captura ALVR ao driver; manter RTP/H.264 e app atuais** | Mantém o contrato atual do app e transporte RTP; menor mudança no lado Android e preserva caminho de teste. | “Só captura” ainda exige WSI virtual, swapchain, export/import de memória e sincronização Vulkan, IPC, compatibilidade SteamVR e cuidado com licença MIT/avisos. O mecanismo ALVR tem hacks acoplados ao SteamVR. O erro local de compositor permanece sem diagnóstico resolvido. Maior risco de manter um fork de captura. | **2–4 semanas**, estimativa de engenharia **NÃO VERIFICADO**. |
| **C. PipeWire/screencopy da janela SteamVR para validar o restante** | Menor protótipo; pode validar encoder/transporte/decoder e renderização Android sem compartilhar textura OpenVR. Não precisa modificar driver ou registro. | Captura janela/mirror do desktop, não garante imagem final do compositor/HMD nem sincronização correta; não fecha pipeline de VR. Compositor atualmente falhando, então pode não haver cena válida para capturar. | **1–3 dias**, estimativa de engenharia **NÃO VERIFICADO**. |

## Recomendação

Recomendo **A**, condicionada a um protótipo de validação do compositor antes de integrar o app. É a opção que evita manter uma segunda implementação de captura Vulkan Linux e reaproveita também transporte e cliente, reduzindo o risco de diferenças de protocolo. O custo principal migra para a ponte Android/JNI e para separar o HMD ALVR dos controles/tracking CamTrackVR.

A evidência atual não prova que ALVR funcione nesta sessão: o log de DRM lease e a diferença entre clone e instalação impedem essa conclusão. A opção A só deve avançar para integração depois de provar visualmente um frame real do compositor neste PC. Se isso falhar, C pode servir para isolar decoder/transporte, mas não deve ser tratado como validação VR.

## Próximo passo e limite

Etapa 3 ainda não foi iniciada. A recomendação é A; aguardo aprovação explícita de A, B ou C antes de criar protótipo ou alterar qualquer componente. Nenhum código ALVR foi copiado, nenhum registro SteamVR foi modificado e OSC/3DOF não foram alterados.
