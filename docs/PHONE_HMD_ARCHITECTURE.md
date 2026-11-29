# Arquitetura proposta: smartphone como HMD SteamVR

> **Documento histórico e parcialmente desatualizado.** Escrito na etapa de
> auditoria; descreve a arquitetura planejada e o estado de então. O estado
> verificado atual está em `AGENT.md` §4. Divergências conhecidas:
>
> - "não há aplicação Android" e "Câmera/estéreo não implementados" já não
>   valem: existem app Kotlin, envio H.264/RTP, receptor estéreo e renderização
>   lado a lado em `android_hmd/`.
> - O ALVR foi rejeitado em 2026-11-29 por quebrar no sistema atual; ver
>   `docs/VIDEO_DECISION.md`.
> - O caminho `IVRVirtualDisplay` continua bloqueado no compositor Linux; ver
>   `docs/VIDEO_PIPELINE_STAGE1_BLOCKER.md`.
>
> Use este documento como referência de desenho, não como estado atual.

## Resumo da auditoria

O CamTrackVR atual é um aplicativo Python/Qt de tracking corporal por webcam
com saída VRChat OSC. O driver OpenVR experimental registra um HMD de teste
3DOF e dois controles virtuais. Há agora um primeiro módulo Android em
`android_hmd/` que lê sensores e envia CTHP v1; sua compilação debug passou e
gerou o APK, que foi instalado e testado em um Redmi Note 8. A recentralização
produziu pose neutra. Com o telefone em landscape no Shinecon G06, o teste
confirmou yaw no eixo Y do OpenVR (componente Y do quaternion de cerca de
+0,64 a -0,64, com X/Z próximos de zero). A parte final ficou imprecisa porque
foi necessário retirar o headset. O envio por Wi-Fi continuou sem USB/ADB.
Pitch foi então testado e variou principalmente X no quaternion (cerca de
-0,36 a +0,27), com Y/Z pequenos no início; o final também ficou impreciso ao
retirar o headset. O teste de roll variou principalmente Z no quaternion (cerca
de -0,02 a +0,34), com X/Y pequenos. Yaw, pitch e roll foram testados montados
no G06.
Captura Camera2 e prévia local já funcionam, mas ainda não há transmissão de
vídeo POV ao PC, tracking de mãos/dedos, trackers corporais OpenVR nem
apresentação estéreo ao telefone.

A base de sockets/build do driver foi portada para Linux e compilou como uma
shared library contra os headers OpenVR fixados pelo CMake. O HMD usa
`IVRDisplayComponent` com geometria provisória para o primeiro teste de pose;
isso não é o caminho de produto para streaming sem fio. O fluxo final de vídeo
precisa do `IVRVirtualDisplay`, conforme a documentação da Valve.

Na sessão, o kernel reportou Manjaro Linux (base Arch), enquanto o alvo escrito
é CachyOS. O SteamVR está instalado em
`/home/vinny/.local/share/Steam/steamapps/common/SteamVR`, com `vrserver` em
execução. O driver CamTrackVR foi instalado em
`/home/vinny/.local/share/camtrackvr/steamvr-driver` e registrado no runtime.
O registro atual de um driver externo `alvr_server` foi deixado intacto e não
foi usado; o SteamVR o bloqueou por modo de segurança. Após reiniciar o
runtime, o CamTrackVR carregou, tornou-se o HMD ativo e os logs mostraram o
quaternion do simulador mudando continuamente.

## Arquitetura atual

| Área | Implementação existente | Limite para o HMD |
|---|---|---|
| Aplicativo | Python 3.11, PySide6; `camtrackvr/app.py`, `camtrackvr/ui/` | Executa a interface e coordena o pipeline, mas não há aplicação Android. |
| Webcam | OpenCV, `camtrackvr/core/camera.py`; backend configurável e captura com slot do frame mais recente | É uma fonte de câmera local no PC, não um receptor de câmera Android. |
| Corpo | MediaPipe Pose em `pose_estimator.py`, geometria em `landmark_processor.py`, `engine.py` e `tracker_generator.py` | Gera hip/pés e, opcionalmente, peito/cotovelos. Não calcula mãos/dedos nem posição espacial absoluta da cabeça. |
| OSC | `camtrackvr/osc/`, UDP para VRChat em `127.0.0.1:9000` | Protocolo de trackers do VRChat, não substitui dispositivos OpenVR. |
| Driver/rede | `steamvr_driver/src/driver.cpp` mais relay Python; HMD 3DOF, dois controles; UDP 9002/9003/9004 | HMD usa geometria provisória em `IVRDisplayComponent`; sem `IVRVirtualDisplay`, trackers corporais ou skeletal tracking. |
| Build do driver | CMake com OpenVR fixado a um commit; Windows e Linux; Winsock/POSIX sockets | Build Linux passou; SteamVR carregou o HMD ativo e recebeu poses do simulador e do celular. |
| Android HMD | `android_hmd/`; app Kotlin inicial para SensorManager → UDP 9004 | APK instalado no Redmi Note 8; transporte e recentralização verificados. Yaw no eixo Y, pitch principalmente no X e roll principalmente no Z foram observados montado no G06. Envio por Wi-Fi funciona sem USB/ADB. Câmera/estéreo não implementados. |
| Camera2 Android | `android_hmd/Camera2Preview.kt`; varredura de IDs 0–31, seleção e prévia | No Redmi Note 8, o ID auxiliar 21 abre a ultra-wide (FOV estimado em 96°). `H264RtpStreamer.kt` adiciona codificação AVC por MediaCodec e RTP/UDP 9005; receiver GStreamer adicionado no PC. Ainda falta validar fluxo de rede ao vivo e latência. |

Os handoffs existentes de câmera e OSC são limitados e favorecem o frame mais
recente. Essa ideia deve ser preservada nos novos fluxos, evitando filas de
frames que aumentem atraso.

## Componentes que podem ser preservados

- A captura e o tracking corporal da webcam do PC, sem criar um segundo pipeline
  corporal.
- `landmark_processor`, transformações, calibração e filtros corporais como
  base para relacionar o corpo às novas fontes. A calibração entre câmeras e
  sistemas de coordenadas ainda precisará ser adicionada.
- A interface e infraestrutura de diagnósticos Qt, ampliadas para exibir
  estado/qualidade dos fluxos de cabeça, POV, mãos e estéreo.
- O empacotamento Python e o uso de handoffs limitados para amostras recentes.
- A lógica de inputs existente dos controladores e o protocolo CTV1 em UDP 9002.
- O dispositivo HMD de teste e o protocolo CTHP v1 em UDP 9003 como base para
  validar pose 3DOF; a apresentação sem fio ainda exige `IVRVirtualDisplay`.

## Componentes que precisam ser desenvolvidos

1. App Android modular: emissor SensorManager e enumeração/seleção Camera2 com
   prévia local já existem. Próximo: envio da câmera POV, recepção/decodificação do
   estéreo, renderização OpenGL ES, distorção e configuração óptica.
2. Transporte e protocolo versionado para pose, telemetria, comandos e fluxos
   de vídeo, com timestamp monotônico e sequência.
3. Ingestão de câmera de rede no PC e ferramentas para medir qualidade, jitter,
   frames perdidos e atraso.
4. Rota de pose de cabeça 3DOF do Android até o driver, com conversões de
   quaternion/coordenadas e estado de desconexão.
5. Driver OpenVR compatível com Linux que registre HMD, dois dispositivos de
   mão/controlador e, depois, trackers corporais.
6. Um dispositivo `DisplayRedirect` separado do HMD, implementando
   `IVRVirtualDisplay` para obter o backbuffer estéreo composto pelo SteamVR e
   enviá-lo ao Android. A cópia Linux do exemplo Valve precisa ser estudada antes
   de implementar textura compartilhada e encode.
7. Tracking de mãos/dedos na imagem POV, filtros e calibração entre POV,
   webcam corporal e espaço SteamVR.

## Fluxo Android → PC → SteamVR

```text
Android SensorManager
  └─ pose 3DOF (quaternion + timestamp + sequence) ─┐
                                                    ├─ rede local → serviço PC/driver OpenVR
Android Camera2 (câmera escolhida, incluindo UW)    │                    ├─ pose do HMD
  └─ H.264 POV + metadados ─────────────────────────┘                    ├─ pose/inputs das mãos
                                                                         └─ landmarks/diagnóstico
Webcam externa → pipeline corporal CamTrackVR ───────────────────────────→ trackers corporais
```

O SensorManager fornece orientação 3DOF; isso não é posição absoluta 6DOF. A
primeira versão deverá manter a posição do HMD no ponto de origem calibrado e
declarar claramente essa limitação. O fluxo da webcam continua independente
do fluxo POV e não deve bloquear quando o tracking de mãos ficar lento.

## Fluxo SteamVR → Android e apresentação dos olhos

Não se deve capturar a janela do desktop como caminho final. O OpenVR documenta
duas opções relevantes para dispositivos virtuais:

- `IVRDisplayComponent`: recomendado quando o runtime pode gerenciar o display e
  seu caminho de distorção.
- `IVRVirtualDisplay`: destinado a display virtual cujo driver precisa receber
  o backbuffer final já composto, inclusive para transmissão sem fio. O driver
  deve ser registrado como `TrackedDeviceClass_DisplayRedirect` e declarar
  `redirectsDisplay: true` no manifesto.

Para o Shinecon, a arquitetura terá dois papéis OpenVR distintos. O dispositivo
`TrackedDeviceClass_HMD` fornece tracking, projeção e geometria dos olhos; um
dispositivo `TrackedDeviceClass_DisplayRedirect`, que implementa
`IVRVirtualDisplay`, recebe o backbuffer final composto pelo SteamVR, codifica-o
e transmite ao Android. A documentação exige `redirectsDisplay: true` no
manifesto do driver de display virtual. Portanto, `IVRVirtualDisplay` não deve
ser tratado como se fosse apenas mais um componente do dispositivo HMD.

Isso é diferente de chamar uma função genérica para “capturar duas texturas”.
`IVRDriverDirectModeComponent` entrega texturas antes da composição e é voltado
a um driver que possui seu próprio compositor; não é a primeira escolha para
este projeto. O exemplo oficial `virtual_display` confirma o papel de
`DisplayRedirect` e o acesso ao backbuffer, mas é Windows-only e pressupõe
D3D11/uma segunda GPU com um HMD conectado. Seu mecanismo de textura não pode
ser copiado diretamente para o Linux/GTX 750 Ti. A implementação Linux dos
callbacks, sincronização e encode precisa ser prototipada contra o SteamVR
instalado antes de declarar o caminho funcional.

No Android, os quadros decodificados serão desenhados em duas regiões da tela
(esquerda/direita), com correção óptica configurável. IPD, FOV, resolução,
frequência e parâmetros das lentes devem ser informados ao runtime de forma
coerente com a renderização estéreo.

O app agora inclui um teste local de tela estéreo em `StereoTestActivity.kt`:
duas vistas lado a lado, padrão de grade/alvo, separação ajustável e coeficiente
radial de demonstração. Isso valida apenas a renderização local e o layout para
o Shinecon; não recebe vídeo do SteamVR, e os valores ainda não representam uma
calibração óptica validada do headset.

A etapa seguinte adiciona o canal PC → Android de teste: receptor RTP/H.264 em
UDP 9006, decodificação Android por MediaCodec para `SurfaceTexture`, e
apresentação dos dois olhos side-by-side com os mesmos controles ópticos. Um
sender GStreamer cria duas fontes de teste diferentes e as compõe em H.264. A
saída real do compositor SteamVR ainda não está conectada.

## Comunicação recomendada para prototipagem

Usar canais separados para controle/pose e vídeo:

- **Pose e controle:** datagramas UDP pequenos na LAN, com versão, tipo,
  sequência, timestamp monotônico, quaternion normalizado e flags de validade.
  O receptor rejeita sequência antiga, NaN/Inf e dados vencidos; perda de um
  pacote é corrigida pelo próximo estado. O telefone envia ao relay PC em UDP
  9004; o relay valida CTHP v1 e encaminha para o driver em loopback UDP 9003.
  Isso não usa OSC 9000 nem o canal dos controles existente em 9002. O pacote
  CTHP v1 tem 34 bytes: magic, versão, flags, sequence uint32, timestamp
  monotônico uint64 e quaternion float32 wxyz.
- **Vídeo de câmera POV:** H.264 de baixa latência originado pelo MediaCodec,
  transportado em RTP/UDP com timestamp e número de sequência. No PC, avaliar
  GStreamer para depacketização/decodificação; manter um buffer de jitter
  pequeno e descartar frames vencidos. Se a perda de pacotes na rede real
  produzir artefatos persistentes, comparar com uma alternativa de transporte
  confiável/recuperável em testes de latência antes de fixar a escolha.
- **Vídeo de retorno:** canal RTP/UDP separado do POV, com identificação de
  sessão/olho ou um frame composto lado a lado, timestamps e recuperação por
  keyframe. A escolha entre dois fluxos e side-by-side deve ser medida em vez
  de presumida.
- **Configuração/telemetria:** canal confiável orientado a mensagens (TCP ou
  WebSocket) para descoberta, resolução, bitrate, seleção de câmera, estado e
  reconexão; não carregar vídeo por esse canal.

RTP/H.264 agora está implementado como protótipo Camera2 → MediaCodec → UDP 9005
e receiver GStreamer. A estabilidade, perdas e latência ainda não foram medidas
na rede real, nem o desempenho final no i5-3570/GTX 750 Ti. Não exigir NVENC/NVDEC: detectar o encoder/decoder disponível e manter
um caminho por software. As duas resoluções/FPS/bitrates devem ser ajustáveis
independentemente e cada fila deve ter limite explícito.

## Estratégia de tracking

### Cabeça

- Primeira entrega é 3DOF por sensores do smartphone, usando quaternion e
  timestamp do sensor; nunca rotular isso como 6DOF.
- Conversões Android → coordenadas internas → OpenVR devem ter convenção
  explícita para mão dominante, eixos e unidades; validar por testes simulados
  e movimentos físicos de cada eixo.
- A pose perde validade após timeout de rede; ao reconectar, evitar salto por
  reancoragem calibrada e registrar perda/jitter.

### Mãos

- A câmera frontal/POV do telefone é a entrada; no Redmi Note 8, o Camera2 abriu
  o ID auxiliar 21 com FOV horizontal estimado de 96°. A imagem ainda precisa
  ser analisada dentro do G06.
- Não presumir foco ou nitidez suficiente. Antes de integração SteamVR, registrar
  resolução, FPS, blur, iluminação, landmarks confiáveis e latência com as mãos
  em posições reais de uso.
- Implementar hand landmarker de duas mãos, landmarks de dedos, confiança,
  oclusão, predição curta e estado de perda. Converter para poses relativas ao
  HMD; monocular POV não produz posição métrica precisa sem calibração/hipóteses
  adicionais.
- Avaliar dados de esqueleto do OpenVR (o SDK contém amostra de skeletal input)
  contra controladores com poses 6DOF. A escolha depende da compatibilidade dos
  jogos/bindings; dedos e controladores não são sinônimos na API.

### Corpo e fusão

- A webcam externa permanece responsável pelo pipeline corporal atual. OSC
  atualiza VRChat; para integração SteamVR, o driver precisará publicar
  `TrackedDeviceClass_GenericTracker` ou outro caminho suportado, sem tratar
  OSC como entrada do SteamVR.
- A webcam e o POV têm origens, tempos e campos de visão distintos. Calibrar
  relógios, escala, yaw e posição relativa antes de combinar mão/cabeça/corpo.
- A webcam monocular atual estima profundidade e fixa a translação XZ do hip;
  não oferece FBT 6DOF absoluto. Documentar a qualidade real e preservar a
  independência do tracking corporal.

## Estratégia do driver SteamVR

O build Linux e o HMD de teste já existem. Próximo, validar a pose no
SteamVR/OpenVR do sistema sem conflitar com o HMD ativo. Para produção, manter
separados o dispositivo HMD de pose/projeção e o dispositivo `DisplayRedirect`
que obtém o backbuffer final por `IVRVirtualDisplay`. O exemplo Valve é uma
referência conceitual; é Windows-only, então será necessário desenvolver e
medir o caminho de textura/encode no Linux.

O HMD de produção precisa preencher display/eye transforms, projeção, resolução
recomendada, refresh e timing coerentes. A pose é enviada ao runtime por
`IVRServerDriverHost::TrackedDevicePoseUpdated`. O driver atual pode ser
evoluído para aceitar dados de pose e tracking, mas só depois de resolver
plataforma, sincronização e ciclo de vida dos dispositivos.

No Linux/SteamVR atual, o redirecionamento de display precisa de um protótipo
específico antes de acoplar a tela Android: o exemplo oficial Valve de
`IVRVirtualDisplay` é Windows-only e depende de D3D11/uma segunda GPU. Existe
também um relato aberto de falhas do compositor Linux com essa interface. A
próxima etapa após validar o teste óptico é verificar o callback de frame no
SteamVR Linux instalado e seu transporte; compilar a interface não basta para
considerá-la funcional.

## Riscos e gargalos

1. **Ativação SteamVR:** o build Linux passou, mas seleção do HMD, tracking de
   pose e convivência com a configuração atual do runtime ainda não foram
   verificados ao vivo.
2. **Apresentação sem fio:** callback de display e sincronização do compositor
   exigem timing estrito; backbuffer composto pode não estar acessível pelo
   caminho imaginado sem implementar o componente correto.
3. **Hardware modesto:** CPU Ivy Bridge e 2 GB VRAM limitam tracking simultâneo,
   composição e encode. Medir carga e latência de cauda, não só média.
4. **Ultra-wide borrada:** pode inviabilizar landmarks de dedos mesmo que a
   câmera consiga abrir e enviar frames. A distância/ângulo das mãos dentro do
   headset também pode deixar as mãos fora do quadro.
5. **Monocularidade:** não oferece profundidade métrica direta para mãos ou
   translação do corpo; calibrar/estimar não equivale a tracking 6DOF.
6. **Sincronização:** clocks Android, PC e SteamVR diferentes; timestamps e
   sequência são necessários para atraso, jitter e associação de dados.
7. **Compatibilidade de app:** HMD SteamVR real depende de aplicação, runtime,
   driver e compositor, não apenas do ícone de dispositivo.
8. **Licenças:** CamX é GPL-3.0. Usar como referência é diferente de copiar
   código; qualquer reutilização deve manter avisos e cumprir as condições da
   licença.

## Plano por etapas

0. **Auditoria técnica (este documento):** mapa do código, interfaces, riscos e
   plano. Confirmar hardware e runtime alvo antes de escolher APIs finais.
1. **HMD 3DOF:** o driver carregou no SteamVR como HMD ativo e os logs confirmam
   quaternions variando com o simulador e com o Android em UDP. O APK em
   `android_hmd/` foi instalado no Redmi Note 8; o log confirmou pose neutra ao
   recentralizar. Yaw com o telefone montado no G06 foi confirmado no eixo Y do
   OpenVR, e o envio continuou por Wi-Fi sem USB/ADB. Pitch variou principalmente
   X e roll principalmente Z no quaternion. Próximo: observar deriva de yaw e
   comportamento após suspensão/reconexão do telefone.
   O protocolo/simulador PC estão em
   `camtrackvr/steamvr/head_pose_protocol.py` e
   `camtrackvr/steamvr/head_pose_simulator.py`; o monitor está em
   `camtrackvr/steamvr/head_pose_monitor.py`, e o relay em
   `camtrackvr/steamvr/head_pose_relay.py`. O relay recebe CTHP v1 pela LAN em
   9004 e encaminha para o driver loopback em 9003. O driver Linux compila e
   consome esse protocolo. O app Android SensorManager envia o mesmo protocolo;
   o fluxo real por Wi-Fi até o SteamVR foi confirmado.
   O driver escreve o quaternion recebido no `vrserver.txt` uma vez a cada 100
   pacotes. O gate seguinte é orientação do telefone com eixo e recentralização
   corretos; continua sendo 3DOF, sem alegação 6DOF.
2. **Estéreo:** prototipar `IVRVirtualDisplay` contra a versão instalada do
   SteamVR; obter imagem composta, transportar/decodificar no Android, renderizar
   stereo e validar óptica. Não avançar com screenshot de desktop como solução.
3. **Câmera POV:** enumeração/seleção Camera2, prévia local, emissor H.264/RTP
   Android e receiver GStreamer PC foram implementados. Próximo: testar ao vivo
   em Wi-Fi e medir resolução, foco, FPS, perda e atraso.
4. **Mãos:** medir qualidade dentro do G06; implementar landmarks, poses,
   filtros/oclusão e integração com skeletal input ou controladores virtuais.
5. **Corpo/SteamVR:** reaproveitar webcam e pipeline existentes; publicar
   trackers no driver e calibrar transformações entre as fontes. Manter OSC
   independente.
6. **Otimização:** perfis de qualidade, métricas de latência média/p95/picos,
   uso CPU/GPU, perdas, reconexão e estabilidade prolongada.

## Fontes técnicas

- [OpenVR Driver API Documentation (Valve)](https://github.com/ValveSoftware/openvr/blob/master/docs/Driver_API_Documentation.md)
- [OpenVR virtual display example (Valve)](https://github.com/ValveSoftware/virtual_display)
- [OpenVR samples: skeletal input e drivers (Valve)](https://github.com/ValveSoftware/openvr/tree/master/samples/drivers/drivers)
- [CamX (Camera2 e câmeras auxiliares; GPL-3.0)](https://github.com/uncannyRishabh/camx)
