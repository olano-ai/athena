import * as React from "react";

import { cn } from "@/lib/utils";

export function Input({ className, ...props }: React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      className={cn(
        "h-11 w-full rounded-control border border-line-strong bg-sunken px-3 text-base text-fg placeholder:text-faint",
        "focus-visible:border-accent-line aria-[invalid=true]:border-bad",
        className,
      )}
      {...props}
    />
  );
}
