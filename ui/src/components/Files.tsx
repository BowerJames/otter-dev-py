import { useState, type ReactNode } from "react";

import type { File } from "../api/client";

/** A scenario as it is written, comments and all. The files it names open where they are named. */
export function Files({ files }: { files: File[] }) {
  const [own] = files;
  if (!own) return <p className="problem">The file can't be read.</p>;
  return (
    <div className="source">
      <Text file={own} files={files} within={[own.path]} />
    </div>
  );
}

function Text({ file, files, within }: { file: File; files: File[]; within: string[] }) {
  const lines = file.text.replace(/\r?\n$/, "").split(/\r?\n/);
  return lines.map((line, index) => {
    const path = named(line, file);
    const opened = path !== undefined && !within.includes(path) ? files.find((each) => each.path === path) : undefined;
    return opened ? (
      <Opening key={index} line={line} path={opened.path}>
        <Text file={opened} files={files} within={[...within, opened.path]} />
      </Opening>
    ) : (
      <Line key={index} text={line} />
    );
  });
}

function Opening({ line, path, children }: { line: string; path: string; children: ReactNode }) {
  const [isOpen, setOpen] = useState(false);
  return (
    <>
      <button type="button" className="source-opening" aria-expanded={isOpen} title={path} onClick={() => setOpen(!isOpen)}>
        <Line text={line} />
      </button>
      {isOpen && (
        <div className="source-inside">
          <div className="quiet">{path}</div>
          {children}
        </div>
      )}
    </>
  );
}

/** The file that a line names after `!ref` or `action`, in any of the formats, if it is there. */
export function named(line: string, file: File): string | undefined {
  const found = /(?:!ref|\baction)["']?\s*[:=]?\s*["']?([^\s"',}\]]+)/.exec(line);
  if (!found) return undefined;
  const kind = found[0].startsWith("!ref") ? "component" : "action";
  return file.links.find((link) => link.kind === kind && link.name === found[1])?.path;
}

function Line({ text }: { text: string }) {
  const comment = /(?:^|\s)#.*$/.exec(text.replace(/"(?:[^"\\]|\\.)*"|'[^']*'/g, (quoted) => "x".repeat(quoted.length)));
  const at = comment ? comment.index : text.length;
  return (
    <span className="source-line">
      {text.slice(0, at)}
      {comment && <span className="note">{text.slice(at)}</span>}
      {text === "" && " "}
    </span>
  );
}
