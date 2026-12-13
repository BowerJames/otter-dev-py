import { useState, type KeyboardEvent, type ReactNode } from "react";

import { Exact } from "../api/exact";
import { shortName } from "../parts";
import { count } from "../words";
import { PartLink } from "./PartLink";

/** How many entries of a list or mapping, and characters of a string, are drawn before asking. */
const ENTRIES = 100;
const CHARACTERS = 2000;
/** How many characters fit on a line, and are shown of something folded. */
const LINE = 60;
const PEEK = 160;

interface Props {
  value: unknown;
  /** Draw one-key mappings such as {"!id": ...} as the tags they stand for. Only in a setup. */
  tags?: boolean;
  /** How many levels are open to begin with. */
  open?: number;
}

/** Any JSON value, always as text. What doesn't fit on a line can be folded, and shows its start. */
export function Value({ value, tags = false, open = 1 }: Props): ReactNode {
  if (typeof value === "string") return <Text text={value} />;
  if (!isNested(value)) {
    return <span className={`v-${value === null ? "null" : typeof value === "boolean" ? "boolean" : "number"}`}>{String(value)}</span>;
  }
  const tag = tags && asTag(value);
  if (tag) return <Tag name={tag[0]} value={tag[1]} open={open} />;
  const entries = Object.entries(value);
  const isList = Array.isArray(value);
  if (entries.length === 0) return <span className="v-mark">{isList ? "[]" : "{}"}</span>;
  if (fits(value, tags)) return <Inline entries={entries} isList={isList} tags={tags} />;
  return (
    <Folding open={open > 0} label={count(entries.length, isList ? "item" : "field")} peek={peek(value, tags)}>
      <Entries entries={entries} isList={isList} tags={tags} open={open - 1} />
    </Folding>
  );
}

/** Each entry on a line of its own, named: the fields of something. */
export function Fields({ of, tags = false, open = 1 }: { of: object; tags?: boolean; open?: number }) {
  return <Entries entries={Object.entries(of)} isList={false} tags={tags} open={open} />;
}

function Entries({ entries, isList, tags, open }: { entries: [string, unknown][]; isList: boolean; tags: boolean; open: number }) {
  const [shown, setShown] = useState(ENTRIES);
  return (
    <>
      {entries.slice(0, shown).map(([key, item]) => (
        <div className="v-entry" key={key}>
          <span className={isList ? "v-index" : "v-key"}>{key}</span>
          <Value value={item} tags={tags} open={open} />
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

function Folding({ open, label, peek, children }: { open: boolean; label: ReactNode; peek?: string; children: ReactNode }) {
  const [isOpen, setOpen] = useState(open);
  const press = (event: KeyboardEvent) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    setOpen(!isOpen);
  };
  // Not a <button>: that is a box, which a long preview can't flow out of onto the next line.
  return (
    <span>
      <span role="button" tabIndex={0} className="v-fold" aria-expanded={isOpen} onClick={() => setOpen(!isOpen)} onKeyDown={press}>
        {isOpen || peek === undefined ? label : <span className="v-peek">{peek}</span>}
      </span>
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
  if (text.length > LINE || (text.includes("\n") && text.trim() !== "")) return false;
  return text.trim() !== text || text === "" || text === "null" || text === "true" || text === "false" || !Number.isNaN(Number(text));
}

function Tag({ name, value, open }: { name: string; value: unknown; open: number }) {
  if (name === "!id") return <PartLink id={String(value)}>→ {String(value)}</PartLink>;
  if (name !== "!component") {
    return (
      <span className="v-tag">
        {name} <b>{String(value)}</b>
      </span>
    );
  }
  const { factory, config, file, note } = value as { factory: string; config: object; file?: string; note?: string };
  const label = (
    <>
      <b className="code" title={factory}>
        {shortName(factory)}
      </b>
      {file !== undefined && <span className="file">{file}</span>}
    </>
  );
  const noted = note !== undefined && <div className="note">{note}</div>;
  if (Object.keys(config).length === 0) {
    return (
      <span>
        {label}
        {noted}
      </span>
    );
  }
  return (
    <Folding open={open > 0} label={label}>
      {noted}
      <Fields of={config} tags open={open - 1} />
    </Folding>
  );
}

const TAGS = new Set(["!component", "!id", "!env", "!secret"]);

function asTag(value: object): [string, unknown] | null {
  const entries = Object.entries(value);
  const [only] = entries;
  return entries.length === 1 && only && TAGS.has(only[0]) ? only : null;
}

const isNested = (value: unknown): value is object => value !== null && typeof value === "object" && !(value instanceof Exact);

/** Whether a list or mapping is short and plain enough for one line. */
function fits(value: object, tags: boolean): boolean {
  let room = LINE;
  for (const [key, item] of Object.entries(value)) {
    const tag = tags && isNested(item) ? asTag(item) : null;
    if ((isNested(item) && (tag === null || tag[0] === "!component")) || (typeof item === "string" && item.includes("\n"))) return false;
    room -= (Array.isArray(value) ? 0 : key.length + 2) + String(tag ? tag[1] : item).length + 2;
    if (room < 0) return false;
  }
  return true;
}

function Inline({ entries, isList, tags }: { entries: [string, unknown][]; isList: boolean; tags: boolean }) {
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

/** The start of a value on one line, as it is written. Only as much is looked at as is shown. */
export function peek(value: unknown, tags = false): string {
  let text = "";
  const add = (item: unknown): void => {
    if (text.length > PEEK) return;
    if (!isNested(item)) {
      text += typeof item === "string" ? JSON.stringify(item.slice(0, PEEK)) : String(item);
      return;
    }
    const tag = tags && asTag(item);
    if (tag) {
      const [name, inner] = tag;
      if (name === "!component") {
        const { factory, config } = inner as { factory: string; config: object };
        text += `${shortName(factory)} `;
        add(config);
      } else {
        text += name === "!id" ? `→ ${String(inner)}` : `${name} ${String(inner)}`;
      }
      return;
    }
    const isList = Array.isArray(item);
    text += isList ? "[" : "{";
    let isFirst = true;
    for (const key in item) {
      if (text.length > PEEK) return;
      text += `${isFirst ? "" : ", "}${isList ? "" : `${key}: `}`;
      isFirst = false;
      add((item as Record<string, unknown>)[key]);
    }
    text += isList ? "]" : "}";
  };
  add(value);
  return text.length > PEEK ? `${text.slice(0, PEEK)} …` : text;
}
