import Link from "next/link";
import { Kicker } from "@/components/editorial";
import { Button } from "@/components/ui/button";
import type { Need } from "@/lib/api-types";
import { when } from "@/lib/desk";

const KIND: Record<Need["kind"], string> = {
  schema_changed: "Database",
  suggestion: "Published story",
};

/** Something in Needs you that isn't a story (ADR 0072): what it is, and where it's settled.
 * Status by the kicker's dot, as a story's (§10); one action, Review. */
export function NeedRow({ need }: { need: Need }) {
  return (
    <div className="hairline grid grid-cols-1 items-center gap-4 py-4 sm:grid-cols-[minmax(0,1fr)_auto]">
      <div className="min-w-0">
        <Kicker tone="review" parts={[KIND[need.kind], `since ${when(need.at)}`]} />
        <p className="mt-1 text-pretty font-serif text-row-title">
          <Link href={need.href} className="hover:underline">
            {need.title}
          </Link>
        </p>
        <p className="mt-1 text-footnote text-muted-foreground">{need.detail}</p>
      </div>
      <div className="flex">
        <Button asChild variant="prominent" tinted size="sm">
          <Link href={need.href}>Review</Link>
        </Button>
      </div>
    </div>
  );
}
