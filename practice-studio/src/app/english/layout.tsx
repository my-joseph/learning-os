import { EnglishSubjectBar } from "@/components/english/EnglishSubjectBar";

export default function EnglishLayout({ children }: { children: React.ReactNode }) {
  return (
    <>
      <EnglishSubjectBar />
      {children}
    </>
  );
}
