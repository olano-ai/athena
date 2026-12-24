"use client";

import { useAccountLink } from "@athena/api-client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, useSyncExternalStore } from "react";

import { PasswordPair } from "@/components/password-pair";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Wordmark } from "@/components/wordmark";

/** ADR-0080: the page an invite or reset link opens; the person chooses their own password. */
export default function SetPasswordPage() {
  const router = useRouter();
  // The token from ?token=; read on the client only (the page is prerendered).
  const token = useSyncExternalStore(
    () => () => {},
    () => new URLSearchParams(window.location.search).get("token"),
    () => null,
  );
  const { info, choose } = useAccountLink(token);
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const mismatch = again.length > 0 && again !== password;
  const tooShort = password.length > 0 && password.length < 10;
  const invite = info.data?.purpose !== "reset";

  return (
    <main className="flex min-h-dvh items-center justify-center px-4 py-10">
      <Card className="w-full max-w-sm p-6 sm:p-8">
        <Wordmark />
        <h1 className="display mt-6 text-4xl">{invite ? "Welcome to Athena" : "Choose a new password"}</h1>
        {info.isLoading || (!token && typeof window === "undefined") ? (
          <p className="mt-2 text-sm text-muted">Checking your link…</p>
        ) : !token || info.error ? (
          <>
            <p role="alert" className="mt-4 rounded-control border border-bad/40 bg-bad/10 px-3 py-2 text-sm text-bad">
              {info.error?.message ?? "This link is missing its code. Open the whole link you were sent."}
            </p>
            <p className="mt-4 text-sm text-muted">
              Ask an admin for a new link, or <Link href="/sign-in/" className="underline">sign in</Link> if you already have a password.
            </p>
          </>
        ) : info.data ? (
          <>
            <p className="mt-2 text-sm text-muted">
              {invite ? `Hello ${info.data.display_name}. Choose a password` : "Choose a new password"} for <b className="text-fg">{info.data.email}</b>.
            </p>
            <form
              className="mt-6 flex flex-col gap-4"
              onSubmit={(e) => {
                e.preventDefault();
                if (!mismatch && !tooShort) choose.mutate(password, { onSuccess: () => router.replace("/") });
              }}
            >
              <input type="email" autoComplete="username" value={info.data.email} readOnly hidden />
              <PasswordPair password={password} again={again} onPassword={setPassword} onAgain={setAgain} />
              <p role="alert" className="min-h-5 text-sm text-bad">
                {tooShort ? "Use at least 10 characters." : mismatch ? "The two passwords do not match." : (choose.error?.message ?? "")}
              </p>
              <Button type="submit" variant="primary" size="lg" disabled={choose.isPending || mismatch || tooShort}>
                {choose.isPending ? "Saving…" : "Save and sign in"}
              </Button>
            </form>
          </>
        ) : null}
      </Card>
    </main>
  );
}
