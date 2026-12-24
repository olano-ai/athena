"use client";

import { useHiggsfield } from "@athena/api-client";
import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { ResultBox } from "@/components/result-box";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

/** ADR-0074: the person's own Higgsfield account. Athena acts as their agent; spending needs their Apply. */
export function HiggsfieldAccount() {
  const [showTools, setShowTools] = useState(false);
  const { status, tools, connect, disconnect } = useHiggsfield(showTools);
  const params = useSearchParams();
  const back = params.get("higgsfield");
  const failed = params.get("higgsfield_error");
  const s = status.data;
  return (
    <Card className="flex flex-col gap-3">
      <p className="text-sm text-muted">
        Connect your own Higgsfield account so the assistant can use it for you: Nano Banana Pro and Higgsfield&apos;s other image and video models, upscaling, background removal and more. It spends your Higgsfield plan credits, never the agency&apos;s, and every call that spends credits waits for your Apply. Each person connects their own account.
      </p>
      {back === "connected" ? <ResultBox ok title="Connected" note="Your Higgsfield account is connected. Ask the assistant to use it." /> : null}
      {failed ? <ResultBox ok={false} title="Higgsfield not connected" note={failed} /> : null}
      {s?.connected ? (
        <div className="flex flex-col gap-2 text-sm">
          <p>
            Connected{s.account ? <> as <b>{s.account}</b></> : null}. Generations land in your Assets at higgsfield.ai too.
          </p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="secondary" aria-expanded={showTools} onClick={() => setShowTools(!showTools)}>
              {showTools ? "Hide its tools" : "Show its tools"}
            </Button>
            <Button size="sm" variant="ghost" disabled={disconnect.isPending} onClick={() => disconnect.mutate()}>
              Disconnect
            </Button>
          </div>
          {showTools && tools.data ? (
            <ul className="grid gap-1 text-xs sm:grid-cols-2" aria-label="Your Higgsfield tools">
              {tools.data.map((t) => (
                <li key={t.name} className="rounded-control border border-line p-2">
                  <b>{t.name}</b> <span className="text-muted">{t.read_only ? "· reads only" : "· spends credits"}</span>
                  <p className="line-clamp-2 text-muted">{t.description}</p>
                </li>
              ))}
            </ul>
          ) : null}
          {tools.error ? <ResultBox ok={false} title="Could not list the tools" note={tools.error.message} /> : null}
        </div>
      ) : (
        <div>
          <Button
            variant="primary"
            disabled={connect.isPending || status.isLoading}
            onClick={() => connect.mutate(undefined, { onSuccess: (url) => window.location.assign(url) })}
          >
            {connect.isPending ? "Opening Higgsfield…" : "Connect my Higgsfield account"}
          </Button>
        </div>
      )}
      {connect.error ? <ResultBox ok={false} title="Could not start connecting" note={connect.error.message} /> : null}
    </Card>
  );
}
