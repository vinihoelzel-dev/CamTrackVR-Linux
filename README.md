# CamTrackVR (Linux)

Tracking corporal por webcam (OSC para o VRChat) e HMD com smartphone Android
(tela estéreo + orientação) via **Monado** + fork
[monado-phone](https://github.com/ttomf/monado-phone) + patches CamTrackVR. O
caminho SteamVR está congelado. **Somente Linux**; jogos testados: **apenas
VRChat** (xrizer + Monado).

## Requisitos

| | Recomendado (testado) | Mínimo (estimativa, não testado) |
|---|---|---|
| CPU | Intel Core i5-3570 (4 núcleos, ~3,4 GHz) ou superior | 4 núcleos a ~3 GHz |
| RAM | 12 GB | 8 GB |
| GPU | NVIDIA GTX 750 Ti 2 GB (Vulkan 1.1) ou superior | GPU Vulkan 1.1, 2 GB |
| Sistema | Linux x86_64 (openSUSE Tumbleweed, X11) | Linux, Vulkan, GStreamer, Python 3.11+ |
| Rede | PC no cabo + celular no Wi-Fi | mesma sub-rede |
| Celular | Redmi Note 8, Android 10+ | Android 10 (API 29), giroscópio, Camera2 |
| Headset | Shinecon G06 | suporte cardboard com abertura para câmera |

> A experiência varia com o hardware do usuário (CPU, GPU, driver, rede e
> celular): máquinas mais fracas têm menos FPS e mais latência; mais fortes
> podem melhorar. Mãos no PC usam ~1 núcleo em CPU; com GPU NVIDIA
> (`--delegate gpu` + Prime) ficam nos 30 fps usando ~1/3 da GPU.

> **Redmi Note 8:** a unidade de referência está **sem a câmera principal**.
> Como o ARCore depende dela, desenvolver/validar 6DOF por ARCore está
> **impossibilitado por agora**; o HMD segue em 3DOF.

## Início rápido

```sh
./install_deps.sh   # sistema, Android SDK e .venv
./apply_patch.sh    # clona o fork e aplica patches
./compile.sh        # Monado + APK -> bin/
adb install -r bin/MonadoPhone-camtrackvr.apk
./start.sh          # menu (ou ./start.sh default)
```

Abra o app no celular → `./start.sh` → abra o VRChat → coloque o celular no
headset. O `monado-service` só descobre o celular ao iniciar; se o app não
estava aberto, use `./start.sh restart-monado`. Firewall: 5500–5505 UDP, 5501
TCP, 5507 UDP. Detalhes em [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

## O que funciona hoje

- HMD 3DOF via Monado, vídeo H.264 por Wi-Fi e correção de lente no app.
- **Mãos no PC** (JPEG do celular → MediaPipe → `XR_EXT_hand_tracking`),
  validado no `hello_xr` e no VRChat.
- Body tracking + OSC (webcam, validado no VRChat desktop); braços por webcam
  (experimental).
- UI Qt (prévia, calibração, diagnóstico), menu `./start.sh` e xrizer v0.6.

## Em desenvolvimento e problemas atuais

- **Em andamento:** CT-06 (ciclo de vida da câmera implementado, aguardando
  revisão independente) e posição da cabeça por webcam (`CTVX`, 5506, parcial).
  CT-02, CT-03 e CT-05 aprovados; sem CI.
- **Mãos no celular:** teto de ~7–8 resultados/s no Redmi Note 8 (limite do
  modelo/aparelho, não de rede ou resolução). Decisão: usar mãos no PC; o modo
  do celular (APK de teste otimizado) fica experimental.
- **6DOF/ARCore:** bloqueado sem a câmera principal do Redmi Note 8;
  webcam/marcador parcial e sensores internos ainda sem posição.
- **Abertos:** CT-04 (pipelines de mãos divergentes), CT-07 (backpressure no
  modo celular), CT-08/09 (JPEG/timestamps), CT-13 (build/CI) e CT-17 (sessão
  longa/térmica).
- **Não validado/planejado:** body tracking + HMD juntos, sessões ≥ 30 min,
  jogos além do VRChat e build Windows (não existe). SteamVR congelado.

## Documentação e menu

[STATE](docs/STATE.md) · [ARCHITECTURE](docs/ARCHITECTURE.md) ·
[DEVELOPMENT](docs/DEVELOPMENT.md) · [ROADMAP](docs/ROADMAP.md) ·
[REFERENCE](docs/REFERENCE.md) · [AGENT](AGENT.md) ·
[CONTRIBUTING](CONTRIBUTING.md) · [CHANGELOG](CHANGELOG.md) ·
[NOTICE](NOTICE.md).

```sh
./start.sh [default|headless|status|logs monado|-h]
```

Código próprio sob MIT (`LICENSE`); dependências/derivados em [NOTICE.md](NOTICE.md).
