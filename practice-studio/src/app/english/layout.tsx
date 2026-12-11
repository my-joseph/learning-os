import { Suspense } from "react";
import { EnglishShell } from "@/components/english/EnglishShell";

export default function EnglishLayout({ children }: { children: React.ReactNode }) {
  return (
    <Suspense fallback={null}>
      <EnglishShell>{children}</EnglishShell>
    </Suspense>
  );
}
