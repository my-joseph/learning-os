import Link from "next/link";
import { NewWordButton } from "@/components/english/NewWordDialog";
import { Card } from "@/components/ui/shadcn/Card";
import { Heading } from "@/components/ui/Heading";

export default function EnglishHomePage() {
  return <main className="min-h-screen bg-background px-4 py-8 text-foreground sm:px-6 sm:py-12">
    <div className="mx-auto flex max-w-practice flex-col gap-6">
      <header className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Heading className="text-2xl sm:text-3xl">English</Heading>
          <NewWordButton variant="primary" />
        </div>
        <p className="text-sm text-foreground-secondary">Practice that runs on this computer.</p>
      </header>
      <Card className="space-y-2 p-5 sm:p-6">
        <Heading variant="section"><Link href="/english/practice" className="underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">Practice</Link></Heading>
        <p className="text-sm text-foreground-secondary">Reading and writing questions, one at a time, with a short summary at the end.</p>
      </Card>
      <Card className="space-y-2 p-5 sm:p-6">
        <Heading variant="section"><Link href="/english/words" className="underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">My words</Link></Heading>
        <p className="text-sm text-foreground-secondary">A short session with the words you collected: recall what is due, meet up to 2 new words, and see how your words are growing.</p>
      </Card>
      <Card className="space-y-2 p-5 sm:p-6">
        <Heading variant="section"><Link href="/english/sentences" className="underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">Sentence Builder</Link></Heading>
        <p className="text-sm text-foreground-secondary">Put chunks in order, then use a word in a sentence of your own.</p>
      </Card>
      <Card className="space-y-2 p-5 sm:p-6">
        <Heading variant="section"><Link href="/english/ENG-T01-C01-U04" className="underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">Write a profile</Link></Heading>
        <p className="text-sm text-foreground-secondary">Chapter 1 · Unit 4: read a profile, then write your own.</p>
      </Card>
    </div>
  </main>;
}
