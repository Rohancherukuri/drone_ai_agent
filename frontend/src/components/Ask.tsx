import { useEffect, useRef, useState } from "react";
import { api, type Answer } from "../lib/api";
import { useFocus } from "../lib/focus";

const STARTERS = ["What objects were in the video?", "How many times did the blue Ford F150 enter?", "What happened at midnight?", "What should I do first?"];
interface Turn { question: string; answer?: Answer; error?: string }

export function Ask({ mission }: { mission: string }) {
  const { goTo } = useFocus();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [session] = useState(() => Math.random().toString(36).slice(2)); // lets the server follow "and then?"
  const list = useRef<HTMLDivElement>(null);
  const newest = turns[turns.length - 1];
  const waiting = Boolean(newest && !newest.answer && !newest.error);
  useEffect(() => { list.current?.scrollTo({ top: list.current.scrollHeight }); }, [turns]);

  const ask = async (question: string) => {
    if (!question.trim() || waiting) return;
    setText("");
    setTurns((t) => [...t, { question }]);
    const result: Partial<Turn> = await api.ask(mission, question, session).then((answer) => ({ answer }), (e: Error) => ({ error: e.message }));
    setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { ...x, ...result } : x)));
  };

  return (
    <div className="ask">
      <div className="turns" ref={list} aria-live="polite">
        {!turns.length && <div className="starters"><p className="muted">Ask about anything in this footage.</p>{STARTERS.map((s) => <button key={s} onClick={() => ask(s)}>{s}</button>)}</div>}
        {turns.map((t, i) => (
          <article key={i}>
            <h3>{t.question}</h3>
            {t.answer ? <>
              <p>{t.answer.text}</p>
              {t.answer.frames.length > 0 && <div className="strip">{t.answer.frames.slice(0, 6).map((f) => <button key={f} onClick={() => goTo(f)} title={`Go to frame ${f}`}><img src={api.image(mission, f)} alt={`Frame ${f}`} loading="lazy" onError={(e) => { e.currentTarget.style.visibility = "hidden"; }} /></button>)}</div>}
              <small className="muted">{t.answer.by === "index" ? "From the index, without a language model" : `By ${t.answer.by}`}</small>
            </> : t.error ? <p className="caution" role="alert">{t.error}</p> : <p className="muted">Looking through the footage…</p>}
          </article>
        ))}
      </div>
      <form onSubmit={(e) => { e.preventDefault(); ask(text); }}>
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Ask a question" aria-label="Ask a question" maxLength={500} />
        <button className="primary" disabled={!text.trim() || waiting}>Ask</button>
      </form>
    </div>
  );
}
