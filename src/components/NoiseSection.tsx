// SPDX-License-Identifier: GPL-3.0-only
// Noise control: a segmented quick switch plus the level pickers.

import { ButtonItem, Dropdown, Focusable, PanelSection, PanelSectionRow } from "@decky/ui";
import type { BudsState, CancellingLevel, NoiseMode } from "../types";
import { AWARENESS_LABELS, LEVEL_LABELS, NOISE_SHORT_LABELS } from "../labels";
import * as api from "../api";
import { runOp } from "../store";

const MODES: NoiseMode[] = ["off", "cancellation", "awareness"];

export function NoiseSection({ state }: { state: BudsState }) {
  const anc = state.profile.anc;
  if (anc === null) return null;

  const mode = state.noise.mode;

  const switchNoise = (next: NoiseMode) => {
    // Switching modes lets the earbuds keep their stored level; the level
    // pickers below only send a level once the mode is already active.
    void runOp(api.setNoise(next, null));
  };

  const setLevel = (level: CancellingLevel) => {
    void runOp(api.setNoise("cancellation", level));
  };

  const setAwareness = (awareness: string) => {
    void runOp(api.setNoise("awareness", awareness));
  };

  return (
    <PanelSection title="Noise control">
      <PanelSectionRow>
        <Focusable style={{ display: "flex", gap: "6px", width: "100%" }}>
          {MODES.map((m) => {
            const active = mode === m;
            return (
              <Focusable
                key={m}
                style={{
                  flex: 1,
                  borderRadius: "4px",
                  background: active ? "rgba(255,255,255,0.10)" : undefined,
                }}
              >
                <ButtonItem
                  layout="below"
                  bottomSeparator="none"
                  onClick={() => !active && switchNoise(m)}
                >
                  {active ? "● " : ""}{NOISE_SHORT_LABELS[m]}
                </ButtonItem>
              </Focusable>
            );
          })}
        </Focusable>
      </PanelSectionRow>
      {mode === "cancellation" && anc.levels.length > 0 && (
        <PanelSectionRow>
          <Dropdown
            menuLabel="Cancelling level"
            rgOptions={[
              ...(state.noise.cancelling_level === null
                ? [{ label: "Unknown", data: "" }]
                : []),
              ...anc.levels.map((level) => ({
                label: LEVEL_LABELS[level],
                data: level,
              })),
            ]}
            selectedOption={state.noise.cancelling_level ?? ""}
            onChange={(option) => option.data && setLevel(option.data)}
          />
        </PanelSectionRow>
      )}
      {mode === "awareness" && anc.voice_boost && (
        <PanelSectionRow>
          <Dropdown
            menuLabel="Awareness mode"
            rgOptions={[
              ...(state.noise.awareness_mode === null
                ? [{ label: "Unknown", data: "" }]
                : []),
              { label: AWARENESS_LABELS.voice_boost, data: "voice_boost" },
              { label: AWARENESS_LABELS.standard, data: "standard" },
            ]}
            selectedOption={state.noise.awareness_mode ?? ""}
            onChange={(option) => option.data && setAwareness(option.data)}
          />
        </PanelSectionRow>
      )}
    </PanelSection>
  );
}
