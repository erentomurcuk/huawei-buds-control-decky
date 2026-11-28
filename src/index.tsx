// SPDX-License-Identifier: GPL-3.0-only
// Huawei Buds Control — Decky plugin entry point.
//
// Control HUAWEI/HONOR earbuds (FreeBuds, FreeClip, FreeLace) from the
// Quick Access menu: battery levels, noise cancelling, equalizer,
// gestures and more. The protocol implementation is derived from
// OpenFreebuds (GPL-3.0) and runs in the plugin's Python backend.

import { definePlugin } from "@decky/api";
import { FaHeadphones } from "react-icons/fa";
import { BudsPanel } from "./components/BudsPanel";
import { startStore, stopStore } from "./store";

export default definePlugin(() => {
  startStore();

  return {
    name: "Huawei Buds Control",
    titleView: <div>Huawei Buds Control</div>,
    content: <BudsPanel />,
    icon: <FaHeadphones />,
    onDismount() {
      stopStore();
    },
  };
});
