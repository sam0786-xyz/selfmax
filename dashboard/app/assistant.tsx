"use client";

import { useEffect, useRef, useState } from "react";
import { destinations, planCommand, Reply } from "./commands";
import { Icon } from "./ui";

type Dictation = {
  lang: string;
  start: () => void;
  abort: () => void;
  onresult: (e: { results: { transcript: string }[][] }) => void;
  onerror: () => void;
  onend: () => void;
};

const examples = [
  "Summarize my day",
  "How many calories did I eat?",
  "Repeat last meal",
  "I ate 2 rotis and dal",
  "I walked for 30 minutes",
  "Log barbell bench press 40 kg 3 sets of 10",
  "Log weight 72 kg",
  "Log recovery 82",
  "Start my workout",
  "Morning skincare done",
  "Create a learning goal Spanish",
  "Log 25 minutes on Spanish",
  "When is my card due?",
  "Mark rent bill paid",
  "I gave back ₹500 to Dad",
  "I sold 2 TCS at 3500",
  "Set protein target to 120 g",
  "Set workout duration to 45 minutes",
  "Weekly summary",
];

export function Assistant({ changed }: { changed: () => void }) {
  const [input, setInput] = useState("");
  const [reply, show] = useState<Reply | null>(null);
  const [busy, setBusy] = useState(false);
  const [listening, listen] = useState(false);
  const mic = useRef<Dictation | null>(null);
  const field = useRef<HTMLInputElement>(null);
  const [expanded, expand] = useState(false);
  useEffect(
    () => () => {
      mic.current?.abort();
      mic.current = null;
    },
    [],
  );

  function dictate() {
    if (mic.current) {
      mic.current.abort();
      return;
    }
    const w = window as Window & { SpeechRecognition?: new () => Dictation; webkitSpeechRecognition?: new () => Dictation };
    const Speech = w.SpeechRecognition || w.webkitSpeechRecognition;
    const unavailable = () => show({ title: "Voice input unavailable. Type or use your keyboard’s dictation." });
    if (!Speech) return unavailable();
    if (!confirm("Your browser may send speech to its voice provider. Start dictation?")) return;
    const session = new Speech();
    mic.current = session;
    show(null);
    session.lang = "en-IN";
    session.onresult = (e) => {
      setInput(e.results[0][0].transcript);
      field.current?.focus();
    };
    session.onerror = unavailable;
    session.onend = () => {
      mic.current = null;
      listen(false);
    };
    try {
      listen(true);
      session.start();
    } catch {
      session.onend();
      unavailable();
    }
  }

  async function run(action: () => Promise<Reply>) {
    if (busy || listening) return;
    setBusy(true);
    expand(false);
    try {
      const result = await action();
      if (result.navigate && result.section && field.current) {
        setInput("");
        show(null);
        location.hash = result.section;
      } else show(result);
    } catch (e) {
      show({
        title: (e as Error).message,
        detail: reply?.save ? "Check the section before trying again." : undefined,
        section: reply?.section,
      });
    } finally {
      setBusy(false);
    }
  }

  function ask(text: string) {
    if (!text.trim()) return;
    setInput(text);
    run(() => planCommand(text));
  }
  const destination = destinations.find(([, path]) => path !== "today" && path === reply?.section);
  return (
    <section className="wide assistant" aria-label="Selfmax assistant">
      <form
        className="ask"
        onSubmit={(e) => {
          e.preventDefault();
          ask(input);
        }}
      >
        <input
          aria-label="Ask Selfmax"
          autoComplete="off"
          maxLength={500}
          placeholder={listening ? "Listening…" : "Ask Selfmax or open a tab"}
          value={input}
          ref={field}
          disabled={busy}
          readOnly={listening}
          onChange={(e) => {
            setInput(e.target.value);
            show(null);
          }}
        />
        <button
          className="voice"
          aria-pressed={listening}
          aria-label={listening ? "Stop dictation" : "Dictate a request"}
          type="button"
          disabled={busy}
          onClick={dictate}
        >
          <Icon name="mic" />
        </button>
        <button aria-label="Send request" disabled={busy || listening || !input.trim()}>
          <Icon name="send" />
        </button>
      </form>
      <div className="assistant-links">
        {["My day", "Log meal", "Recovery"].map((label, i) => (
          <button
            type="button"
            className="link"
            disabled={busy || listening}
            key={label}
            onClick={() => ask([examples[0], "Open meals", "Open recovery"][i])}
          >
            {label}
          </button>
        ))}
        <button className="link quiet" type="button" aria-expanded={expanded} onClick={() => expand(!expanded)}>
          {expanded ? "Close" : "All actions"}
        </button>
      </div>
      {expanded && (
        <div className="stack">
          <span className="label">Go to</span>
          <div className="chips">
            {destinations
              .filter(([, path]) => !path.includes("/"))
              .map(([name, path]) => (
                <a className="chip" key={path} href={"#" + path}>
                  {name}
                </a>
              ))}
          </div>
          <span className="label">Body and money shortcuts</span>
          <div className="chips">
            {destinations
              .filter(([, path]) => path.includes("/"))
              .map(([name, path]) => (
                <a className="chip" key={path} href={"#" + path}>
                  {name}
                </a>
              ))}
            <a className="chip" href="/v1/finance/cfo" target="_blank" rel="noreferrer">
              Personal CFO ↗
            </a>
          </div>
          <span className="label">Try a request · review changes before saving</span>
          <div className="chips">
            {examples.map((example) => (
              <button
                className="chip"
                key={example}
                disabled={busy || listening}
                onClick={() => {
                  setInput(example);
                  show(null);
                  field.current?.focus();
                  expand(false);
                }}
              >
                {example}
              </button>
            ))}
          </div>
        </div>
      )}
      <div aria-live="polite">
        {busy ? (
          <p>Working…</p>
        ) : (
          reply && (
            <div className="stack assistant-answer">
              <strong>{reply.title}</strong>
              {reply.detail && <p className="muted small">{reply.detail}</p>}
              {reply.choices?.map((c) => (
                <button key={c.title} className="secondary" onClick={() => show(c)}>
                  {c.title}
                </button>
              ))}
              {reply.cfo && (
                <a className="text-link" href="/v1/finance/cfo" target="_blank" rel="noreferrer">
                  Open Personal CFO ↗
                </a>
              )}
              {reply.next && <button onClick={() => run(reply.next!)}>Estimate meal</button>}
              {reply.save && (
                <button
                  onClick={() =>
                    run(async () => {
                      await reply.save!();
                      changed();
                      setInput("");
                      return { title: "Saved · " + reply.title, section: reply.section };
                    })
                  }
                >
                  Confirm and save
                </button>
              )}
              <div className="section-head">
                {destination && (
                  <a className="text-link" href={"#" + destination[1]}>
                    Open {destination[0]}
                  </a>
                )}
                <button
                  className="link quiet"
                  onClick={() => {
                    show(null);
                    setInput("");
                  }}
                >
                  {reply.save || reply.choices || reply.next ? "Cancel" : "Dismiss"}
                </button>
              </div>
            </div>
          )
        )}
      </div>
    </section>
  );
}
