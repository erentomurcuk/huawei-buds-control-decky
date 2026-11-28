// SPDX-License-Identifier: GPL-3.0-only
// Gesture controls, driven entirely by the profile's capability table.

import { Dropdown, Field, PanelSection, PanelSectionRow } from "@decky/ui";
import type { BudsState } from "../types";
import { GESTURE_LABELS } from "../labels";
import * as api from "../api";
import { runOp } from "../store";

export function GesturesSection({ state }: { state: BudsState }) {
  const controls = state.profile.gestures;
  if (controls.length === 0) return null;

  const rows = controls.flatMap((control) =>
    control.sides.map((side) => {
      const key = side.side ? `${control.control}_${side.side}` : control.control;
      const current = state.gestures[key] ?? null;
      const options: { label: string; data: string }[] = side.options.map((action) => ({
        label: GESTURE_LABELS[action],
        data: action,
      }));
      // Until the first read lands, show "Unknown" rather than pretending the
      // first option is active.
      if (current === null) {
        options.unshift({ label: "Unknown", data: "" });
      } else if (!side.options.includes(current)) {
        // A code the profile does not know stays visible rather than
        // silently showing as "do nothing".
        options.push({ label: GESTURE_LABELS.unsupported, data: current });
      }
      const label = side.side ? `${control.title} · ${side.label}` : control.title;
      return (
        <PanelSectionRow key={key}>
          <Field label={label} focusable={true}>
            <Dropdown
              menuLabel={label}
              rgOptions={options}
              selectedOption={current ?? ""}
              onChange={(option) =>
                option.data &&
                void runOp(api.setGesture(control.control, side.side || null, option.data))
              }
            />
          </Field>
        </PanelSectionRow>
      );
    }),
  );

  return <PanelSection title="Gestures">{rows}</PanelSection>;
}
