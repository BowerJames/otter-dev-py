/** A number that JavaScript can't hold or would write differently, such as a long id or 1.0. */
export class Exact {
  constructor(readonly text: string) {}
  valueOf(): number {
    return Number(this.text);
  }
  toString(): string {
    return this.text;
  }
}

/**
 * JSON.parse, but values show as the run file has them: a number whose text JavaScript would change
 * becomes an Exact. Fields that are numbers to the page can be one too; take `Number()` of them.
 */
export function parse(text: string): unknown {
  const revive = (_key: string, value: unknown, context?: { source?: string }): unknown =>
    typeof value === "number" && context?.source !== undefined && String(value) !== context.source
      ? new Exact(context.source)
      : value;
  return JSON.parse(text, revive as (key: string, value: unknown) => unknown);
}
