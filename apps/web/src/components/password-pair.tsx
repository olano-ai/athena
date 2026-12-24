import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

/** A new password typed twice; shared by the setup screen and the invite page. */
export function PasswordPair({
  password,
  again,
  onPassword,
  onAgain,
}: {
  password: string;
  again: string;
  onPassword: (v: string) => void;
  onAgain: (v: string) => void;
}) {
  return (
    <>
      <div className="flex flex-col gap-2">
        <Label htmlFor="new-password">Password</Label>
        <Input
          id="new-password"
          type="password"
          autoComplete="new-password"
          required
          minLength={10}
          value={password}
          onChange={(e) => onPassword(e.target.value)}
          aria-describedby="new-password-hint"
        />
        <span id="new-password-hint" className="text-xs text-muted">
          At least 10 characters. A short sentence is easy to remember.
        </span>
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="new-password-again">Type it again</Label>
        <Input id="new-password-again" type="password" autoComplete="new-password" required value={again} onChange={(e) => onAgain(e.target.value)} />
      </div>
    </>
  );
}
