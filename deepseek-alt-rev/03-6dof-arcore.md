# P0 — Teste do ARCore (6DOF já implementado)

> **Prioridade:** P0 (teste de 5 minutos, sem código)
> **Impacto na experiência:** se o aparelho suportar, entrega 6DOF real (translação + rotação) sem marcador, sem webcam e sem alterar o PC.
> **Status:** caminho já implementado no app e no driver; **não testado nesta revisão**.
> **Arquivos relevantes:** `Pose.kt`, `SettingsScreen.kt`, `MonadoDriver.kt`, `phone_net.c`, `phone_hmd.c`.

## O que já existe

O projeto **já tem** um caminho ARCore completo:

1. **App Android** (`third_party/monado-phone/app/.../Pose.kt`):
   - `ArCorePose` cria uma `Session` do ARCore e usa `camera.displayOrientedPose`.
   - `ArPose` carrega `qx, qy, qz, qw` **e** `tx, ty, tz`.
   - `PosePacket.encode()` monta 40 bytes: `timestamp`, `trackingState`, quaternion e translação.
   - O app envia a pose em UDP para a porta `pose_port` (default 5503).

2. **Driver no PC** (`phone_net.c:599-640`):
   - Lê o pacote de 40 bytes.
   - Aplica `qx/qy/qz/qw` na orientação.
   - Aplica `tx/ty/tz` em `rel.pose.position`.
   - Marca `POSITION_TRACKED` e `POSITION_VALID`.

3. **UI do app** (`SettingsScreen.kt:89,109-116`):
   - Mostra “Tracking: ARCore / 6DOF” vs “sensores / 3DOF”.
   - Toggle “Câmera traseira / ARCore”.
   - Descrição: “Usa o deslocamento estimado pelo ARCore.”

Ou seja: **não é preciso escrever o caminho de pose**. Só é preciso descobrir se o Redmi Note 8 consegue rodar ARCore.

## Por que pode não funcionar

ARCore exige:

- Google Play Services for AR instalado.
- Aparelho **certificado** pelo Google. O Redmi Note 8 (`ginkgo`) **não está** na lista oficial de dispositivos suportados.
- Câmera traseira desobstruída. Em muitos suportes de VR para celular, a câmera traseira fica coberta — se for o caso, o ARCore não entra em `TRACKING`.

Se o aparelho não for certificado, a sessão tende a falhar com `UnavailableException` / `UnsupportedDeviceException`, ou o app cai no caminho de sensores.

## Como testar (sem reiniciar o PC)

1. Abra o app no celular.
2. Vá em **Configurações** e ative **“Câmera traseira / ARCore”**.
3. Aceite a instalação/atualização do **Google Play Services for AR**, se aparecer.
4. Coloque o celular no suporte e mantenha o app em primeiro plano.
5. No PC, acompanhe o log:
   ```bash
   adb logcat -s ArCorePose MonadoDriver AndroidRuntime
   ```
   - Sucesso: mensagens de sessão criada, `camera.trackingState == TRACKING`, sem exceções.
   - Falha: `UnavailableException`, `UnsupportedDeviceException`, `SecurityException` ou `session.update failed`.
6. Confirme a translação sem alterar código:
   ```bash
   # na máquina do Monado, veja os 40 bytes do pacote de pose
   sudo tcpdump -i any -n -X udp port 5503
   ```
   - Com o HMD parado, `tx/ty/tz` devem ficar estáveis.
   - Ao mover a cabeça para frente/trás/lados, os 3 floats devem variar.
   - Se apenas o quaternion variar, o ARCore não está rastreando posição.
7. No VRChat, teste:
   - **Agachar:** a câmera sobe/desce?
   - **Inclinar o tronco para frente:** a câmera avança?
   - **Andar de lado:** a câmera desloca?
   - **Girar 360°:** a posição continua coerente ou trava/drift?

## O que observar

| Sinal | Interpretação |
|---|---|
| `tx/ty/tz` variam suavemente e o jogo translada | 6DOF funcionando |
| Pose só rotaciona, posição fixa | ARCore não entrou em `TRACKING` ou caiu para sensores |
| Posição “escorrega” sozinha com o HMD parado | Drift do ARCore; precisa de recenter periódico |
| Posição pula/volta | Perda de tracking; câmera obstruída ou pouca luz/textura |
| App fecha ao ativar | Exceção não tratada na criação da sessão |

## Se funcionar

- **Não é preciso marcador nem webcam.**
- Ajustar:
  - Recenter no app para alinhar o “frente” com o VRChat.
  - Filtro de posição (o ARCore já entrega suavizado; verificar jitter).
  - Talvez limitar a posição a um raio (ex.: 2 m) para evitar que o avatar “voe” quando o tracking falha.
- Documentar no README que o recurso depende de ARCore e listar aparelhos testados.

## Se não funcionar

Seguir para `04-6dof-marcador-aruco.md` (marcador + webcam) ou `05-6dof-pose-corporal.md` (pose corporal, experimental).

## Mapeamento de coordenadas (para quando funcionar)

- O ARCore usa mundo **Y para cima**, com a câmera olhando para **−Z** no início da sessão. Isso é compatível com o espaço local do OpenXR (Y up, −Z forward).
- O app usa `displayOrientedPose`, que já compensa a rotação da tela (celular deitado no suporte).
- O driver aplica a pose **sem conversão de eixos**. Se o teste mostrar yaw invertido ou “frente” errada, será preciso:
  - trocar sinal de um eixo, ou
  - aplicar uma rotação fixa de 90° (dependendo de como o celular está montado).
- O recenter do app subtrai um offset (`pose - offset`), então a origem do 6DOF é o ponto em que o usuário recentralizou.

## Impacto na experiência do usuário

- **Se funcionar:** salto grande de qualidade — agachar, inclinar e andar de lado passam a funcionar no VRChat; o usuário deixa de ficar “plantado” no centro da sala.
- **Se não funcionar:** nenhum dano; é só desligar o toggle e voltar ao modo 3DOF.
- **Custo:** ~5 minutos, sem rebuild e sem reiniciar o PC.
