"use client";

import { useAuthMethods, useMe, useSetUp, useSignIn } from "@athena/api-client";
import { useRouter } from "next/navigation";
import { useEffect, useState, useSyncExternalStore } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { PasswordPair } from "@/components/password-pair";
import { Wordmark } from "@/components/wordmark";

const GOOGLE_ERRORS: Record<string, string> = {
  google_not_allowed: "That Google account is not on this Athena team. Ask an admin to add you on Settings, Team.",
  google_cancelled: "Google sign-in was cancelled.",
  google_not_set_up: "Google sign-in is not set up on this server. Use your email and password.",
  google_failed: "Google sign-in did not work. Try again.",
};

export default function SignInPage() {
  const router = useRouter();
  const me = useMe();
  const signIn = useSignIn();
  const methods = useAuthMethods();
  // The ?error= Google sends back; read on the client only (the page is prerendered).
  const errorCode = useSyncExternalStore(
    () => () => {},
    () => new URLSearchParams(window.location.search).get("error"),
    () => null,
  );
  const googleError = errorCode ? (GOOGLE_ERRORS[errorCode] ?? GOOGLE_ERRORS.google_failed) : null;
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");

  useEffect(() => {
    if (me.data) router.replace("/");
  }, [me.data, router]);

  const error = signIn.error?.message;

  if (methods.data?.setup_needed) return <SetUp />;

  return (
    <main className="flex min-h-dvh items-center justify-center px-4 py-10">
      <Card className="w-full max-w-sm p-6 sm:p-8">
        <Wordmark />
        <h1 className="display mt-6 text-4xl">Sign in</h1>
        {methods.data?.google ? (
          <>
            <Button asChild variant="secondary" size="lg" className="mt-6 w-full">
              <a href="/api/auth/google/start">
                <GoogleMark /> Sign in with Google
              </a>
            </Button>
            <p className="mt-6 text-sm text-muted">Or use your email and password.</p>
          </>
        ) : (
          <p className="mt-2 text-sm text-muted">Use your email and password. No account yet? Ask an admin for an invite link.</p>
        )}
        {googleError ? (
          <p role="alert" className="mt-4 rounded-control border border-bad/40 bg-bad/10 px-3 py-2 text-sm text-bad">
            {googleError}
          </p>
        ) : null}
        <form
          className="mt-6 flex flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            signIn.mutate({ username: username.trim(), password });
          }}
        >
          <div className="flex flex-col gap-2">
            <Label htmlFor="username">Email</Label>
            <Input
              id="username"
              name="username"
              type="email"
              autoComplete="username"
              autoCapitalize="none"
              spellCheck={false}
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              aria-invalid={Boolean(error)}
            />
          </div>
          <div className="flex flex-col gap-2">
            <Label htmlFor="password">Password</Label>
            <Input
              id="password"
              name="password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              aria-invalid={Boolean(error)}
              aria-describedby={error ? "sign-in-error" : undefined}
            />
          </div>
          <p id="sign-in-error" role="alert" className="min-h-5 text-sm text-bad">
            {error ?? ""}
          </p>
          <Button type="submit" variant="primary" size="lg" disabled={signIn.isPending}>
            {signIn.isPending ? "Signing in…" : "Sign in"}
          </Button>
        </form>
      </Card>
    </main>
  );
}

/** First run (ADR-0080): no admin exists yet, so the first person makes the admin account. */
function SetUp() {
  const setUp = useSetUp();
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const mismatch = again.length > 0 && again !== password;
  const tooShort = password.length > 0 && password.length < 10;
  const error = setUp.error?.message;
  return (
    <main className="flex min-h-dvh items-center justify-center px-4 py-10">
      <Card className="w-full max-w-sm p-6 sm:p-8">
        <Wordmark />
        <h1 className="display mt-6 text-4xl">Set up Athena</h1>
        <p className="mt-2 text-sm text-muted">
          No one has an account yet. Create the admin account now: you can then add the rest of the team from Settings, Team.
        </p>
        <form
          className="mt-6 flex flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (!mismatch && !tooShort) setUp.mutate({ email: email.trim(), display_name: name.trim(), password });
          }}
        >
          <div className="flex flex-col gap-2">
            <Label htmlFor="setup-name">Your name</Label>
            <Input id="setup-name" autoComplete="name" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div className="flex flex-col gap-2">
            <Label htmlFor="setup-email">Email</Label>
            <Input
              id="setup-email"
              type="email"
              autoComplete="username"
              autoCapitalize="none"
              spellCheck={false}
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>
          <PasswordPair password={password} again={again} onPassword={setPassword} onAgain={setAgain} />
          <p id="setup-error" role="alert" className="min-h-5 text-sm text-bad">
            {tooShort ? "Use at least 10 characters." : mismatch ? "The two passwords do not match." : (error ?? "")}
          </p>
          <Button type="submit" variant="primary" size="lg" disabled={setUp.isPending || mismatch || tooShort}>
            {setUp.isPending ? "Creating the account…" : "Create the admin account"}
          </Button>
        </form>
      </Card>
    </main>
  );
}

function GoogleMark() {
  return (
    <svg aria-hidden viewBox="0 0 48 48" className="size-5">
      <path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z" />
      <path fill="#FF3D00" d="m6.3 14.7 6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z" />
      <path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-8l-6.5 5C9.5 39.6 16.2 44 24 44z" />
      <path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z" />
    </svg>
  );
}
