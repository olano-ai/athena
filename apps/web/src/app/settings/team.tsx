"use client";

import { type MemberLink, type TeamMember, useClients, useMe, useTeam } from "@athena/api-client";
import { Copy, UserPlus } from "lucide-react";
import { useState } from "react";

import { ResultBox } from "@/components/result-box";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

type Role = "admin" | "approver" | "producer";
const ROLE: Record<Role, string> = { admin: "Admin", approver: "Approver", producer: "Producer" };
const ROLE_HELP: Record<Role, string> = {
  admin: "sees every client and manages settings and the team",
  approver: "approves work for the clients ticked for them",
  producer: "makes work for the clients ticked for them",
};
const SELECT = "h-11 w-full min-w-0 rounded-control border border-line-strong bg-sunken px-2 text-base";

/** The one-time link, shown once: the admin sends it to the person themselves (ADR-0080). */
function LinkBox({ link, onClose }: { link: MemberLink; onClose: () => void }) {
  const [copied, setCopied] = useState(false);
  const url = link.one_time_link.startsWith("/") ? `${window.location.origin}${link.one_time_link}` : link.one_time_link;
  const what = link.purpose === "invite" ? "invite link" : "password reset link";
  return (
    <div role="status" className="flex flex-col gap-2 rounded-control border border-accent-line bg-sunken p-3">
      <p className="text-sm">
        Send this {what} to <b>{link.member.display_name}</b> ({link.member.username}). It works once, for {link.expires_in_days} days, and is not shown
        again.
      </p>
      <div className="flex flex-col gap-2 sm:flex-row">
        <Input readOnly value={url} aria-label={`${link.member.display_name}'s ${what}`} onFocus={(e) => e.currentTarget.select()} className="font-mono text-sm" />
        <Button
          type="button"
          variant="secondary"
          onClick={() => void navigator.clipboard?.writeText(url).then(() => setCopied(true))}
        >
          <Copy aria-hidden /> {copied ? "Copied" : "Copy"}
        </Button>
        <Button type="button" variant="ghost" onClick={onClose}>
          Done
        </Button>
      </div>
    </div>
  );
}

function AddPerson() {
  const { add } = useTeam();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("producer");
  const [link, setLink] = useState<MemberLink | null>(null);
  if (link) return <LinkBox link={link} onClose={() => setLink(null)} />;
  return (
    <form
      className="flex flex-col gap-3 rounded-control border border-line p-3"
      onSubmit={(e) => {
        e.preventDefault();
        add.mutate(
          { email: email.trim(), display_name: name.trim(), role },
          {
            onSuccess: (made) => {
              setLink(made);
              setName("");
              setEmail("");
              setRole("producer");
            },
          },
        );
      }}
    >
      <p className="font-medium">Add a person</p>
      <div className="grid gap-3 sm:grid-cols-[1fr_1fr_10rem]">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="new-name">Name</Label>
          <Input id="new-name" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="new-email">Email</Label>
          <Input id="new-email" type="email" required autoCapitalize="none" spellCheck={false} value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="new-role">Role</Label>
          <select id="new-role" className={SELECT} value={role} onChange={(e) => setRole(e.target.value as Role)}>
            {(Object.keys(ROLE) as Role[]).map((r) => (
              <option key={r} value={r}>
                {ROLE[r]}
              </option>
            ))}
          </select>
        </div>
      </div>
      <p className="text-xs text-muted">
        {ROLE[role]}: {ROLE_HELP[role]}. Athena makes an invite link for them to choose a password; you send it yourself.
      </p>
      <div>
        <Button type="submit" disabled={add.isPending || !name.trim() || !email.trim()}>
          <UserPlus aria-hidden /> {add.isPending ? "Adding…" : "Add and make an invite link"}
        </Button>
      </div>
      {add.error ? <ResultBox ok={false} title="Could not add that person" note={add.error.message} /> : null}
    </form>
  );
}

function Member({ m, isMe }: { m: TeamMember; isMe: boolean }) {
  const clients = useClients();
  const { assign, change, link } = useTeam();
  const [chosen, setChosen] = useState<string[]>(m.client_ids ?? []);
  const [shown, setShown] = useState<MemberLink | null>(null);
  const changed = [...chosen].sort().join() !== [...(m.client_ids ?? [])].sort().join();
  const error = assign.error ?? change.error ?? link.error;
  return (
    <li className={`flex flex-col gap-3 rounded-control border border-line p-3 ${m.active ? "" : "opacity-70"}`}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="font-medium">
          {m.display_name}
          {isMe ? <span className="text-muted"> (you)</span> : null}
        </span>
        <span className="text-xs text-muted">
          {m.username}
          {!m.active ? " · switched off" : !m.has_password ? " · has not chosen a password yet" : ""}
        </span>
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`role-${m.id}`}>Role</Label>
          <select
            id={`role-${m.id}`}
            aria-label={`${m.display_name}'s role`}
            className={`${SELECT} w-40`}
            value={m.role}
            disabled={change.isPending}
            onChange={(e) => change.mutate({ userId: m.id, body: { role: e.target.value as Role } })}
          >
            {(Object.keys(ROLE) as Role[]).map((r) => (
              <option key={r} value={r}>
                {ROLE[r]}
              </option>
            ))}
          </select>
        </div>
        {m.active ? (
          <Button size="sm" variant="secondary" disabled={link.isPending} onClick={() => link.mutate(m.id, { onSuccess: setShown })}>
            {m.has_password ? "Make a password reset link" : "Make a new invite link"}
          </Button>
        ) : null}
        {!isMe ? (
          <Button size="sm" variant="ghost" disabled={change.isPending} onClick={() => change.mutate({ userId: m.id, body: { active: !m.active } })}>
            {m.active ? "Switch account off" : "Switch account on"}
          </Button>
        ) : null}
      </div>
      {shown ? <LinkBox link={shown} onClose={() => setShown(null)} /> : null}
      {m.sees_all ? (
        <p className="text-sm text-muted">Admins see every client.</p>
      ) : (
        <fieldset className="flex flex-col gap-1">
          <legend className="text-sm">Clients {m.display_name} works on</legend>
          <div className="flex flex-wrap gap-x-4 gap-y-1">
            {(clients.data ?? []).map((c) => (
              <label key={c.id} className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="accent-[var(--athena-accent)]"
                  checked={chosen.includes(c.id)}
                  onChange={(e) => setChosen(e.target.checked ? [...chosen, c.id] : chosen.filter((x) => x !== c.id))}
                />
                {c.name}
              </label>
            ))}
          </div>
          <div className="pt-1">
            <Button size="sm" variant="secondary" disabled={!changed || assign.isPending} onClick={() => assign.mutate({ userId: m.id, clientIds: chosen })}>
              Save
            </Button>
          </div>
        </fieldset>
      )}
      {error ? <ResultBox ok={false} title="Could not do that" note={error.message} /> : null}
    </li>
  );
}

/** ADR-0080: everyone has their own account; ADR-0032: non-admins see only the clients ticked for them. */
export function Team() {
  const { list } = useTeam();
  const me = useMe();
  if (list.error) return <p className="text-sm text-muted">Only admins can see the team.</p>;
  return (
    <Card className="flex flex-col gap-3">
      <p className="text-sm text-muted">
        Everyone signs in with their own account. Add a person to make their invite link; they choose their own password, or sign in with Google when it is set
        up. A producer or approver sees only the clients ticked for them.
      </p>
      <AddPerson />
      <ul className="flex flex-col gap-2">
        {(list.data ?? []).map((m) => (
          <Member key={`${m.id}-${(m.client_ids ?? []).join()}`} m={m} isMe={me.data?.username === m.username} />
        ))}
      </ul>
    </Card>
  );
}
