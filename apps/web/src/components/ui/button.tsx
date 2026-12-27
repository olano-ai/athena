import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import * as React from "react";

import { cn } from "@/lib/utils";

// shadcn/ui Button, restyled with Athena's tokens (design/README.md).
const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap transition-colors disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        primary:
          "display rounded-control bg-linear-to-b from-[var(--athena-accent-from)] to-[var(--athena-accent-to)] text-black hover:brightness-105",
        secondary: "rounded-full bg-raised text-fg hover:bg-[#232323] border border-line",
        ghost: "rounded-full text-muted hover:text-fg hover:bg-raised",
        // The main AI action on a page: its own colour, always with the Sparkles icon.
        ai: "display rounded-control bg-info text-black hover:brightness-110",
      },
      size: {
        sm: "h-8 px-3 text-sm",
        md: "h-10 px-4 text-sm",
        lg: "h-12 px-6 text-lg",
      },
    },
    defaultVariants: { variant: "secondary", size: "md" },
  },
);

// For a label too long for one line on a phone: it wraps there instead of pushing the page sideways (ADR-0050).
export const wrapOnPhone = "max-sm:h-auto max-sm:whitespace-normal max-sm:py-2";

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean;
}

export function Button({ className, variant, size, asChild = false, ...props }: ButtonProps) {
  const Comp = asChild ? Slot : "button";
  return <Comp className={cn(buttonVariants({ variant, size }), className)} {...props} />;
}
