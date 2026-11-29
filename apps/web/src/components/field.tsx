import type * as React from "react";
import { cn } from "@/lib/utils";

/** A text box on the white page: solid, with a visible edge and a clear focus ring. Forms are
 * content, never glass (style guide §5). */
export function FieldTextarea({ className, ...props }: React.ComponentProps<"textarea">) {
  return (
    <textarea
      // cn: a caller's height or padding replaces the default (no type tokens here to lose).
      className={cn(
        "desk-field field-sizing-content min-h-24 w-full px-4 py-3 text-body outline-none placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/30 disabled:opacity-50",
        className,
      )}
      {...props}
    />
  );
}
