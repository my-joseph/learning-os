import React from "react";
import { AlertCircle } from "lucide-react";
import { Button } from "@/components/ui/shadcn/Button";
import { warningTone } from "@/lib/statusTone";

export interface AssistErrorNoticeProps {
  message: string;
  onRetry?: () => void;
  retrying?: boolean;
}

/** Calm token-based inline error notice with optional Retry action for assist disclosures. */
export const AssistErrorNotice: React.FC<AssistErrorNoticeProps> = ({
  message,
  onRetry,
  retrying = false,
}) => (
  <div
    role="alert"
    className={`rounded-xl px-space-3_5 py-space-2_5 flex flex-wrap items-center justify-between gap-space-2 ${warningTone.softCard}`}
  >
    <div className="flex items-center gap-space-2 min-w-0 text-xs text-foreground">
      <AlertCircle className={`size-space-4 shrink-0 ${warningTone.text}`} aria-hidden="true" />
      <span>{message}</span>
    </div>
    {onRetry && (
      <Button
        type="button"
        variant="resultOutline"
        size="resultAction"
        disabled={retrying}
        onClick={onRetry}
      >
        <span>{retrying ? "Retrying…" : "Retry"}</span>
      </Button>
    )}
  </div>
);
