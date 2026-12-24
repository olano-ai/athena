"use client";

import { useMetaConnection } from "@athena/api-client";
import { Share2 } from "lucide-react";
import { useState } from "react";

import { ResultBox } from "@/components/result-box";
import { SectionTitle } from "@/components/section-title";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

/** ADR-0043: the client's Facebook Page and Instagram account, for "Publish now" on the schedule. */
export function MetaConnectionCard({ clientId }: { clientId: string }) {
  const { status, connect, disconnect } = useMetaConnection(clientId);
  const [page, setPage] = useState("");
  const [ig, setIg] = useState("");
  const [token, setToken] = useState("");
  const s = status.data;
  return (
    <Card className="flex flex-col gap-3">
      <SectionTitle icon={Share2}>Publishing to Facebook and Instagram</SectionTitle>
      {s?.connected ? (
        <div className="flex flex-col gap-2 text-sm">
          <p>
            Connected to <b>{s.label}</b> (Page {s.page_id}
            {s.ig_user_id ? `, Instagram ${s.ig_user_id}` : ", no Instagram account"}). Token ending {s.token_suffix}, checked by {s.by}.
          </p>
          <div>
            <Button size="sm" variant="ghost" onClick={() => disconnect.mutate()}>
              Disconnect
            </Button>
          </div>
        </div>
      ) : (
        <form
          className="grid gap-3 sm:grid-cols-2"
          onSubmit={(e) => {
            e.preventDefault();
            connect.mutate({ page_id: page.trim(), ig_user_id: ig.trim() || null, token: token.trim() }, { onSuccess: () => setToken("") });
          }}
        >
          <p className="text-sm text-muted sm:col-span-2">
            Posts are published only when someone presses Publish on the schedule. Meta must approve Athena&apos;s app before this works for clients&apos; Pages; until then use the scheduler files.
          </p>
          <div className="flex flex-col gap-2">
            <Label htmlFor="meta-page">Facebook Page id</Label>
            <Input id="meta-page" inputMode="numeric" value={page} onChange={(e) => setPage(e.target.value)} />
          </div>
          <div className="flex flex-col gap-2">
            <Label htmlFor="meta-ig">Instagram account id (optional)</Label>
            <Input id="meta-ig" inputMode="numeric" value={ig} onChange={(e) => setIg(e.target.value)} />
          </div>
          <details className="rounded-md border p-3 text-sm sm:col-span-2">
            <summary className="cursor-pointer font-medium">Which permissions does the token need?</summary>
            <div className="mt-2 flex flex-col gap-2">
              <p>Ask for all of these when you make the token, so reading and publishing both work:</p>
              <ul className="list-disc pl-5">
                <li>
                  <b>Reading</b> the Page and Instagram (brand library, photo import, the client&apos;s own posts as a benchmark, competitors&apos; Instagram):{" "}
                  <code>pages_show_list</code>, <code>pages_read_engagement</code>, <code>instagram_basic</code>, <code>instagram_manage_insights</code>
                </li>
                <li>
                  <b>Publishing</b> with Publish now and Schedule: <code>instagram_content_publish</code> (Instagram posts and carousels) and{" "}
                  <code>pages_manage_posts</code> (Facebook Page posts)
                </li>
                <li>
                  If the Page sits in a Meta Business portfolio: also <code>business_management</code>
                </li>
              </ul>
              <p className="text-muted">
                In Meta&apos;s Graph API Explorer, pick Athena&apos;s app, add these permissions, generate a user token, then choose the client&apos;s Page to get its Page token. Until Meta approves the app, this works only for Pages managed by people with a role on the app.
              </p>
            </div>
          </details>
          <div className="flex flex-col gap-2 sm:col-span-2">
            <Label htmlFor="meta-token">Page access token</Label>
            <Input id="meta-token" type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} />
          </div>
          <div className="sm:col-span-2">
            <Button type="submit" variant="secondary" disabled={connect.isPending || !page.trim() || token.trim().length < 20}>
              {connect.isPending ? "Checking with Meta…" : "Connect"}
            </Button>
          </div>
        </form>
      )}
      {connect.error ? <ResultBox ok={false} title="Not connected" note={connect.error.message} /> : null}
    </Card>
  );
}
