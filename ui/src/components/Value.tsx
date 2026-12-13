import { useState, type ReactNode } from "react";

import { Exact } from "../api/exact";
import { count } from "../words";

/** How many entries of a list or mapping, and characters of a string, are drawn before asking. */
const ENTRIES = 100;
const CHARACTERS = 2000;
const ROOM = 60;

interface Props {
  value: unknown;
  /** Draw one-key mappings such as {"!id": ...} as the tags they stand for. Only in a setup. */
  tags?: boolean;
  /** How many levels are open to begin with. */
  open?: number;
}

/** Any JSON value, always as text. What doesn't fit on a line can be folded. */
export function Value({ value, tags = false, open = 2 }: Props): ReactNode {
  if (typeof value === "string") return <Text text={value} />;
  if (value === null || typeof value !== "object" || value instanceof Exact) {
    return <span className={`v-${value === null ? "null" : typeof value === "boolean" ? "boolean" : "number"}`}>{String(value)}</span>;
  }
  if (tags) {
    const tag = asTag(value);
    if (tag) return <Tag name={tag[0]} value={tag[1]} open={open} />;
  }
  const entries = Object.entries(value);
  const isList = Array.isArray(value);
  if (entries.length === 0) return <span className="v-mark">{isList ? "[]" : "{}"}</span>;
  const line = inline(value, tags);
  if (line !== null) return line;
  return (
    <Folding open={open > 0} label={isList ? `[${entries.length}]` : `{${entries.length}}`}>
      <Entries entries={entries} isList={isList} tags={tags} open={open - 1} />
    </Folding>
  );
}

function Entries({ entries, isList, tags, open }: { entries: [string, unknown][]; isList: boolean; tags: boolean; open: number }) {
  const [shown, setShown] = useState(ENTRIES);
  return (
    <>
      {entries.slice(0, shown).map(([key, item]) => (
        <div className="v-entry" key={key}>
          <span className={isList ? "v-index" : "v-key"}>{key}</span> <Value value={item} tags={tags} open={open} />
        </div>
      ))}
      {entries.length > shown && (
        <button type="button" className="link" onClick={() => setShown(shown + 10 * ENTRIES)}>
          show more ({count(entries.length - shown, "other")})
        </button>
      )}
    </>
  );
}

function Folding({ open, label, children }: { open: boolean; label: ReactNode; children: ReactNode }) {
  const [isOpen, setOpen] = useState(open);
  return (
    <span className="v-folding">
      <button type="button" className="v-fold" aria-expanded={isOpen} onClick={() => setOpen(!isOpen)}>
        {label}
      </button>
      {isOpen && <div className="v-inside">{children}</div>}
    </span>
  );
}

function Text({ text }: { text: string }) {
  const [whole, setWhole] = useState(false);
  const shown = whole || text.length <= CHARACTERS ? text : text.slice(0, CHARACTERS);
  return (
    <span className={text.includes("\n") ? "v-string v-block" : "v-string"}>
      {isMistakable(text) ? JSON.stringify(text) : shown}
      {shown !== text && (
        <button type="button" className="link" onClick={() => setWhole(true)}>
          … show all ({count(text.length, "character")})
        </button>
      )}
    </span>
  );
}

/** Whether a string, without quotes, would look like another value or like nothing. */
function isMistakable(text: string): boolean {
  if (text.length > ROOM || (text.includes("\n") && text.trim() !== "")) return false;
  return text.trim() !== text || text === "" || text === "null" || text === "true" || text === "false" || !Number.isNaN(Number(text));
}

function Tag({ name, value, open }: { name: string; value: unknown; open: number }) {
  if (name !== "!component") {
    return (
      <span className="v-tag">
        {name} <b>{String(value)}</b>
      </span>
    );
  }
  const { factory, config, file } = value as { factory: string; config: Record<string, unknown>; file?: string };
  const label = (
    <>
      <span className="v-tag">!component</span> <span className="factory">{factory}</span>
      {file !== undefined && <span className="file"> {file}</span>}
    </>
  );
  const entries = Object.entries(config);
  if (entries.length === 0) return <span>{label}</span>;
  return (
    <Folding open={open > 0} label={label}>
      <Entries entries={entries} isList={false} tags open={open - 1} />
    </Folding>
  );
}

const TAGS = new Set(["!component", "!id", "!env", "!secret"]);

function asTag(value: object): [string, unknown] | null {
  const entries = Object.entries(value);
  const [only] = entries;
  return entries.length === 1 && only && TAGS.has(only[0]) ? only : null;
}

/** A short list or mapping of plain values, on one line; null if it doesn't fit. */
function inline(value: object, tags: boolean): ReactNode {
  const isList = Array.isArray(value);
  const entries = Object.entries(value);
  let room = ROOM;
  for (const [key, item] of entries) {
    const isPlain = item === null || typeof item !== "object" || item instanceof Exact || (tags && asTag(item)?.[0].startsWith("!component") === false);
    if (!isPlain || (typeof item === "string" && item.includes("\n"))) return null;
    room -= (isList ? 0 : key.length + 2) + (item !== null && typeof item === "object" && !(item instanceof Exact) ? JSON.stringify(item).length : String(item).length) + 2;
    if (room < 0) return null;
  }
  return (
    <span>
      <span className="v-mark">{isList ? "[" : "{"}</span>
      {entries.map(([key, item], index) => (
        <span key={key}>
          {index > 0 && <span className="v-mark">, </span>}
          {!isList && <span className="v-key">{key}: </span>}
          {typeof item === "string" ? <span className="v-string">{JSON.stringify(item)}</span> : <Value value={item} tags={tags} />}
        </span>
      ))}
      <span className="v-mark">{isList ? "]" : "}"}</span>
    </span>
  );
}
