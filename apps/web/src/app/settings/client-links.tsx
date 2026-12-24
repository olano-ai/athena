"use client";

import { useClientLinksSettings } from "@athena/api-client";

import { ErrorHelp } from "@/components/error-help";
import { ListLoading } from "@/components/loading";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

/** ADR-0042: the switch for the signed client review link. Off until an admin switches it on. */
export function ClientLinks() {
  const { status, setEnabled } = useClientLinksSettings();
  const s = status.data;
  if (status.isLoading) return <ListLoading label="Loading the client review link setting" />;
  if (!s) return status.error ? <ErrorHelp message={status.error.message} title="Could not load it" where="Settings, Client review links" /> : null;
  const blocked = !s.enabled && !s.can_sign;
  return (
    <Card className="flex flex-col gap-3" aria-labelledby="client-links-heading">
      <h3 id="client-links-heading" className="display text-lg text-fg">
        Client review links: <span className={s.usable ? "text-ok" : "text-muted"}>{s.usable ? "on" : "off"}</span>
      </h3>
      <p className="text-sm text-muted">
        A client reviewer opens one gate of one run through a private link, with no login, to see the posts your team has approved and to approve or reject each one with a comment. Links
        are off until an admin switches them on here.
      </p>
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line p-3">
        <p className="min-w-0 flex-1 text-sm">{s.note}</p>
        <Button size="sm" variant={s.enabled ? "secondary" : "primary"} disabled={setEnabled.isPending || blocked} onClick={() => setEnabled.mutate(!s.enabled)}>
          {s.enabled ? "Switch off" : "Switch on"}
        </Button>
      </div>
      {setEnabled.error ? <ErrorHelp message={setEnabled.error.message} title="Could not change it" where="Settings, Client review links" /> : null}
    </Card>
  );
}
