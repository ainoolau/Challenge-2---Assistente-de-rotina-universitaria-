import type { Metadata } from "next";

import { ConnectDeviceView } from "@/components/features/settings/connect-device-view";

export const metadata: Metadata = { title: "Conectar dispositivo" };

export default function ConectarPage() {
  return <ConnectDeviceView />;
}
