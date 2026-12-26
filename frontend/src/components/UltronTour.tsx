import { useEffect, useRef, useState } from 'react';
import { Check, Mic, Square } from 'lucide-react';
import { authHeaders } from '../lib/api';
import { tr } from '../lib/tr';
import { Rich } from './Rich';

/** First-run tour of the Ultron window; step VOICE records the owner's voiceprint. */
export const VOICE = 4;
const MAX_MS = 10000;

type Clip = { blob: Blob; secs: number };
type Voice = { lines: string[]; enrolled: boolean } | null;

// What Ultron can do, grouped, with something to say for each (matches its tools).
const SKILLS: Array<[string, string, string]> = [
  ['Everyday', 'Weather, web search, news, reminders, your Google Calendar, a morning brief', '“Ultron, remind me at 6 to call mom”'],
  ['Mail', 'Reads your unread Gmail and drafts replies; nothing is sent until you say yes', '“Ultron, any new email?”'],
  ['Your PC', 'Opens and closes apps and sites, finds and moves files, music and volume, brightness, lock, sleep, startup apps, clean temp files', '“Ultron, open Spotify and turn the volume up”'],
  ['Screen and browser', 'Reads what is on your screen, drives a browser (open, click, type, read pages)', '“Ultron, what is on my screen?”'],
  ['System', 'Live CPU, memory, graphics and app usage; a full system check scored in percent', '“Ultron, system check please”'],
  ['Memory', 'Remembers facts you tell it, recalls or forgets them', '“Ultron, remember I live in Pune”'],
  ['Itself', 'Runs its own regression tests, checks the health of your PC, and restarts itself', '“Ultron, run a self test”'],
  ['Security', 'Bug-bounty recon on programs you are authorized for, with findings and a report', '“Ultron, start a bug bounty on example.com”'],
  ['Your voice', 'Answers only your voice once it has learned it. Reset it any time in Settings', '“Ultron, learn my voice” · “forget my voice”'],
];

/** Asks the server for the voice state until it answers: the window can open before the
 *  server does (#219). Each failure is reported. Returns a function that stops asking. */
export function loadVoice(onOk: (v: NonNullable<Voice>) => void, onErr: (why: string) => void, retryMs = 2000) {
  let timer = 0;
  let gone = false;
  const load = () =>
    fetch('/v1/ultron/voice', { headers: authHeaders() })
      .then(async (r) => {
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `error ${r.status}`);
        return r.json();
      })
      .then((v) => !gone && onOk(v))
      .catch((e) => {
        if (gone) return;
        onErr((e as Error).message);
        timer = window.setTimeout(load, retryMs);
      });
  void load();
  return () => {
    gone = true;
    clearTimeout(timer);
  };
}

export function UltronTour({ start, onClose }: { start: number; onClose: () => void }) {
  const [step, setStep] = useState(start);
  const [voice, setVoice] = useState<Voice>(null);
  const [voiceErr, setVoiceErr] = useState('');
  useEffect(() => loadVoice((v) => (setVoice(v), setVoiceErr('')), setVoiceErr), []);
  const steps = ['Welcome', 'Talking', 'What I can do', 'Your screen', 'Your voice', 'Ready'];
  const last = step === steps.length - 1;
  // Skipping or finishing without a voiceprint still asks for one (it's what keeps
  // Ultron from obeying its own voice, videos and other people). "Later" on that step closes.
  const close = () => (voice && !voice.enrolled && step !== VOICE ? setStep(VOICE) : onClose());
  return (
    <div className="jv-scrim jv-tour-scrim">
      <section className="jv-panel jv-tour" role="dialog" aria-modal="true" aria-label={tr('Setup: {step}', { step: tr(steps[step]) })}>
        <div className="jv-tour-dots" aria-hidden>
          {steps.map((s, i) => <span key={s} className={i === step ? 'on' : i < step ? 'done' : ''} />)}
        </div>
        <small className="jv-tour-count">{tr('Step {n} of {total}', { n: step + 1, total: steps.length })} · {tr(steps[step])}</small>
        {step === 0 && (
          <>
            <h2>{tr("I'm Ultron")}</h2>
            <p>{tr('Your assistant on this PC. I answer questions, run your PC, read your mail, set reminders and check on your system, all by voice.')}</p>
            <p>{tr('This quick setup shows you around and learns your voice, so I only take orders from you. It takes about a minute.')}</p>
          </>
        )}
        {step === 1 && (
          <>
            <h2>{tr('Talking to me')}</h2>
            <ul>
              <li><Rich text={tr('Start with **“Ultron”**, then ask. For a minute after I answer, just keep talking.')} /></li>
              <li><Rich text={tr('Press `Space`, click the orb, or toggle **Hands-free** to listen without pressing a button.')} /></li>
              <li><Rich text={tr('Talk over me, or say **“stop”**, to cut me off.')} /></li>
              <li>{tr('Prefer typing? Use the box at the bottom.')}</li>
              <li><Rich text={tr('Anything that sends, deletes, pays or posts waits for your **“yes”**.')} /></li>
            </ul>
          </>
        )}
        {step === 2 && (
          <>
            <h2>{tr('What I can do')}</h2>
            <dl className="jv-skills">
              {SKILLS.map(([name, what, ex]) => (
                <div key={name}>
                  <dt>{tr(name)}</dt>
                  <dd>{tr(what)}<small>{tr(ex)}</small></dd>
                </div>
              ))}
            </dl>
          </>
        )}
        {step === 3 && (
          <>
            <h2>{tr('Your screen')}</h2>
            <ul>
              <li><Rich text={tr('**Left:** the transcript of what we said.')} /></li>
              <li><Rich text={tr("**Right:** System (CPU, memory, graphics, brain speed), Now (what I'm doing) and Self test.")} /></li>
              <li>{tr("Click a card's title to fold it away.")}</li>
              <li><Rich text={tr('**Top right:** everything I did, and Settings. Settings can reset your voice and replay this tour.')} /></li>
            </ul>
          </>
        )}
        {step === VOICE && <VoiceSetup voice={voice} setVoice={setVoice} loadErr={voiceErr} />}
        {last && (
          <>
            <h2>{tr("You're set")}</h2>
            <p>{tr('Try saying:')}</p>
            <ul>
              <li>{tr("“Ultron, what's the weather?”")}</li>
              <li>{tr('“Ultron, system check please.”')}</li>
              <li>{tr('“Ultron, remind me in ten minutes to stretch.”')}</li>
            </ul>
            <p><Rich text={tr('Press `Space` or turn on **Hands-free** below the orb to start listening.')} /></p>
          </>
        )}
        <footer className="jv-tour-foot">
          {!last && <button className="jv-reset" onClick={step === VOICE ? onClose : close}>{step === VOICE ? tr('Later') : tr('Skip setup')}</button>}
          <span />
          {step > 0 && <button className="jv-reset" onClick={() => setStep(step - 1)}>{tr('Back')}</button>}
          <button className="jv-reset jv-go" onClick={() => (last ? close() : setStep(step + 1))} autoFocus>
            {last ? tr('Finish') : tr('Next')}
          </button>
        </footer>
      </section>
    </div>
  );
}

/** The read-aloud lines and a record button each. While the server has not answered
 *  yet, say so: three bare "…" boxes read as broken setup (issue #219). */
export function VoiceLines({
  lines, loadErr, clips, rec, secs, onRecord,
}: {
  lines: string[]; loadErr: string; clips: (Clip | null)[]; rec: number | null;
  secs: number; onRecord: (i: number) => void;
}) {
  if (!lines.length) {
    return (
      <p className="jv-voice-wait" role="status">
        {loadErr
          ? tr("I can't reach my server yet ({error}), so the sentences aren't here. Trying again every 2 seconds.", { error: loadErr })
          : tr('Fetching the sentences to read…')}
      </p>
    );
  }
  const next = clips.findIndex((c) => !c);
  return (
    <ol className="jv-voice">
      {lines.map((line, i) => (
        <li key={i} className={rec === i ? 'rec' : clips[i] ? 'ok' : i === next ? 'next' : ''}>
          <span className="jv-voice-line">“{line}”</span>
          <button
            className="jv-icon"
            onClick={() => onRecord(i)}
            disabled={rec !== null && rec !== i}
            aria-label={rec === i ? tr('Stop recording') : clips[i] ? tr('Record again') : tr('Record')}
          >
            {rec === i ? <Square size={16} /> : clips[i] ? <Check size={16} /> : <Mic size={16} />}
          </button>
          {rec === i && <small className="jv-voice-rec">{tr('● Recording {s} s · click to stop', { s: secs.toFixed(1) })}</small>}
        </li>
      ))}
    </ol>
  );
}

function VoiceSetup({ voice, setVoice, loadErr }: { voice: Voice; setVoice: (v: Voice) => void; loadErr: string }) {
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
        if (s < 1.5) return setStatus(tr('That was too short. Press record, read the whole sentence, then stop.'));
        setClips((c) => c.map((x, j) => (j === i ? { blob: new Blob(parts, { type: r.mimeType }), secs: s } : x)));
      };
      r.start();
      const timer = window.setInterval(() => {
        const ms = performance.now() - t0;
        setSecs(ms / 1000);
        if (ms > MAX_MS) r.stop();
      }, 100);
      recRef.current = { r, stream, t0, timer };
      setSecs(0);
      setRec(i);
    } catch (e) {
      setStatus(tr('Microphone unavailable: {error}', { error: (e as Error).message }));
    }
  };

  const save = async () => {
    const form = new FormData();
    clips.forEach((c, i) => c && form.append(`clip${i}`, c.blob, `clip${i}.webm`));
    setStatus(tr('Learning your voice…'));
    try {
      const r = await fetch('/v1/ultron/voice', { method: 'POST', headers: authHeaders(), body: form });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || `error ${r.status}`);
      setEnrolled(true);
      setClips([null, null, null]);
      setStatus(tr('Done. From now on I only take orders from your voice.'));
    } catch (e) {
      setStatus(tr("Couldn't save it: {error}", { error: (e as Error).message }));
    }
  };

  const forget = async () => {
    await fetch('/v1/ultron/voice', { method: 'DELETE', headers: authHeaders() }).catch(() => undefined);
    setEnrolled(false);
    setStatus(tr('Forgotten. I answer any voice until you record again.'));
  };

  const next = clips.findIndex((c) => !c);
  return (
    <>
      <h2>{tr('Your voice')}</h2>
      <p>
        {enrolled
          ? tr('I already know your voice. Record again to replace it.')
          : tr('Read each sentence out loud in your normal voice. I use them to tell you apart from my own voice, videos and other people.')}
      </p>
      <VoiceLines
        lines={lines}
        loadErr={loadErr}
        clips={clips}
        rec={rec}
        secs={secs}
        onRecord={(i) => void record(i)}
      />
      <div className="jv-voice-actions">
        <button
          className="jv-reset jv-go"
          onClick={() => void save()}
          disabled={!lines.length || next !== -1 || rec !== null}
        >
          {tr('Save as my voice')}
        </button>
        {enrolled && <button className="jv-reset" onClick={() => void forget()}>{tr('Reset my voice')}</button>}
      </div>
      <p className="jv-voice-status" role="status">
        {status}
      </p>
    </>
  );
}
