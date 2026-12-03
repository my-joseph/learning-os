import * as React from "react";
import { cn } from "@/lib/cn";

// shadcn Textarea, using Studio surface, spacing and focus tokens.
export const Textarea = React.forwardRef<HTMLTextAreaElement, React.ComponentProps<"textarea">>(
  ({ className, ...props }, ref) => (
    <textarea
      ref={ref}
      className={cn(
        "w-full resize-y rounded-md border border-border-control bg-surface-raised px-space-3 py-space-2 text-sm text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-disabled",
        className,
      )}
      {...props}
    />
  ),
);
Textarea.displayName = "Textarea";
