"use client";

import { ApiError, useApi } from "@athena/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { Check, CircleAlert, LoaderCircle, Sparkles } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Button, wrapOnPhone } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

/**
 * Sample clients for testing and demos: real Singapore businesses with their public websites, and
 * an example campaign brief each. The offers are invented for testing; every sample says so in its
 * notes, and nothing is ever published without a person (ADR-0042, ADR-0043).
 */
export const SAMPLES = [
  {
    name: "Tiong Bahru Bakery",
    website_url: "https://www.tiongbahrubakery.com",
    instagram: "@tiongbahrubakery",
    facebook: "facebook.com/tiongbahrubakery",
    campaign: "Crombolonis and Kouign Amann",
    brief: `Hi team,

We'd like a campaign on Instagram and Facebook to promote our Crombolonis and our Kouign Amann.

The offer: buy 3 Crombolonis and get a FREE Kouign Amann. It should run in all our outlets for the whole of December, starting 1 December.

Show the Crombolonis' flavours (pistachio, chocolate, vanilla glaze, lotus biscoff) and the flaky layers of the Kouign Amann. Keep it warm and crafted, like our shops. Posts in English. We will send product photos.

Must include: "While stocks last" and our handle @tiongbahrubakery.

Thanks!`,
  },
  {
    name: "Love, Bonito",
    website_url: "https://www.lovebonito.com/sg",
    instagram: "@lovebonito",
    facebook: "facebook.com/lovebonito",
    campaign: "Workwear edit for the new year",
    brief: `Hi team,

For January we want to promote our workwear edit (blazers, tailored trousers and our pocketed dresses) to women starting the year with a wardrobe refresh.

Instagram feed, stories and Facebook, three weeks from 2 January. Key messages: designed in Singapore for real lives, pockets and machine-washable fabrics, free returns in store. Tone: warm, confident, never preachy. English.

Please avoid "new year, new you" phrasing. We will send lookbook photos.`,
  },
  {
    name: "Seriously Addictive Mathematics",
    website_url: "https://seriouslyaddictivemaths.com.sg",
    instagram: "@seriouslyaddictivemaths",
    facebook: "facebook.com/seriouslyaddictivemaths",
    campaign: "Primary 1 readiness trial classes",
    brief: `Dear agency,

We would like to fill our Primary 1 readiness trial classes for children aged 5 to 6, across our Singapore centres, in the weeks before the school year starts.

Facebook and Instagram, mid-November to end of December, aimed at parents of K2 children. Message: thinking maths, not drilling; small groups; a free trial class at the nearest centre. Please keep the tone reassuring for parents, not pushy, and show no children's faces unless we supply the photo with consent.

Must include the trial sign-up link and our centre locations. No claims about exam results.`,
  },
  {
    name: "GoodCool Aircon",
    website_url: "https://goodcoolsg.com",
    instagram: "@goodcoolaircon",
    facebook: "facebook.com/goodcoolaircon",
    campaign: "Pre-Chinese New Year aircon servicing",
    brief: `Hello,

We want more bookings for aircon servicing and chemical wash before Chinese New Year, when everyone wants the house clean for visitors.

Facebook mainly, some Instagram, from early January until the week before CNY. Offer: $20 off a general service for two or more units, booked online. Audience: HDB and condo households in Singapore. Tone: practical and trustworthy, a bit of humour is fine. English and Chinese.

Please mention our same-week slots and that technicians are certified. No invented prices beyond the $20 offer.`,
  },
] as const;

type Step = { label: string; state: "todo" | "doing" | "done" | "error"; note?: string };

export function SampleClients() {
  const api = useApi();
  const qc = useQueryClient();
  const [steps, setSteps] = useState<Step[]>([]);
  const [running, setRunning] = useState(false);
  const [campaigns, setCampaigns] = useState<{ name: string; id: string }[]>([]);

  const run = async () => {
    setRunning(true);
    setCampaigns([]);
    const plan: Step[] = SAMPLES.flatMap((s) => [
      { label: `${s.name}: client and brand library`, state: "todo" as const },
      { label: `${s.name}: campaign "${s.campaign}"`, state: "todo" as const },
    ]);
    setSteps(plan);
    const set = (i: number, patch: Partial<Step>) => setSteps((all) => all.map((x, j) => (j === i ? { ...x, ...patch } : x)));
    const existing = await api.clients();
    for (const [n, s] of SAMPLES.entries()) {
      const a = n * 2;
      set(a, { state: "doing" });
      let clientId: string;
      try {
        const found = existing.find((c) => c.name.toLowerCase() === s.name.toLowerCase());
        const client =
          found ??
          (await api.createClient({
            name: s.name,
            website_url: s.website_url,
            instagram: s.instagram,
            facebook: s.facebook,
            notes: "Sample client for testing and demos. The campaign offer is invented; do not publish.",
            round_allowance: 2,
            round_outcome: "billable",
              client_review: "gate_2",
              auto_gate1: false,
              auto_gate1_hours: 24,
              auto_gate2: false,
              auto_regenerate: false,
          }));
        clientId = client.id;
        const lib = await api.brandLibrary(clientId);
        if (!lib.build && !lib.confirmed) {
          await api.buildBrandLibrary(clientId);
          set(a, { state: "done", note: "added; the brand library is building" });
        } else {
          set(a, { state: "done", note: found ? "already here" : "added" });
        }
      } catch (e) {
        set(a, { state: "error", note: e instanceof Error ? e.message : String(e) });
        set(a + 1, { state: "error", note: "skipped" });
        continue;
      }
      set(a + 1, { state: "doing", note: "Athena is reading the brief (10 to 40 s)" });
      try {
        const c = await api.campaignFromBrief(clientId, { text: s.brief, file_ids: [], asset_ids: [], name: s.campaign });
        setCampaigns((list) => [...list, { name: `${s.name}: ${s.campaign}`, id: c.id }]);
        set(a + 1, { state: "done", note: "brief read; check it" });
      } catch (e) {
        set(a + 1, { state: "error", note: e instanceof ApiError || e instanceof Error ? e.message : String(e) });
      }
    }
    void qc.invalidateQueries();
    setRunning(false);
  };

  return (
    <Card className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <p className="text-sm text-muted">
          Creates {SAMPLES.length} real Singapore businesses ({SAMPLES.map((s) => s.name).join(", ")}) with their websites, builds their brand libraries,
          and reads an example campaign brief for each, including Tiong Bahru Bakery&apos;s &ldquo;buy 3 Crombolonis, get a free Kouign Amann&rdquo;. Offers
          are invented for testing and marked as samples. It uses the AI and crawling keys above: a few US cents per client.
        </p>
      </div>
      <div>
        <Button variant="primary" className={wrapOnPhone} onClick={run} disabled={running}>
          <Sparkles aria-hidden /> {running ? "Creating samples…" : "Create the sample clients and campaigns"}
        </Button>
      </div>
      {steps.length ? (
        <ol className="flex flex-col gap-1.5 text-sm" aria-label="Progress" aria-live="polite">
          {steps.map((s, i) => (
            <li key={i} className="flex items-start gap-2">
              {s.state === "done" ? (
                <Check aria-hidden className="mt-0.5 size-4 shrink-0 text-ok" />
              ) : s.state === "error" ? (
                <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-bad" />
              ) : s.state === "doing" ? (
                <LoaderCircle aria-hidden className="mt-0.5 size-4 shrink-0 animate-spin text-accent" />
              ) : (
                <span aria-hidden className="mt-1.5 size-2 shrink-0 rounded-full bg-line-strong" />
              )}
              <span>
                <span className="text-fg">{s.label}</span>
                {s.note ? <span className={s.state === "error" ? " text-bad" : " text-muted"}> · {s.note}</span> : null}
              </span>
            </li>
          ))}
        </ol>
      ) : null}
      {campaigns.length ? (
        <ul className="flex flex-col gap-1 text-sm">
          {campaigns.map((c) => (
            <li key={c.id}>
              <Link className="text-accent underline-offset-4 hover:underline" href={`/campaigns/view/?id=${c.id}`}>
                Open {c.name}
              </Link>
            </li>
          ))}
        </ul>
      ) : null}
    </Card>
  );
}
