"use client";

import React, { createContext, useCallback, useContext, useMemo, useState } from "react";

/**
 * What the practice page tells the side panel: whether a question is open and unanswered (the list of what the learner gets
 * wrong stays closed then, so a topic name can never hint at the answer), and when to read the review numbers again.
 */
interface ReviewGateValue {
  questionOpen: boolean;
  setQuestionOpen: (open: boolean) => void;
  refreshKey: number;
  refresh: () => void;
}

const NOOP: ReviewGateValue = { questionOpen: false, setQuestionOpen: () => undefined, refreshKey: 0, refresh: () => undefined };
const Gate = createContext<ReviewGateValue>(NOOP);

export function ReviewGateProvider({ children }: { children: React.ReactNode }) {
  const [questionOpen, setQuestionOpen] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const refresh = useCallback(() => setRefreshKey((key) => key + 1), []);
  const value = useMemo(() => ({ questionOpen, setQuestionOpen, refreshKey, refresh }), [questionOpen, refreshKey, refresh]);
  return <Gate.Provider value={value}>{children}</Gate.Provider>;
}

export const useReviewGate = () => useContext(Gate);
