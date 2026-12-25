import { useEffect, useState } from 'react';
import { errorText } from '../lib/brain';
import { makerHint, megabytes, wakeDelete, wakeFront, wakeGet, wakeState, wakeTurn, type Wake } from '../lib/wake';

const HEARS: Record<Wake['hears'], string> = {
  listening: 'Listening for its name.',
  waiting: 'Taking a break: the microphone is in use, or the screen is off.',
  muted: 'Android has muted the microphone. Check the microphone switch in the quick settings.',
  broken: 'The voice model doesn’t load. Switch this off, delete the model and download it again.',
  off: 'Not running. Close Ultron and open it again.',
};

/** Settings, Voice and language: "Hey Ultron" while Ultron is closed. Off until you switch it on. */
export function PhoneWake() {
  const [wake, setWake] = useState<Wake | null>(null);
  const [ask, setAsk] = useState<'get' | 'delete' | null>(null);
  const [note, setNote] = useState('');
  const look = () => wakeState().then(setWake);
  useEffect(() => {
    void look();
    const id = setInterval(() => void (document.hidden || look()), 1000); // not while Ultron is in the background
    return () => clearInterval(id);
  }, []);
  if (!wake) return null;
  const act = (what: Promise<void>) => (setNote(''), void what.catch((e) => setNote(errorText(e))).then(look));
  const flip = (on: boolean) => {
    if (!on) return setAsk('delete'), act(wakeTurn(false));
    if (wake.model !== 'ready') return setAsk('get');
    setAsk(null);
    act(wakeTurn(true, wake.screenOff));
  };
  return <WakeCard wake={wake} ask={ask} note={note} onAsk={setAsk} onFlip={flip} onAct={act} />;
}

export function WakeCard(p: {
  wake: Wake;
  ask: 'get' | 'delete' | null; // the question under the switch
  note: string;
  onAsk: (a: 'get' | 'delete' | null) => void;
  onFlip: (on: boolean) => void;
  onAct: (what: Promise<void>) => void;
}) {
  const { wake, ask } = p;
  const size = megabytes(wake.size);
  const hint = makerHint(wake.maker);
  return (
    <fieldset>
      <legend>“Hey Ultron”</legend>
      {wake.model === 'old' ? (
        <p className="jv-hint">Calling Ultron by its name while it is closed needs Android 10 or newer.</p>
      ) : (
        <>
          <div className="ps-card">
            <label className="ps-row">
              <span><b>Listen while Ultron is closed</b><small>Say “Hey Ultron” and it opens</small></span>
              <input type="checkbox" role="switch" checked={wake.on} disabled={wake.model === 'loading'} onChange={(e) => p.onFlip(e.target.checked)} />
            </label>
            {wake.on && (
              <label className="ps-row">
                <span><b>Also while the screen is off</b><small>Uses more battery</small></span>
                <input type="checkbox" role="switch" checked={wake.screenOff} onChange={(e) => p.onAct(wakeTurn(true, e.target.checked))} />
              </label>
            )}
          </div>
          {!wake.on && ask !== 'get' && wake.model !== 'loading' && (
            <p className="jv-hint">Your phone listens for the name itself: nothing is recorded or sent. A notification shows while it listens. It uses some battery.</p>
          )}
          {wake.model === 'none' && ask === 'get' && (
            <div role="group" aria-label="Download the voice model?" style={{ display: 'grid', gap: 12 }}>
              <p className="jv-hint">To know its name, Ultron needs a voice model: {size}, downloaded once from ModelScope and checked before use. Then Android asks for the microphone and notifications.</p>
              <button className="jv-reset jv-go" onClick={() => (p.onAsk(null), p.onAct(wakeGet().then(() => wakeTurn(true, wake.screenOff))))}>Download {size} and switch on</button>
              <button className="jv-reset" onClick={() => p.onAsk(null)}>Not now</button>
            </div>
          )}
          {wake.model === 'loading' && (
            <p className="jv-hint" role="status">
              <progress max={1} value={wake.done} aria-label="Voice model download" /> {Math.round(wake.done * 100)}% of {size}
            </p>
          )}
          {wake.on && (
            <>
              <p className="jv-hint" role="status">{wake.notice ? HEARS[wake.hears] : 'Ultron’s notifications are blocked, and it doesn’t listen without its notice. Allow them in Android’s settings for Ultron, then open Ultron again.'}</p>
              {!wake.opens && (
                <>
                  <p className="jv-hint">When you call, you get a notification to tap. To let Ultron open by itself, allow “Display over other apps”.</p>
                  <button className="jv-reset" onClick={() => p.onAct(wakeFront())}>Open Android settings</button>
                </>
              )}
              {hint && <p className="jv-hint">{hint}</p>}
            </>
          )}
          {!wake.on && wake.model === 'ready' && ask === 'delete' && (
            <div role="group" aria-label="Delete the voice model?" style={{ display: 'grid', gap: 12 }}>
              <p className="jv-hint">It’s off. Delete the voice model too? That frees {size}; you can download it again.</p>
              <button className="jv-reset" onClick={() => (p.onAsk(null), p.onAct(wakeDelete()))}>Delete it</button>
              <button className="jv-reset" onClick={() => p.onAsk(null)}>Keep it</button>
            </div>
          )}
          {!wake.on && wake.model === 'ready' && ask !== 'delete' && <button className="jv-reset" onClick={() => p.onAsk('delete')}>Delete the voice model ({size})</button>}
          {p.note && <p className="jv-hint" role="alert">{p.note}</p>}
        </>
      )}
    </fieldset>
  );
}
