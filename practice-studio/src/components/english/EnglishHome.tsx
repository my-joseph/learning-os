"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { readLastEnglishHref } from "@/lib/english/lastOpened";
import { PracticeSessionClient } from "./PracticeSessionClient";

/** `/english`: reopens the last English page the learner used, else shows Practice. */
export function EnglishHome() {
  const router = useRouter();
  const [last, setLast] = useState<string | null | undefined>(undefined);
  useEffect(() => { setLast(readLastEnglishHref()); }, []);
  useEffect(() => { if (last) router.replace(last); }, [last, router]);
  if (last === undefined || last) return null;
  return <PracticeSessionClient />;
}
