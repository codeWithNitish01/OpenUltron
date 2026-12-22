# Ultron — aplicativo desktop

Janela nativa (Tauri + webkit2gtk) pro painel local do Ultron.
Não é mais uma aba do Chrome: é um programa com ícone no menu do KDE.

## Como usar
- Menu do KDE → procurar "Ultron", ou clique duplo no orb, ou menu do orb → "Abrir painel".
- Abrir de novo só traz a janela existente pra frente (instância única).
- O tamanho/posição da janela é lembrado.
- Por dentro ele carrega o build estático do painel (127.0.0.1:8000/ultron, serviço ultron-server);
  o Vite dev (127.0.0.1:5173, serviço ultron-hud) é só fallback se o estático não responder.
  Se o painel estiver desligado, mostra tela de espera e tenta de novo.

## Microfone
A permissão de microfone do WebView é liberada no código (webkit2gtk).
Se algum dia a gravação de voz dentro do app falhar, a voz continua pelo
serviço desktop (wake word) e a gravação de enrollment pode ser feita no Chrome.

## Recompilar / reinstalar
    cd app-desktop/src-tauri && ~/.cargo/bin/cargo build --release
    install -m755 target/release/ultron-app ~/.local/bin/ultron-app
