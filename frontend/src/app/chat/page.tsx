import type { Metadata } from "next";

import { ChatPanel } from "@/components/features/chat/chat-panel";

export const metadata: Metadata = { title: "Assistente" };

export default function ChatPage() {
  return (
    <ChatPanel className="mx-auto h-[calc(100dvh-7.75rem)] w-full max-w-3xl overflow-hidden px-3 py-3 lg:h-auto lg:overflow-visible lg:px-4 lg:py-10" />
  );
}
