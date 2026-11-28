import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import type { ApiError } from "@/lib/api";

/** A failed load, with how to fix it: usually the desk API isn't running. */
export function Problem({ error, retry }: { error: ApiError; retry: () => void }) {
  return (
    <Alert className="rounded-group">
      <AlertTitle>
        {error.unreachable ? "Can't reach the desk API" : "Something went wrong"}
      </AlertTitle>
      <AlertDescription className="flex flex-col gap-2">
        {error.unreachable ? (
          <span>
            {error.message} Start it in a terminal with{" "}
            <code className="rounded bg-muted px-1">uv run newsroom serve</code>, then try again. If
            it says the port is in use, another program has it.
          </span>
        ) : (
          <span>{error.message}</span>
        )}
        <button
          type="button"
          onClick={retry}
          className="w-fit text-pane-accent-text underline-offset-4 hover:underline"
        >
          Try again
        </button>
      </AlertDescription>
    </Alert>
  );
}
