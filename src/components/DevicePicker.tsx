// SPDX-License-Identifier: GPL-3.0-only
// First-run device picker, shown when no earbuds are known yet.

import { useEffect, useState } from "react";
import {
  ButtonItem, Field, PanelSection, PanelSectionRow,
} from "@decky/ui";
import type { DeviceInfo } from "../types";
import * as api from "../api";
import { runVoid } from "../store";

export function DevicePicker() {
  const [devices, setDevices] = useState<DeviceInfo[] | null>(null);

  const load = async () => {
    setDevices(null);
    setDevices(await api.listDevices().catch(() => [] as DeviceInfo[]));
  };

  useEffect(() => { void load(); }, []);

  const buds = (devices ?? []).filter(
    (device) => device.paired || device.connected,
  );

  return (
    <PanelSection title="Select earbuds">
      {devices === null && (
        <PanelSectionRow>
          <Field label="Scanning Bluetooth…">
            {" "}
          </Field>
        </PanelSectionRow>
      )}
      {devices !== null && buds.length === 0 && (
        <PanelSectionRow>
          <Field
            label="No paired devices found"
            description="Pair your earbuds in SteamOS Bluetooth settings first, then refresh."
            focusable={true}
          >
            {" "}
          </Field>
        </PanelSectionRow>
      )}
      {buds.map((device) => (
        <PanelSectionRow key={device.address}>
          <ButtonItem
            layout="below"
            description={device.connected ? "Connected" : device.address}
            onClick={() => void runVoid(api.selectDevice(device.address))}
          >
            {device.name || device.address}
          </ButtonItem>
        </PanelSectionRow>
      ))}
      <PanelSectionRow>
        <ButtonItem layout="below" onClick={() => void load()}>
          Refresh list
        </ButtonItem>
      </PanelSectionRow>
    </PanelSection>
  );
}
