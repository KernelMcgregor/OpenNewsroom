import type * as React from "react";
import { cn } from "@/lib/utils";

/** Plain shadcn (Pane has no skeleton): a quiet pulse, still under reduced motion. */
function Skeleton({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="skeleton"
      className={cn("animate-pulse rounded-md bg-muted motion-reduce:animate-none", className)}
      {...props}
    />
  );
}

export { Skeleton };
