# OpenUltron — versão Linux (Debian/KDE) + pt-BR


![Painel do OpenUltron no Linux (pt-BR)](docs/assets/linux/painel.png)
Port do [OpenUltron](https://github.com/codeWithNitish01/OpenUltron) (original
Windows/inglês, Apache 2.0) para **Debian 13 (Trixie) + KDE Plasma + X11**,
com interface e voz em **português brasileiro**. Desenvolvido e testado em uso
real num PC Debian/KDE em dezembro de 2026.

## O que foi adicionado/convertido

- **Backend Linux de controle de desktop**: xdotool/wmctrl/xclip + AT-SPI
  (`linux_desktop_control.py`, `linux_pc_control.py`, `pilot_linux.py`,
  `platform_control.py`) — abrir/fechar apps e sites, janelas, digitar, clicar.
- **Pilot enxergando a tela no Linux (opt-in)**: screenshot por rodada (JPEG)
  só com `ULTRON_PILOT_SCREENSHOT=1` — desligado por padrão, como no projeto
  original (Pilot só texto, screenshot não sai do PC). Clique por visão com
  foco provado antes do screenshot, verificação honesta de mídia via
  `playerctl`/`pactl`.
- **Mídia determinística**: play/pause/próxima/anterior/volume/now-playing via
  playerctl/pactl, sem depender do modelo.
- **Voz pt-BR local**: wake word sem clicar (`voice_linux.py`) — VAD de energia
  → faster-whisper `base` multilíngue local → comando → cérebro → TTS local
  Piper pt-BR (com cache e pré-síntese). Áudio não sai do PC; só o texto vai
  ao servidor local. Mic compartilhado via PipeWire/Pulse (não trava o Chrome).
- **Modo surdo**: "fica surdo" por tempo ou até mandar voltar; orb, HUD e
  atalho Ctrl+Alt+U reativam. Áudio é descartado sem transcrição enquanto surdo.
- **Orb Linux** (`orb_linux.py`, PySide6): muda de cor por estado
  (ouvindo/pensando/falando/surdo), menu em português, bandeja.
- **App desktop Tauri** (`app-desktop/`): janela nativa, entrada no menu do
  KDE, instância única, lembra tamanho/posição.
- **pt-BR completo**: ~950 textos falados/UI traduzidos, confirmações de
  segurança em português ("pode/aham/sim, pode fazer" aprova), atalhos
  instantâneos (hora, data, volume, música, abrir/fechar app, sites conhecidos
  por URL direta sem modelo).
- **Correções**: `max_tokens` baixo com thinking ligado retornava resposta
  vazia (quebrava visão/Pilot) — corrigido com teto maior + retries; voz dupla
  HUD/desktop; enrollment de voz retornando 500 com clipe truncado.

## Instalação (Debian 13 + KDE/X11)

```bash
sudo apt install xdotool wmctrl xclip python3-pyatspi  # pyatspi pode exigir trixie-backports
git clone -b linux-ptbr https://github.com/lboyseeven/OpenUltron.git && cd OpenUltron
python3 -m venv .venv && .venv/bin/pip install -e .   # ver pyproject.toml
# HUD (frontend): Node 22
cd frontend && npm install && npm run dev
```

Serviços de usuário (systemd) sugeridos: servidor, HUD, orb e voz como units
separadas, com autostart opcional e botão liga/desliga — assim nada consome
RAM em standby quando você não usa.

## Configuração / segredos

- **Modelo padrão: o original do upstream** — NVIDIA Nemotron via
  OmniRoute/`NVIDIA_API_KEY` (chave grátis em build.nvidia.com), como no
  README original. Nenhuma preferência pessoal de modelo vai no fork.
- Outro provedor é opcional e configurável por ambiente
  (`ULTRON_PROVIDER`, `ULTRON_BRAIN_MODEL`, `ULTRON_API_BASE` para qualquer
  endpoint compatível com OpenAI) — nada disso é o padrão.
- Chaves de API ficam **fora do repositório**, em
  `~/.openjarvis/cloud-keys.env` (chmod 600) ou variáveis de ambiente:
  `NVIDIA_API_KEY`, etc. Nunca commite esse arquivo.
- Perfil pessoal: copie `perfil-exemplo.md` para um arquivo local fora do Git.
- Clima: `ULTRON_WEATHER_CITY`, `ULTRON_WEATHER_LAT`, `ULTRON_WEATHER_LON`,
  `ULTRON_WEATHER_TZ` (Open-Meteo, sem chave).

## Opcionais — o que vem desligado e como ativar cada um

Nenhuma funcionalidade foi removida no port: o que vem desligado por padrão
é opt-in deliberado (privacidade/segurança, como no projeto original), e
tudo abaixo pode ser ligado. Resumo:

| Opcional | Padrão | Como ativar |
|---|---|---|
| Controle de desktop (Linux) | desligado | `ULTRON_ENABLE_DESKTOP_CONTROL=1` no ambiente do servidor |
| Modo Pilot | desligado | falar "liga o modo Pilot", botão no HUD ou menu do orb |
| Screenshot do Pilot | desligado (só texto) | `ULTRON_PILOT_SCREENSHOT=1` |
| Visão da tela na nuvem | local (Ollama) | `ULTRON_VISION_CLOUD=1` |
| Voz Edge (nuvem) | Piper local | `ULTRON_TTS=edge` |
| Provedor alternativo | NVIDIA via OmniRoute | `ULTRON_PROVIDER` (+ `ULTRON_BRAIN_MODEL`/`ULTRON_API_BASE`) |
| Wake word ("Ultron") | serviço separado | ligar o serviço `ultron-voice` |
| Modo surdo | ouvindo | falar "fica surdo…", menu do orb ou Ctrl+Alt+U |
| Voice ID (só a sua voz) | desligado | enrollment no painel ("aprende minha voz") |
| Clima da sua cidade | São Paulo | `ULTRON_WEATHER_CITY/LAT/LON/TZ` |
| Orb flutuante | processo separado | rodar `orb_linux.py` (ou a unit dele) |
| App desktop | janela separada | menu do KDE → "Ultron" (`ultron-app`) |
| Autostart no login | opcional | `systemctl --user enable …` |

**Onde colocar as variáveis `ULTRON_*`:** no ambiente do serviço que as lê
(servidor, voz), por exemplo com `systemctl --user edit ultron-server` e um
drop-in `[Service]` + `Environment=ULTRON_PILOT_SCREENSHOT=1`, depois
`systemctl --user restart ultron-server` (idem `ultron-voice` para as de
voz). Várias são lidas na subida do processo, então reinicie o serviço após
mudar. Já as **chaves** de API (`NVIDIA_API_KEY` etc.) podem ficar em
`~/.openjarvis/cloud-keys.env` (chmod 600, fora do Git) ou no ambiente.

### Controle de desktop e modo Pilot (liga/desliga)

No Linux, controlar mouse/teclado é opt-in explícito e nunca se liga
sozinho: defina `ULTRON_ENABLE_DESKTOP_CONTROL=1` no ambiente do servidor
(exige sessão X11 com `DISPLAY` e `xdotool` instalado) e reinicie o
`ultron-server`. `ULTRON_DISABLE_DESKTOP_CONTROL=1` força desligado mesmo
com o opt-in. Sem isso, o Pilot responde que o controle está desligado.

Com o controle ligado, o **Pilot** (ele dirige o PC: abre apps/sites,
clica, digita) liga e desliga na hora, sem reiniciar nada:

- **Ligar:** falar "Ultron, liga o modo Pilot", botão "Modo Pilot" no HUD
  ou menu do orb → "Ligar Pilot". Aí é só dizer o que fazer no PC.
- **Desligar:** "desliga o modo Pilot", mesmo botão/menu, ou **Esc duas
  vezes** para parar uma execução na hora; mexer o mouse você mesmo também
  interrompe. Sem uso por 5 minutos, ele se desliga sozinho.
- Modelo do Pilot: `ULTRON_PILOT_MODEL` (padrão
  `nvidia/qwen/qwen4-35b-a3b` via OmniRoute; com provedor direto
  configurado, usa o modelo do cérebro).

**Screenshot do Pilot** (`ULTRON_PILOT_SCREENSHOT=1`): por padrão o Pilot é
só texto — ele enxerga a lista de controles da janela e nenhuma captura sai
do PC (comportamento original). Ligando a variável no ambiente do servidor
e reiniciando, cada rodada manda também um JPEG da tela (máx. 1280px) ao
provedor do modelo, o que ajuda a clicar em ícones sem nome; tela com campo
de senha nunca é fotografada. Para voltar ao só-texto, remova a variável
(ou ponha `=0`) e reinicie.

### Visão da tela: Ollama local (padrão) ou nuvem

"Olha minha tela" usa por padrão o modelo de visão **local** do Ollama —
a captura nunca sai do PC. Pré-requisito: Ollama rodando com o modelo
baixado (`ollama pull qwen3.5:2b`).

- `ULTRON_VISION_MODEL` — modelo local (padrão `qwen3.5:2b`).
- `OLLAMA_HOST` — endereço do Ollama (padrão `http://localhost:11434`).
- `ULTRON_VISION_KEEP` — quanto tempo o modelo fica carregado na GPU
  (padrão `-1`, sempre; `30m` libera a GPU após 30 min parado, útil pra
  jogar).

Para usar o provedor configurado em vez do local (mais capaz/rápido, mas a
captura da tela **sai do PC** para esse provedor): `ULTRON_VISION_CLOUD=1`
no ambiente do servidor + reiniciar. O modelo usado é o do cérebro, ou o
de `ULTRON_VISION_CLOUD_MODEL` se você quiser um modelo de visão diferente.
Nota: a visão de **câmera** do HUD é outra coisa — ela já tenta modelos de
nuvem primeiro (NVIDIA/OpenRouter) e cai pro local se falharem.

### Voz de saída (TTS): Piper local (padrão) ou Edge

Por padrão a voz é o **Piper local** pt-BR (offline, rápida), se o arquivo
de voz existir; sem ele, ou se o Piper falhar, cai para a voz **Edge**
(nuvem da Microsoft, exige internet e o texto falado sai do PC).

- `ULTRON_TTS=piper` — força o local (é o padrão).
- `ULTRON_TTS=edge` — força a voz Edge na nuvem.
- `ULTRON_PIPER_VOICE` — caminho do modelo Piper (padrão
  `~/.local/share/piper/pt_BR-faber-medium.onnx`).
- `ULTRON_VOICE` — nome da voz Edge (ex.: `pt-BR-AntonioNeural`; ponha nos
  ambientes do servidor e do `ultron-voice`).
- Ajustes finos opcionais: `ULTRON_PITCH` (padrão `-12Hz`), `ULTRON_RATE`
  (padrão `-6%`) e `ULTRON_FX` (efeito metálico: `0` limpo, `1` padrão,
  `2` pesado).

### Provedor do cérebro: NVIDIA (padrão) ou alternativo

Sem nenhuma variável, o cérebro é o padrão original: **NVIDIA Nemotron via
OmniRoute** local (`http://127.0.0.1:20128`, combo `ultron-free`), com a
`NVIDIA_API_KEY` (grátis em build.nvidia.com) no `cloud-keys.env`.

Para trocar por outro provedor compatível com a API da OpenAI, defina no
ambiente do servidor e reinicie:

- `ULTRON_PROVIDER` — um de: `openai`, `gemini`, `claude`, `glm`,
  `deepseek`, `openrouter`, `nvidia` ou `custom`. Cada um já traz URL,
  modelo padrão e o nome da chave esperada no `cloud-keys.env`/ambiente
  (`OPENAI_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `ZAI_API_KEY`,
  `DEEPSEEK_API_KEY`, `OPENROUTER_API_KEY`, `NVIDIA_API_KEY`).
- `ULTRON_BRAIN_MODEL` — troca o modelo (sobrepõe o padrão do provedor e
  o combo do OmniRoute).
- `ULTRON_API_BASE` — troca a URL base do provedor. Com
  `ULTRON_PROVIDER=custom` ela é **obrigatória**, junto de
  `ULTRON_BRAIN_MODEL` e da chave `ULTRON_API_KEY` — serve para qualquer
  endpoint compatível (gateway, proxy, servidor local etc.).

Exemplo (Gemini): `ULTRON_PROVIDER=gemini` + `GEMINI_API_KEY=…` no
`cloud-keys.env`. Para voltar ao padrão NVIDIA/OmniRoute, remova
`ULTRON_PROVIDER`/`ULTRON_BRAIN_MODEL`/`ULTRON_API_BASE` e reinicie.

### Wake word ("Ultron") sem clicar

A escuta contínua é o serviço de voz (`voice_linux.py`, unit
`ultron-voice`): VAD → faster-whisper local → só age se ouvir "Ultron"
(comando na mesma frase já executa; "Ultron" sozinho apita e escuta a
seguir, e há uma janela curta de conversa para comandos seguintes sem
repetir a wake word). O áudio do microfone nunca sai do PC; só o texto
transcrito vai ao servidor local.

- **Ativar:** `systemctl --user start ultron-voice` (ou rodar
  `python3 voice_linux.py` no terminal, com o servidor no ar).
- **Desativar:** `systemctl --user stop ultron-voice`, ou o modo surdo
  abaixo (temporário, sem matar o serviço).
- Ajustes: `ULTRON_VOICE_STT` (modelo Whisper, padrão `base`),
  `ULTRON_VOICE_THREADS` (threads de CPU, padrão `4`) e
  `ULTRON_MIC_DEVICE` (dispositivo de captura, padrão `pulse` — mic
  compartilhado via PipeWire/Pulse, não trava o navegador).

### Modo surdo

Para ele parar de ouvir sem desligar o serviço: "Ultron, fica surdo"
(30 min), "fica surdo por vinte minutos" / "por duas horas" (máx. 24h), ou
"fica surdo até eu mandar" / "sem prazo" (indefinido, sobrevive a
reiniciar o servidor). Enquanto surdo, o áudio é **descartado sem
transcrição**. Para voltar a ouvir: menu do orb ("Voltar a ouvir"), botão
na interface ou o atalho **Ctrl+Alt+U** (script `ultron-surdo-toggle.py`
amarrado a um atalho do KDE). O menu do orb também tem "Ficar surdo
(30 min)" e "Ficar surdo (sem prazo)".

### Voice ID — só responder à sua voz (enrollment)

Vem desligado: sem enrollment, qualquer voz é atendida. Para ativar,
abra o painel e diga/escreva **"aprende minha voz"** (ou siga o tour de
primeira abertura): grave as 3 frases mostradas, falando perto do
microfone (cada gravação com pelo menos ~1,5 s). Na primeira vez ele baixa
o modelo WeSpeaker para `~/.openjarvis/voiceid/` e guarda sua impressão de
voz (`owner.npy`) só no PC; a partir daí, outras vozes (TV, eco dele
mesmo, outra pessoa) são ignoradas. Se a gravação dentro do app desktop
falhar, faça o enrollment pelo painel no Chrome.

- `ULTRON_VOICE_ID` — limiar de semelhança (padrão `0.3`; maior = mais
  rigoroso, pode passar a recusar você; menor = mais permissivo). É só o
  ajuste fino, não é liga/desliga.
- **Desativar:** botão "Apagar minha voz" na tela de enrollment, ou falar
  "forget my voice" — volta a responder a qualquer voz.

### Clima da sua cidade

A previsão usa Open-Meteo (sem chave) e o padrão é São Paulo. Para a sua
cidade, defina no ambiente do servidor e reinicie:

```ini
Environment=ULTRON_WEATHER_CITY=<cidade>
Environment=ULTRON_WEATHER_LAT=<latitude>
Environment=ULTRON_WEATHER_LON=<longitude>
Environment=ULTRON_WEATHER_TZ=America/Sao_Paulo
```

(Padrões: `São Paulo`, `-23.55`, `-46.63`, `America/Sao_Paulo`.)

### Orb flutuante

O orb (`orb_linux.py`, PySide6) é um processo separado: mostra o estado
(ouvindo/pensando/falando/surdo/erro) e o clique abre o menu em português
(ficar surdo/voltar a ouvir, ligar/desligar Pilot, abrir painel, silenciar
a voz dele, reiniciar Ultron, esconder/fechar orb; clique duplo abre o
painel; arrastar move e a posição é salva).

- **Ativar:** `python3 orb_linux.py` (opções: `--size 96`, `--api
  http://127.0.0.1:8000`, `--hud http://127.0.0.1:5173/ultron?app=1`), ou
  a unit de usuário dele, se você criou uma.
- **Desativar:** menu do orb → "Fechar orb" (ou "Esconder orb" para só
  sumir da tela), ou parar a unit. Sem orb, tudo o resto continua
  funcionando pela voz/painel.

### App desktop (janela nativa)

O app (`app-desktop/`, Tauri + webkit2gtk, binário `ultron-app`) é a
janela nativa do painel: menu do KDE → procurar "Ultron", clique duplo no
orb ou menu do orb → "Abrir painel". Instância única (abrir de novo só
traz a janela pra frente) e lembra tamanho/posição. Por dentro ele carrega
o painel local (`127.0.0.1:5173/ultron`), então o serviço `ultron-hud`
precisa estar no ar — se estiver desligado, o app mostra tela de espera e
tenta de novo sozinho. `ULTRON_APP_URL` troca a URL carregada.

**GPU antiga / janela branca ou travando:** o webkit2gtk pode falhar com
DMA-BUF em placas antigas; abra com
`WEBKIT_DISABLE_DMABUF_RENDERER=1 ultron-app` — se resolver, fixe a
variável no lançador (`.desktop`) ou na unit do app. Recompilar/reinstalar:
`cd app-desktop/src-tauri && ~/.cargo/bin/cargo build --release` e
`install -m755 target/release/ultron-app ~/.local/bin/ultron-app`.

### Autostart (systemd de usuário) liga/desliga

Servidor, HUD, voz e orb são units de usuário separadas
(`ultron-server`, `ultron-hud`, `ultron-voice` e a do orb, se criada) —
você escolhe o que sobe sozinho no login e o que só roda quando chamar,
para nada consumir RAM em standby:

```bash
systemctl --user enable --now ultron-server ultron-hud ultron-voice  # autostart + liga já
systemctl --user disable --now ultron-voice   # tira do autostart e desliga
systemctl --user start|stop|restart ultron-server   # liga/desliga sem mexer no autostart
systemctl --user status ultron-server         # conferir estado/logs recentes
```

Depois de editar uma unit (ou um drop-in de variáveis), rode
`systemctl --user daemon-reload` e reinicie o serviço afetado.

## Outras distros e Wayland

O Pilot e o controle de desktop **não são presos ao Debian**: eles usam
`xdotool`/`wmctrl`/`xclip` + AT-SPI, então qualquer distro com **sessão X11**
(Ubuntu, Fedora, Arch etc.) deve funcionar — só mudam os nomes dos pacotes
(`xdotool`, `wmctrl`, `xclip` e o equivalente ao `python3-pyatspi` de cada
distro). Dito isso, o porte foi **testado só em Debian 13 + KDE Plasma + X11**;
em outras distros pode ser preciso ajustar pacotes e caminhos.

No **Wayland** (sessão padrão do Ubuntu e do Fedora novos) o `xdotool` não
enxerga as janelas dos outros aplicativos, então o **Pilot e o controle de
desktop não funcionam** — é uma limitação do Wayland, não da distro. O resto
continua funcionando normalmente: **voz, HUD, orb e chat**.

Alternativas possíveis para um futuro backend Wayland (**ainda não
implementadas** neste porte):

- **ydotool** — clique e teclado via kernel (`/dev/uinput`); funciona no
  Wayland, mas exige permissão especial de acesso ao `uinput`.
- **AT-SPI** — leitura dos controles dos aplicativos (já usado parcialmente
  aqui); não depende de X11, mas nem todo app expõe a árvore de acessibilidade.
- **Portais XDG** (`RemoteDesktop`/`ScreenCast`) — o caminho oficial do
  Wayland para controle remoto e captura de tela, sempre com permissão
  explícita do usuário.

## Privacidade

- STT/TTS são locais. O cérebro é um modelo de nuvem configurável (padrão
  original NVIDIA; outro provedor só via `ULTRON_PROVIDER`/
  `ULTRON_BRAIN_MODEL`/`ULTRON_API_BASE`).
- Visão da tela: padrão original é o modelo LOCAL do Ollama
  (`ULTRON_VISION_MODEL`, captura nunca sai do PC). Usar o provedor
  configurado é opt-in: `ULTRON_VISION_CLOUD=1`.
- Screenshot do Pilot: desligado por padrão (original); opt-in com
  `ULTRON_PILOT_SCREENSHOT=1`, aí a captura vai ao provedor do modelo.

## Licença

Apache 2.0, como o projeto original.

## Créditos

- Porte Linux (Debian/KDE) + pt-BR: [@lboyseeven](https://github.com/lboyseeven)
- Projeto original: [OpenUltron](https://github.com/codeWithNitish01/OpenUltron),
  sob licença Apache 2.0 (ver `LICENSE` e `NOTICE`).
