import type { Setup, SetupComponent } from "./api/client";

export interface Part extends SetupComponent {
  usedBy: string[];
  /** The numbers of the steps that act on it, from 1. */
  steps: number[];
  /** Whether nothing uses it: it is what the others are there for. */
  isMain: boolean;
}

/** The components in reading order: the main ones first, and each after everything that uses it. Otherwise as they come. */
export function parts(setup: Setup): Part[] {
  const usedBy = new Map<string, string[]>(setup.components.map(({ id }) => [id, []]));
  for (const { id, uses } of setup.components) for (const used of uses) usedBy.get(used)?.push(id);
  const depths = new Map<string, number>();
  const depth = (id: string): number => {
    const known = depths.get(id);
    if (known !== undefined) return known;
    const found = Math.max(-1, ...(usedBy.get(id) ?? []).map(depth)) + 1; // nothing uses itself, by way of others or not
    depths.set(id, found);
    return found;
  };
  return setup.components
    .map((component) => ({
      ...component,
      usedBy: usedBy.get(component.id) ?? [],
      steps: setup.actions.flatMap(({ target }, index) => (target === component.id ? [index + 1] : [])),
      isMain: depth(component.id) === 0,
    }))
    .sort((a, b) => depth(a.id) - depth(b.id));
}

/** The name at the end of an import path: `hook_bus` of `otter_hooks:hook_bus`. */
export const shortName = (factory: string): string => factory.slice(factory.indexOf(":") + 1);
