// SPDX-License-Identifier: GPL-3.0-only
// The backend pushes a fresh snapshot after every poll and every write via
// the "buds_state" event; this store mirrors it for React.

import { addEventListener, removeEventListener, toaster } from "@decky/api";
import { useEffect, useSyncExternalStore } from "react";
import type { BudsState, OpResult } from "./types";
import * as api from "./api";

const PLUGIN_NAME = "Huawei Buds Control";

let snapshot: BudsState | null = null;
const listeners = new Set<() => void>();
let listener: any = null;

function publish(next: BudsState) {
  snapshot = next;
  for (const notify of listeners) notify();
}

export function startStore() {
  if (listener !== null) return;
  listener = addEventListener<[BudsState]>("buds_state", (state) => {
    if (state) publish(state);
  });
  // The backend may have connected before the frontend loaded.
  api.getState().then(publish).catch(() => {});
}

export function stopStore() {
  if (listener !== null) {
    removeEventListener("buds_state", listener);
    listener = null;
  }
}

function subscribe(notify: () => void) {
  listeners.add(notify);
  return () => listeners.delete(notify);
}

export function useBudsState(): BudsState | null {
  useEffect(() => startStore(), []);
  return useSyncExternalStore(subscribe, () => snapshot);
}

/** Runs a write and surfaces failures as a Steam toast; the panel itself
 * re-renders from the pushed snapshot, so no local echo is needed. */
export async function runOp(promise: Promise<OpResult>): Promise<boolean> {
  try {
    const result = await promise;
    if (!result.ok && result.error) {
      toaster.toast({ title: PLUGIN_NAME, body: result.error });
      return false;
    }
    return result.ok;
  } catch (e: any) {
    toaster.toast({ title: PLUGIN_NAME, body: String(e?.message ?? e) });
    return false;
  }
}

/** Runs a backend call whose result the panel does not need (state arrives
 * via the pushed snapshot) with the same failure surfacing as writes. */
export async function runVoid(promise: Promise<unknown>): Promise<boolean> {
  try {
    await promise;
    return true;
  } catch (e: any) {
    toaster.toast({ title: PLUGIN_NAME, body: String(e?.message ?? e) });
    return false;
  }
}
