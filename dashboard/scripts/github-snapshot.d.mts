import type { Snapshot } from "../src/shared/snapshot.ts";

export function collectSnapshot(
  fetchImpl?: typeof fetch,
  now?: Date,
): Promise<Snapshot>;
