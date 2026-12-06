import { PageHeader } from "@/design";
import { useMe } from "@/lib/auth";
import { humanize } from "@/lib/format";

export function Overview() {
  const me = useMe();
  return <PageHeader title="Overview" subtitle={`Signed in as ${me.name} (${humanize(me.role)})`} />;
}
