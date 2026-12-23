# CamTrackVR (Linux)

CamTrackVR reúne duas frentes no mesmo repositório:

1. **Rastreamento corporal por webcam** com saída OSC para o VRChat.
2. **HMD com smartphone Android**: o celular, num headset tipo cardboard
   (Shinecon G06), funciona como tela estéreo e fonte de orientação para VR no PC.

O caminho principal atual é **Monado** (runtime OpenXR aberto) com o fork
[monado-phone](https://github.com/ttomf/monado-phone) e patches do CamTrackVR.
O caminho antigo pelo SteamVR está congelado.

Plataforma: **somente Linux** (a build para Windows é planejada, não existe).
Jogos testados: **apenas VRChat**, via xrizer + Monado.

## Requisitos

| | Recomendado (testado) | Mínimo (estimativa, não testado) |
|---|---|---|
| CPU | Intel Core i5-3570 (4 núcleos) | 4 núcleos a ~3 GHz |
| RAM | 12 GB | 8 GB |
| GPU | NVIDIA GTX 750 Ti, 2 GB | GPU com Vulkan 1.1 e 2 GB |
| Sistema | Linux x86_64 (referência: openSUSE Tumbleweed, X11) | Linux com Vulkan, GStreamer e Python 3.11+ |
| Rede | PC no cabo + celular no Wi-Fi | mesma sub-rede |
| Celular | Redmi Note 8, Android 10+ | Android 10 (API 29), giroscópio, Camera2 |
| Headset | Shinecon G06 | suporte cardboard com abertura para câmera |

## Início rápido

```sh
./install_deps.sh        # pacotes do sistema, confere o Android SDK e cria o .venv
./apply_patch.sh         # clona o fork e aplica os patches
./compile.sh             # Monado + APK -> bin/
adb install -r bin/MonadoPhone-camtrackvr.apk
./start.sh               # menu (ou ./start.sh default para o fluxo completo)
```

Ordem de uma sessão: abra o app no celular → `./start.sh` → abra o VRChat →
coloque o celular no headset. O `monado-service` só descobre o celular ao
iniciar; se o app não estava aberto, use `./start.sh restart-monado`.

Firewall (5500–5505 UDP, 5501 TCP e 5507 UDP para braços) e IP do PC no app
são necessários. Detalhes em [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

## O que funciona hoje

- HMD 3DOF via Monado, com vídeo H.264 por RTP/Wi-Fi e correção de lente no app.
- Mãos no PC (JPEG do celular → MediaPipe → `XR_EXT_hand_tracking`), validadas no
  `hello_xr` e no VRChat.
- Body tracking por webcam com OSC para o VRChat (validado só no desktop).
- Interface Qt com prévia, calibração, diagnóstico e configurações.
- xrizer v0.6 isolado para jogos OpenVR sobre Monado.

## O que ainda não funciona ou não foi validado

- 6DOF real: a cabeça é 3DOF; só existe o caminho ARCore, não validado.
- Mãos no celular com a mesma qualidade do PC (modo experimental).
- Body tracking junto com HMD/mãos em VR, sessão longa (≥ 30 min) e térmica.
- Build para Windows e jogos além do VRChat.
- O caminho SteamVR/OpenVR legado nesta GPU.

## Documentação

Toda a documentação de engenharia está em `docs/`:

| Documento | Conteúdo |
|---|---|
| [docs/STATE.md](docs/STATE.md) | **Estado atual**, componentes, testes, problemas, tarefas |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Arquitetura, fluxos, protocolos e formatos |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | Ambiente, build, execução, configuração e troubleshooting |
| [docs/ROADMAP.md](docs/ROADMAP.md) | Tarefas CT-01…CT-26, prioridades e dependências |
| [docs/REFERENCE.md](docs/REFERENCE.md) | Medições, decisões históricas, calibração e incertezas |
| [AGENT.md](AGENT.md) | Regras operacionais para agentes de IA |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Contribuição, testes e build do driver |
| [CHANGELOG.md](CHANGELOG.md) | Histórico de mudanças |
| [NOTICE.md](NOTICE.md) | Licenças e origem de código de terceiros |

## Menu interativo

```sh
./start.sh                 # menu
./start.sh default         # fluxo completo
./start.sh headless        # sem a interface Qt
./start.sh status          # serviços, celular e mãos
./start.sh logs monado
./start.sh -h              # todos os comandos
```

## Licença

O código próprio está sob MIT (`LICENSE`). Dependências e código derivado têm
avisos próprios em [NOTICE.md](NOTICE.md).
