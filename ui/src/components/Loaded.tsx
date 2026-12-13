import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { Refused } from "../api/client";

/**
 * What was asked for, once it is here. It stays when the server stops answering, which the frame
 * around every screen says; but not when the server says that it is gone.
 */
export function Loaded<T>({ query, children }: { query: UseQueryResult<T>; children: (data: T) => ReactNode }) {
  if (query.error instanceof Refused) return <p className="problem">{query.error.message}</p>;
  if (query.data === undefined) return query.isError ? null : <p className="quiet">Loading…</p>;
  return children(query.data);
}
