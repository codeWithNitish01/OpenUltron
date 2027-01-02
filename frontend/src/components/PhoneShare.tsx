import { FileText, Link2, X } from 'lucide-react';
import { ASKS, shareName, type Shared } from '../lib/share';

/** What you shared from another app, with one-tap questions. It stays until you close it, so you can ask on. */
export function ShareCard({ shared, talked, onAsk, onClose }: { shared: Shared; talked: boolean; onAsk: (s: string) => void; onClose: () => void }) {
  const { name, from } = shareName(shared);
  return (
    <section className="ps" aria-label="Shared with Ultron">
      <style>{CSS}</style>
      <div className="ps-it">
        {shared.image ? <img src={shared.image} alt="" /> : <span className="ps-icon">{shared.kind === 'link' ? <Link2 size={22} aria-hidden /> : <FileText size={22} aria-hidden />}</span>}
        <span className="ps-name"><b>{name}</b><small>{from}</small></span>
        <button className="ph-ico" onClick={onClose} aria-label="Remove what you shared"><X size={22} /></button>
      </div>
      <div className="ps-asks">
        {ASKS[shared.kind].map(([label, question]) => <button key={label} onClick={() => onAsk(question)}>{label}</button>)}
      </div>
      {!talked && <p>Nothing is sent until you ask.</p>}
    </section>
  );
}

const CSS = `
.ph-core:has(~.ps){width:min(100vw,27dvh)} /* room for the answer */
.ps{flex:none;display:flex;flex-direction:column;gap:12px;margin:0 14px 12px;padding:12px;border:1px solid var(--edge);border-radius:26px;background:var(--glass);animation:ph-rise .42s cubic-bezier(.2,.9,.25,1)}
.ps-it{display:flex;align-items:center;gap:12px}
.ps-it img,.ps-icon{flex:none;width:52px;height:52px;border-radius:14px;object-fit:cover}
.ps-icon{display:grid;place-items:center;background:color-mix(in srgb,var(--acc) 30%,#1c0808)}
.ps-name{flex:1;min-width:0;display:flex;flex-direction:column;gap:2px;text-align:left}
.ps-name b{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;font-size:16px;font-weight:500;line-height:1.3;overflow-wrap:anywhere}
.ps-name small,.ps p{font-size:14px;color:var(--muted)}
.ps-asks{display:flex;gap:8px;overflow-x:auto;scrollbar-width:none}
.ps-asks::-webkit-scrollbar{display:none}
.ps-asks button{flex:none;height:48px;padding:0 18px;border:1px solid var(--edge);border-radius:24px;background:rgba(255,255,255,.07);color:var(--text);font:500 15px "Geist Variable",sans-serif}
.ps p{margin:0;text-align:center}
@media (max-height:520px){.ps p{display:none}}
`;
