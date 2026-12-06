import { Link } from "react-router-dom";
import { EmptyState } from "@/design";

export function NotFound() {
  return (
    <EmptyState
      title="That page does not exist"
      action={
        <Link to="/" className="text-sm text-accent-text underline">
          Back to overview
        </Link>
      }
    >
      The link may be out of date, or you may not have access to it.
    </EmptyState>
  );
}
