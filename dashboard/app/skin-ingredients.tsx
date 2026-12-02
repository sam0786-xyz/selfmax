"use client";

import { useState } from "react";

// Mirror Explanation and IngredientView in app/skin/ingredients.py.
type Explanation = {
  name: string;
  group: string;
  what: string;
  how_to_use: string;
  cautions: string;
  evidence: "strong" | "moderate" | "limited";
  source: "guide" | "gemini";
  model: string | null;
};
type Ingredient = { ingredient: string; products: string[]; explanation: Explanation | null };

// Loads when opened, so it always reflects the current products.
export function Ingredients() {
  const [items, setItems] = useState<Ingredient[] | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  async function load() {
    const response = await fetch("/v1/skin/ingredients", { credentials: "same-origin" }).catch(() => null);
    if (response?.ok) setItems(await response.json());
    else setError("Ingredients are unavailable right now.");
  }

  async function explain(ingredient: string) {
    setBusy(ingredient);
    setError("");
    const response = await fetch("/v1/skin/ingredients/explain", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ingredient }),
    }).catch(() => null);
    if (response?.ok) await load();
    else setError((response && (await response.json().catch(() => ({}))).message) || "Could not explain that. Try again.");
    setBusy("");
  }

  return (
    <details onToggle={(e) => (e.currentTarget as HTMLDetailsElement).open && load()}>
      <summary>Ingredients</summary>
      {items?.length === 0 && <p className="muted small">Add key ingredients to your products to see what they do.</p>}
      {items?.map((item) => (
        <div key={item.ingredient} className="workout">
          {item.explanation ? (
            <details>
              <summary className="small">
                <strong>{item.ingredient}</strong>
                <span className="muted">
                  {" "}
                  · {item.explanation.source === "guide" ? item.explanation.name : item.explanation.group} · evidence {item.explanation.evidence}
                </span>
              </summary>
              <div className="stack small">
                <span>{item.explanation.what}</span>
                <span>
                  <span className="muted">How to use: </span>
                  {item.explanation.how_to_use}
                </span>
                <span>
                  <span className="muted">Cautions: </span>
                  {item.explanation.cautions}
                </span>
                <span className="muted">
                  In {item.products.join(", ")} · {item.explanation.source === "guide" ? "built-in guide" : `explained by ${item.explanation.model ?? "Gemini"}`}
                </span>
              </div>
            </details>
          ) : (
            <div className="workout-head">
              <span className="small">
                <strong>{item.ingredient}</strong>
                <span className="muted"> · in {item.products.join(", ")}</span>
              </span>
              <button type="button" className="link quiet" disabled={busy !== ""} onClick={() => explain(item.ingredient)}>
                {busy === item.ingredient ? "Explaining…" : "Explain"}
              </button>
            </div>
          )}
        </div>
      ))}
      {items && items.some((item) => !item.explanation) && (
        <p className="muted small">&quot;Explain&quot; sends only the ingredient&apos;s name to Gemini; the answer is saved.</p>
      )}
      {error && <p className="error">{error}</p>}
      {items && items.length > 0 && <p className="muted small">General information, not medical advice.</p>}
    </details>
  );
}
