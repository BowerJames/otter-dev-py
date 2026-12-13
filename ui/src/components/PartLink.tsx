import type { MouseEvent, ReactNode } from "react";

/**
 * Everything about the part `id` is marked with `data-part`, wherever it is. Pointing at one lights up
 * the others. That is done to the page directly: it changes too often, and too much, to draw again.
 */
function light(id: string, on: boolean) {
  for (const found of document.querySelectorAll(`[data-part="${CSS.escape(id)}"]`)) found.classList.toggle("lit", on);
}

export const pointing = (id: string) => ({
  "data-part": id,
  onMouseEnter: () => light(id, true),
  onMouseLeave: () => light(id, false),
});

export const placeOf = (id: string): string => `part-${id}`;

/** A part's name, leading to where it is described. */
export function PartLink({ id, children }: { id: string; children?: ReactNode }) {
  const go = (event: MouseEvent) => {
    event.preventDefault(); // it can be inside something that folds
    const place = document.getElementById(placeOf(id));
    if (!place) return;
    if (place instanceof HTMLDetailsElement) place.open = true;
    place.scrollIntoView({ block: "nearest", behavior: "smooth" });
    place.classList.remove("found");
    requestAnimationFrame(() => place.classList.add("found"));
  };
  return (
    <button type="button" className="part-link" {...pointing(id)} onFocus={() => light(id, true)} onBlur={() => light(id, false)} onClick={go}>
      {children ?? id}
    </button>
  );
}
