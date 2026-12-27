# Revisão estática — CT-06, lifecycle e arbitragem de câmera

**Escopo lido:** `PROJECT_STATE.md`, patch `orig_patch/monado-phone/0013-android-camera-lifecycle.patch` e os arquivos Android tocados por ele em `third_party/monado-phone/` (`Camera2HandSource.kt`, `CameraLifecycle.kt`, `CameraSourceCoordinator.kt`, `CameraSourcePolicy.kt`, `MonadoDriver.kt`, `PhoneFrameSender.kt`, `Pose.kt`, `MainActivity.kt`, `SettingsScreen.kt` e testes relacionados).

**Limites:** revisão estática; não houve edição, compilação nem teste em aparelho. O fork foi mantido sujo de propósito.

## 1. Bugs confirmados

### 1. Alta — Falha ao criar a sessão ARCore deixa o `ArCorePose` travado com `resumed = true` e sem sessão
- **Arquivo/linha:** `Pose.kt:226-256`.
- **Evidência:** `resume()` retorna se `resumed` já é verdadeiro (`:228`). Se `Session(context)` falha, o `catch` chama `lifecycle.fail(...)`, mas o fluxo continua: `markOpen` é chamado sem verificar retorno (`:246`), `session` permanece nulo, `session?.resume()` é no-op, `markRunning` é ignorado e `resumed = true` é atribuído mesmo assim (`:247-251`).
- **Cenário:** ARCore indisponível ou falha temporária ao criar a sessão na primeira chamada de `resume()`. O `latestPose()` fica nulo e novas chamadas de `resume()` retornam imediatamente; o HMD perde o tracking até `pause()`/`close()` ou recriação do driver.
- **Correção sugerida:** só marcar `resumed = true` após sessão criada e `session.resume()` bem-sucedido; verificar `markOpen`/`markRunning`; limpar sessão parcial e permitir retry.

### 2. Alta — Erro ou desconexão da câmera das mãos deixa a fonte presa em `ERROR`, sem recuperação
- **Arquivo/linha:** `Camera2HandSource.kt:268-286`, `PhoneFrameSender.kt:219-237`, `CameraLifecycle.kt:42-49` e `57-62`, `MonadoDriver.kt:159-173`, `249-259` e `346-405`.
- **Evidência:** `onDisconnected`, `onError` e `onConfigureFailed` chamam `lifecycle.fail(...)`, que coloca a sessão em `ERROR`, e fecham os recursos. As verificações por geração rejeitam qualquer retomada posterior. O driver só inicia fontes no pareamento inicial ou em `reconfigureCameraSources()`; `resume()` reanima apenas a pose.
- **Cenário:** o Android desconecta a câmera em segundo plano, uma câmera auxiliar desaparece ou ocorre erro durante a captura. As mãos param e não voltam ao retomar o app; só retornam após alterar configurações ou reiniciar a sessão.
- **Correção sugerida:** notificar o driver e recriar a fonte com nova instância/nova geração e backoff enquanto a sessão estiver ativa; em `resume()`, reiniciar fontes ausentes ou em `ERROR`.

### 3. Alta/Média — Exceção ao iniciar as mãos derruba a sessão inteira de vídeo/pose
- **Arquivo/linha:** `MonadoDriver.kt:214-224`, `249-259` e `346-405`; `Camera2HandSource.kt:170-198`; `PhoneFrameSender.kt:80-143`.
- **Evidência:** `startHandsWhenPaired` é filho de `coroutineScope`. `startHandSourcesLocked` chama sem tratamento `DatagramSocket()`, `CameraCatalog.enumerate()`, `PhoneFrameSender.start()` e `Camera2HandSource.start()`. `ImageReader.newInstance(...)` fica fora do `try` em ambas as fontes. Uma exceção cancela os irmãos do `coroutineScope` e encerra a sessão como `"Connection error"`.
- **Cenário:** falha ao criar `DatagramSocket`, `ImageReader` ou ao enumerar câmeras durante o pareamento. As mãos deveriam falhar isoladamente, mas vídeo, pose e configuração são cancelados.
- **Correção sugerida:** isolar todo o início das mãos em `try/catch` no driver, colocar toda alocação de recursos sob `try/finally` e seguir com a sessão HMD quando apenas as mãos falharem.

### 4. Média/Alta — `pause()` não libera a câmera das mãos nem interrompe o envio de pose; pose obsoleta continua sendo transmitida
- **Arquivo/linha:** `MainActivity.kt:120-123`; `MonadoDriver.kt:175-180` e `634-667`; `Pose.kt:259-269`.
- **Evidência:** `onPause()` chama apenas `driver.pause()`, que só chama `poseSource?.pause()`. O job e as fontes de mãos continuam ativos. `sendPose()` segue no loop lendo `source.latestPose()` (a cada ~5 ms), e `ArCorePose.pause()` não limpa `latest`.
- **Cenário:** app em segundo plano sem destruição imediata da surface. A câmera das mãos permanece aberta/consumindo bateria, podendo ser revogada pelo Android (levando ao achado 2), enquanto a última pose ARCore continua sendo enviada ao PC.
- **Correção sugerida:** em `pause()`, parar as fontes de mãos, cancelar ou bloquear o envio de pose e limpar/emitir estado pausado; em `resume()`, recriar as fontes conforme o modo.

### 5. Média — `CameraSessionLifecycle` executa trabalho bloqueante dentro do lock; `stop()`/`pause()`/reconfigure podem travar a UI
- **Arquivo/linha:** `CameraLifecycle.kt:64-82`; `Camera2HandSource.kt:175-195` e `296-300`; `PhoneFrameSender.kt:81-133` e `259-263`; `Pose.kt:167-212`; `MonadoDriver.kt:407-428`.
- **Evidência:** `withActive`/`withCurrent` executam o bloco dentro de `synchronized(lock)`. Esses blocos fazem inferência MediaPipe, conversão YUV/JPEG, `DatagramSocket.send` e `sess.update()`/`glReadPixels`. `stop()` chama `lifecycle.stop()` na thread principal e espera o lock; `reconfigureCameraSources()` segura `cameraSourceLock` e o lock do coordenador durante o teardown.
- **Cenário:** a thread do handler ou GL está processando um frame/envio lento; o usuário gira a tela, abre configurações ou coloca o app em segundo plano. A thread principal fica bloqueada até o trabalho pesado terminar, causando jank ou ANR e atrasando a liberação.
- **Correção sugerida:** validar o estado sob o lock e executar o trabalho fora dele; usar token de geração/estado atômico para invalidar sem esperar o processamento; não segurar os locks externos durante enumeração, abertura ou callbacks lentos.

## 2. Suspeitas não confirmadas

1. **`closeResources()` concorrente sem sincronização** (`Camera2HandSource.kt:302-310`, `PhoneFrameSender.kt:247-257`): pode ser chamado pela thread principal em `stop()` e pela thread do handler em erros/desconexão, com risco de double-close e estado parcialmente atualizado.
2. **Reconfigure sem rollback** (`MonadoDriver.kt:407-428`): se `configurePoseSourceLocked()` ou `startHandSourcesLocked()` lançar exceção após `stopOld`, o `catch` só mostra toast e o driver pode ficar sem pose ou com fonte parcial.
3. **ARCore ativado com `glSurfaceView == null`** (`MonadoDriver.kt:430-439`, `144-157`; `MainActivity.kt:202-211`): `configurePoseSourceLocked()` pode deixar `poseSource` nulo até a view GL ser anexada; depende do ciclo de recomposição/UI.
4. **Lock do coordenador durante enumeração e setup** (`CameraSourceCoordinator.kt:8-13`, `MonadoDriver.kt:407-421`): chamada pelo diálogo de configurações pode bloquear a UI ao enumerar câmeras, sem deadlock de ordem observado.
5. **Reutilização após `stop()`** (`Camera2HandSource.kt:296-300`, `PhoneFrameSender.kt:259-263`): `quitSafely()` encerra o `HandlerThread`, mas um novo `start()` na mesma instância reutilizaria o `Handler` morto. O driver atual sempre cria nova instância, tornando o caminho não alcançável no uso normal.

## 3. O que não foi encontrado

- Sem deadlock de ordem de locks: os caminhos observados adquirem `cameraSourceLock`, depois o lock do coordenador, depois o lock da lifecycle, sem ordem inversa.
- Callbacks tardios são rejeitados por geração em `Camera2HandSource` e `PhoneFrameSender` (`markOpen`, `markRunning`, `fail`, `withActive`).
- A arbitragem de `CameraSourcePolicy.handMode` é determinística: ARCore tem prioridade e o modo PC é desativado com aviso; não há abertura simultânea intencional de ARCore e `PhoneFrameSender` no caminho normal.
- No fluxo normal de `reconfigureCameraSources()`, `stopOld` termina antes de `startNew`; não há abertura duplicada normal.

## 4. Testes que faltam

- ARCore: falha no construtor da sessão, `session.resume()` com exceção, retornos falsos de `markOpen`/`markRunning` e recuperação após `pause()`/`close()`.
- Câmera das mãos: `onDisconnected`, `onError` e `onConfigureFailed` em `OPENING`, `OPEN` e `RUNNING`, verificando liberação e recriação.
- Callbacks tardios após `stop()` e após substituição por nova geração.
- Exceções em `DatagramSocket`, `ImageReader` e enumeração de câmeras, garantindo que a sessão HMD continue.
- Ciclo `onPause`/`onResume` nos modos `ARCORE`, `PC_FRAMES`, `CAMERA2` e `NONE`: câmera liberada, pose não obsoleta e mãos retomadas.
- Reconfigure rápido durante abertura assíncrona, com `glSurfaceView` nulo e com ARCore + `handTrackingOnPc` + câmera preenchida.
- Concorrência entre `stop()`, `onError` e listener de imagem para validar `closeResources()`.

## 5. Triagem e ordem de correção decidida

1. **Primeiro: achado 3 isolado.** Exceção ao iniciar as mãos não pode derrubar a sessão HMD; incluir limpeza de recurso parcial e falha no caminho de reconfigure.
2. **Depois: achados 2 e 4 juntos.** Recuperação após erro/desconexão e `pause`/`resume` liberando e recriando as fontes, sem pose obsoleta.
3. **Depois: achado 1 isolado.** `resume()` do ARCore sem travar, cobrindo exceção no construtor e no `session.resume()`.
4. **Achado 5 e demais suspeitas ficam no backlog** até medir tempo de teardown.

## 6. Próximo passo

Implementar somente o achado 3, com plano antes de editar. Não incluir recuperação automática, `pause`/`resume`, ARCore, refatoração de locks, slots, gestos ou CT-08. Não criar commit nem patch antes de revisão e teste no aparelho.
