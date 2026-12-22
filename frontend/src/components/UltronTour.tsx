import { useEffect, useRef, useState } from 'react';
import { Check, Mic, Square } from 'lucide-react';
import { authHeaders } from '../lib/api';

/** First-run tour of the Ultron window; step VOICE records the owner's voiceprint. */
export const VOICE = 4;
const MAX_MS = 10000;

type Clip = { blob: Blob; secs: number };
type Voice = { lines: string[]; enrolled: boolean } | null;

// What Ultron can do, grouped, with something to say for each (matches its tools).
const SKILLS: Array<[string, string, string]> = [
  ['Dia a dia', 'Clima, busca na web, notícias, lembretes, seu Google Agenda, um resumo da manhã', '“Ultron, me lembra às 6 de ligar pra mãe”'],
  ['E-mail', 'Lê seu Gmail não lido e rascunha respostas; nada é enviado até você dizer sim', '“Ultron, algum e-mail novo?”'],
  ['Seu PC', 'Abre e fecha apps e sites, acha e move arquivos, música e volume, brilho, travar, suspender, apps de inicialização, limpar temporários', '“Ultron, abre o Spotify e aumenta o volume”'],
  ['Tela e navegador', 'Lê o que está na sua tela, controla um navegador (abrir, clicar, digitar, ler páginas)', '“Ultron, o que tem na minha tela?”'],
  ['Sistema', 'CPU, memória, gráficos e uso de apps ao vivo; uma checagem completa do sistema com nota em porcentagem', '“Ultron, checagem do sistema, por favor”'],
  ['Memória', 'Lembra fatos que você conta, recorda ou esquece quando pedir', '“Ultron, lembra que eu moro em São Paulo”'],
  ['Ele mesmo', 'Roda os próprios testes de regressão, checa a saúde do seu PC e se reinicia', '“Ultron, roda um autoteste”'],
  ['Segurança', 'Recon de bug bounty em programas que você tem autorização, com achados e relatório', '“Ultron, começa um bug bounty em example.com”'],
  ['Sua voz', 'Só responde à sua voz depois que aprende ela. Apague quando quiser em Configurações', '“Ultron, aprende minha voz” · “esquece minha voz”'],
];

export function UltronTour({ start, onClose }: { start: number; onClose: () => void }) {
  const [step, setStep] = useState(start);
  const [voice, setVoice] = useState<Voice>(null);
  useEffect(() => {
    fetch('/v1/ultron/voice', { headers: authHeaders() })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && setVoice(d))
      .catch(() => undefined);
  }, []);
  const steps = ['Bem-vindo', 'Conversando', 'O que eu faço', 'Sua tela', 'Sua voz', 'Pronto'];
  const last = step === steps.length - 1;
  // Skipping or finishing without a voiceprint still asks for one (it's what keeps
  // Ultron from obeying its own voice, videos and other people). "Later" on that step closes.
  const close = () => (voice && !voice.enrolled && step !== VOICE ? setStep(VOICE) : onClose());
  return (
    <div className="jv-scrim jv-tour-scrim">
      <section className="jv-panel jv-tour" role="dialog" aria-modal="true" aria-label={`Configuração: ${steps[step]}`}>
        <div className="jv-tour-dots" aria-hidden>
          {steps.map((s, i) => <span key={s} className={i === step ? 'on' : i < step ? 'done' : ''} />)}
        </div>
        <small className="jv-tour-count">Passo {step + 1} de {steps.length} · {steps[step]}</small>
        {step === 0 && (
          <>
            <h2>Eu sou o Ultron</h2>
            <p>Seu assistente neste PC. Respondo perguntas, controlo seu PC, leio seu e-mail, crio lembretes e checo seu sistema, tudo por voz.</p>
            <p>Esta configuração rápida te mostra o lugar e aprende sua voz, pra eu só obedecer você. Leva um minutinho.</p>
          </>
        )}
        {step === 1 && (
          <>
            <h2>Falando comigo</h2>
            <ul>
              <li>Comece com <b>“Ultron”</b> e pergunte. Por um minuto depois que eu responder, é só continuar falando.</li>
              <li>Aperte <kbd>Espaço</kbd>, clique no orbe ou ative o <b>Hands-free</b> (mãos livres) pra eu ouvir sem você apertar botão.</li>
              <li>Fale por cima de mim, ou diga <b>“para”</b>, pra me cortar.</li>
              <li>Prefere digitar? Use a caixa aqui embaixo.</li>
              <li>Qualquer coisa que envia, apaga, paga ou posta espera o seu <b>“sim”</b>.</li>
            </ul>
          </>
        )}
        {step === 2 && (
          <>
            <h2>O que eu faço</h2>
            <dl className="jv-skills">
              {SKILLS.map(([name, what, ex]) => (
                <div key={name}>
                  <dt>{name}</dt>
                  <dd>{what}<small>{ex}</small></dd>
                </div>
              ))}
            </dl>
          </>
        )}
        {step === 3 && (
          <>
            <h2>Sua tela</h2>
            <ul>
              <li><b>Esquerda:</b> a transcrição do que a gente falou.</li>
              <li><b>Direita:</b> Sistema (CPU, memória, gráficos, velocidade do cérebro), Agora (o que estou fazendo) e Autoteste.</li>
              <li>Clique no título de um cartão pra recolher ele.</li>
              <li><b>Topo direito:</b> tudo que eu fiz, e as Configurações. Lá dá pra apagar sua voz e rever este tour.</li>
            </ul>
          </>
        )}
        {step === VOICE && <VoiceSetup voice={voice} setVoice={setVoice} />}
        {last && (
          <>
            <h2>Tudo pronto</h2>
            <p>Experimente dizer:</p>
            <ul>
              <li>“Ultron, como tá o clima?”</li>
              <li>“Ultron, checagem do sistema, por favor.”</li>
              <li>“Ultron, me lembra em dez minutos de alongar.”</li>
            </ul>
            <p>Aperte <kbd>Espaço</kbd> ou ligue o <b>Hands-free</b> (mãos livres) embaixo do orbe pra começar a ouvir.</p>
          </>
        )}
        <footer className="jv-tour-foot">
          {!last && <button className="jv-reset" onClick={step === VOICE ? onClose : close}>{step === VOICE ? 'Depois' : 'Pular configuração'}</button>}
          <span />
          {step > 0 && <button className="jv-reset" onClick={() => setStep(step - 1)}>Voltar</button>}
          <button className="jv-reset jv-go" onClick={() => (last ? close() : setStep(step + 1))} autoFocus>
            {last ? 'Terminar' : 'Próximo'}
          </button>
        </footer>
      </section>
    </div>
  );
}

function VoiceSetup({ voice, setVoice }: { voice: Voice; setVoice: (v: Voice) => void }) {
  const lines = voice?.lines ?? [];
  const enrolled = !!voice?.enrolled;
  const setEnrolled = (e: boolean) => setVoice({ lines, enrolled: e });
  const [clips, setClips] = useState<(Clip | null)[]>([null, null, null]);
  const [rec, setRec] = useState<number | null>(null); // line being recorded
  const [secs, setSecs] = useState(0);
  const [status, setStatus] = useState('');
  const recRef = useRef<{ r: MediaRecorder; stream: MediaStream; t0: number; timer: number } | null>(null);

  useEffect(() => () => recRef.current?.stream.getTracks().forEach((t) => t.stop()), []);

  const stop = () => recRef.current?.r.state === 'recording' && recRef.current.r.stop();

  const record = async (i: number) => {
    if (rec !== null) return stop();
    setStatus('');
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      const r = new MediaRecorder(stream);
      const parts: Blob[] = [];
      r.ondataavailable = (e) => e.data.size && parts.push(e.data);
      const t0 = performance.now();
      r.onstop = () => {
        clearInterval(recRef.current?.timer);
        stream.getTracks().forEach((t) => t.stop());
        const s = (performance.now() - t0) / 1000;
        recRef.current = null;
        setRec(null);
        const blob = new Blob(parts, { type: r.mimeType });
        if (s < 1.5 || blob.size < 2000) return setStatus('Foi curto demais ou o microfone não captou. Aperte gravar, leia a frase inteira e depois pare.');
        setClips((c) => c.map((x, j) => (j === i ? { blob, secs: s } : x)));
      };
      r.start(250);
      const timer = window.setInterval(() => {
        const ms = performance.now() - t0;
        setSecs(ms / 1000);
        if (ms > MAX_MS) r.stop();
      }, 100);
      recRef.current = { r, stream, t0, timer };
      setSecs(0);
      setRec(i);
    } catch (e) {
      setStatus(`Microfone indisponível: ${(e as Error).message}`);
    }
  };

  const save = async () => {
    const form = new FormData();
    clips.forEach((c, i) => c && form.append(`clip${i}`, c.blob, `clip${i}.webm`));
    setStatus('Aprendendo sua voz…');
    try {
      const r = await fetch('/v1/ultron/voice', { method: 'POST', headers: authHeaders(), body: form });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || `erro ${r.status}`);
      setEnrolled(true);
      setClips([null, null, null]);
      setStatus('Pronto. De agora em diante só obedeço a sua voz.');
    } catch (e) {
      setStatus(`Não consegui salvar: ${(e as Error).message}`);
    }
  };

  const forget = async () => {
    await fetch('/v1/ultron/voice', { method: 'DELETE', headers: authHeaders() }).catch(() => undefined);
    setEnrolled(false);
    setStatus('Esquecida. Respondo a qualquer voz até você gravar de novo.');
  };

  const next = clips.findIndex((c) => !c);
  return (
    <>
      <h2>Sua voz</h2>
      <p>
        {enrolled
          ? 'Eu já conheço sua voz. Grave de novo pra substituir.'
          : 'Leia cada frase em voz alta, com sua voz normal. Uso elas pra te diferenciar da minha própria voz, de vídeos e de outras pessoas.'}
      </p>
      <ol className="jv-voice">
        {(lines.length ? lines : ['…', '…', '…']).map((line, i) => (
          <li key={i} className={rec === i ? 'rec' : clips[i] ? 'ok' : i === next ? 'next' : ''}>
            <span className="jv-voice-line">“{line}”</span>
            <button
              className="jv-icon"
              onClick={() => void record(i)}
              disabled={!lines.length || (rec !== null && rec !== i)}
              aria-label={rec === i ? 'Parar gravação' : clips[i] ? 'Gravar de novo' : 'Gravar'}
            >
              {rec === i ? <Square size={16} /> : clips[i] ? <Check size={16} /> : <Mic size={16} />}
            </button>
            {rec === i && <small className="jv-voice-rec">● Gravando {secs.toFixed(1)} s · clique pra parar</small>}
          </li>
        ))}
      </ol>
      <div className="jv-voice-actions">
        <button className="jv-reset jv-go" onClick={() => void save()} disabled={next !== -1 || rec !== null}>
          Salvar como minha voz
        </button>
        {enrolled && <button className="jv-reset" onClick={() => void forget()}>Apagar minha voz</button>}
      </div>
      <p className="jv-voice-status" role="status">{status}</p>
    </>
  );
}
