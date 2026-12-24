"use client";

import { Loading } from "@/components/loading";
import { type Me, useClients, useMe, useOverview, useSignOut } from "@athena/api-client";
import { CalendarDays, FilePlus2, Images, LayoutGrid, LogOut, Menu, Plus, Settings, Users, Wallet, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { type ReactNode, Suspense, useEffect, useState } from "react";

import { AssistantButton, AssistantDrawer, AssistantProvider } from "@/components/assistant";
import { Companion } from "@/components/companion";
import { ScrollToHash } from "@/components/scroll-to-hash";
import { isUnreachable, ServerUpdatingPage } from "@/components/server-status";

/** Brand-world colours for client initials (the prototype's tiles), picked by name. */
const TILE = ["#f4c27a", "#f4a3a3", "#a7d8c9", "#c4b5fd", "#f9e27d", "#9ccbf0"];
export function clientTile(name: string) {
  const n = [...name].reduce((a, c) => a + c.charCodeAt(0), 0);
  return TILE[n % TILE.length];
}

export function ClientInitial({ name, size = "sm" }: { name: string; size?: "sm" | "md" }) {
  return (
    <span
      aria-hidden
      className={`grid shrink-0 place-items-center font-bold text-black ${size === "sm" ? "size-[22px] rounded-[7px] text-[10.5px]" : "size-9 rounded-[10px] text-sm"}`}
      style={{ background: clientTile(name) }}
    >
      {name.trim().slice(0, 1).toUpperCase()}
    </span>
  );
}

function NavLink({ href, icon: Icon, label, current, badge }: { href: string; icon: typeof Users; label: string; current: boolean; badge?: ReactNode }) {
  return (
    <Link
      href={href}
      aria-current={current ? "page" : undefined}
      className={`flex items-center gap-3 rounded-[10px] px-2.5 py-2 text-[14.5px] font-medium transition-colors ${
        current ? "bg-raised text-fg" : "text-muted hover:bg-raised hover:text-fg"
      }`}
    >
      <Icon aria-hidden className={`size-[19px] shrink-0 ${current ? "text-accent" : ""}`} />
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {badge}
    </Link>
  );
}

function Count({ n }: { n: number }) {
  if (!n) return null;
  return <span className="rounded-full bg-accent-soft px-2 py-px font-mono text-[11.5px] text-accent">{n}</span>;
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <nav aria-label={title} className="flex flex-col gap-0.5">
      <p className="px-2.5 pb-1.5 pt-1 text-[11px] font-semibold uppercase tracking-[0.08em] text-muted">{title}</p>
      {children}
    </nav>
  );
}

function Sidebar({ user, onNavigate }: { user: Me; onNavigate: () => void }) {
  const path = usePathname();
  const router = useRouter();
  const signOut = useSignOut();
  const clients = useClients();
  const overview = useOverview();
  const o = overview.data;
  const recent = (clients.data ?? []).slice(0, 6);
  const at = (p: string) => (p === "/" ? path === "/" : path.startsWith(p));
  return (
    <div className="flex h-full flex-col gap-5 overflow-y-auto px-3.5 py-[18px]" onClickCapture={(e) => (e.target as HTMLElement).closest("a") && onNavigate()}>
      <Link href="/" className="flex w-fit items-center gap-2.5 px-1.5" aria-label="Athena home">
        <span aria-hidden className="display grid size-[30px] place-items-center rounded-[9px] bg-accent text-lg text-black">
          A
        </span>
        <b className="text-[17px] font-bold tracking-tight text-fg">Athena</b>
      </Link>

      <Link
        href="/campaigns/new/"
        className="flex items-center gap-2.5 rounded-[14px] border border-accent-line bg-gradient-to-r from-accent-soft to-transparent px-3.5 py-3 text-[15px] font-semibold text-accent transition-colors hover:border-accent"
      >
        <Plus aria-hidden className="size-[18px]" /> New campaign
      </Link>

      <Group title="Operations">
        <NavLink href="/" icon={LayoutGrid} label="Overview" current={at("/")} badge={<Count n={o?.need_you ?? 0} />} />
        <NavLink href="/clients/" icon={Users} label="Clients" current={at("/clients")} />
        <NavLink href="/schedule/" icon={CalendarDays} label="Schedule" current={at("/schedule")} />
        <NavLink href="/spend/" icon={Wallet} label="Spend" current={at("/spend")} />
      </Group>

      <Group title="Waiting for review">
        <NavLink href="/" icon={FilePlus2} label="Briefs to check" current={false} badge={<Count n={o?.briefs_to_check ?? 0} />} />
        <NavLink href="/" icon={Images} label="Posts to review" current={false} badge={<Count n={o?.posts_to_review ?? 0} />} />
      </Group>

      <Group title="Campaign workflow">
        <NavLink href="/campaigns/new/" icon={FilePlus2} label="New from a brief" current={at("/campaigns/new")} />
      </Group>

      {recent.length ? (
        <Group title="Recent clients">
          {recent.map((c) => (
            <Link key={c.id} href={`/clients/view/?id=${c.id}`} className="flex items-center gap-2.5 rounded-[10px] px-2.5 py-1.5 text-[13.5px] text-muted hover:bg-raised hover:text-fg">
              <ClientInitial name={c.name} />
              <span className="truncate">{c.name}</span>
            </Link>
          ))}
        </Group>
      ) : null}

      {user.role === "admin" ? (
        <Group title="Admin">
          <NavLink href="/settings/" icon={Settings} label="Settings" current={at("/settings")} />
        </Group>
      ) : null}

      <div className="mt-auto flex items-center gap-2.5 rounded-2xl border border-line bg-raised p-2.5">
        <span aria-hidden className="grid size-[38px] shrink-0 place-items-center rounded-full border-2 border-line-strong bg-[radial-gradient(circle_at_35%_30%,#3a3a3a,#141414)] font-bold">
          {user.display_name.slice(0, 1).toUpperCase()}
        </span>
        <div className="flex min-w-0 flex-1 flex-col leading-tight">
          <b className="truncate text-sm">{user.display_name}</b>
          <span className="truncate text-[12.5px] text-muted">{user.username}</span>
        </div>
        <button
          type="button"
          aria-label="Sign out"
          title="Sign out"
          className="grid size-9 place-items-center rounded-[10px] text-muted hover:bg-surface hover:text-fg"
          onClick={() => signOut.mutate(undefined, { onSuccess: () => router.replace("/sign-in/") })}
        >
          <LogOut aria-hidden className="size-4" />
        </button>
      </div>
    </div>
  );
}

/** Signed-in layout, following the prototype's shell: sidebar on desktop, a drawer on phones. */
export function AppShell({ children }: { children: (me: Me) => ReactNode }) {
  const me = useMe();
  const router = useRouter();
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (me.isSuccess && me.data === null) router.replace("/sign-in/");
  }, [me.isSuccess, me.data, router]);

  if (me.isError) {
    if (isUnreachable(me.error)) return <ServerUpdatingPage />;
    return (
      <main className="flex min-h-dvh items-center justify-center px-4 text-center">
        <p role="alert" className="text-bad">
          {me.error.message}
        </p>
      </main>
    );
  }
  if (!me.data) {
    return (
      <main className="flex min-h-dvh items-center justify-center" aria-busy="true">
        <Loading label="Opening Athena" />
      </main>
    );
  }
  const user = me.data;
  return (
    <AssistantProvider>
      <Shell user={user} open={open} setOpen={setOpen}>
        {children(user)}
      </Shell>
    </AssistantProvider>
  );
}

function Shell({
  user,
  open,
  setOpen,
  children,
}: {
  user: Me;
  open: boolean;
  setOpen: (v: boolean) => void;
  children: ReactNode;
}) {
  return (
    <div className="grid min-h-dvh lg:grid-cols-[264px_minmax(0,1fr)]">
      <aside className="sticky top-0 hidden h-dvh border-r border-line bg-sunken lg:block">
        <Sidebar user={user} onNavigate={() => {}} />
      </aside>
      {open ? (
        <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true" aria-label="Menu">
          <button type="button" aria-label="Close the menu" className="absolute inset-0 bg-black/60" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-[min(300px,86vw)] border-r border-line bg-sunken">
            <button
              type="button"
              aria-label="Close the menu"
              className="absolute right-3 top-4 z-10 grid size-9 place-items-center rounded-[10px] text-muted hover:text-fg"
              onClick={() => setOpen(false)}
            >
              <X aria-hidden className="size-5" />
            </button>
            <Sidebar user={user} onNavigate={() => setOpen(false)} />
          </aside>
        </div>
      ) : null}
      <div className="flex min-w-0 flex-col">
        <header className="sticky top-0 z-30 flex items-center gap-3 border-b border-line bg-bg/90 px-4 py-3 backdrop-blur lg:hidden">
          <button type="button" aria-label="Open the menu" className="grid size-9 place-items-center rounded-[10px] border border-line bg-raised" onClick={() => setOpen(true)}>
            <Menu aria-hidden className="size-5" />
          </button>
          <Link href="/" className="flex items-center gap-2" aria-label="Athena home">
            <span aria-hidden className="display grid size-7 place-items-center rounded-lg bg-accent text-base text-black">
              A
            </span>
            <b className="font-bold">Athena</b>
          </Link>
          <span className="flex-1" />
          <AssistantButton />
        </header>
        {/* A solid bar, like the phone header: the page scrolls beneath it, so no button is ever
            half-hidden under the Assistant button and still looks clickable. */}
        <div className="sticky top-0 z-20 hidden justify-end border-b border-line bg-bg/90 px-8 py-3 backdrop-blur lg:flex">
          <AssistantButton />
        </div>
        <main className="mx-auto flex w-full max-w-6xl flex-col gap-6 px-4 py-6 sm:px-6 lg:px-8 lg:pb-8 lg:pt-2">{children}</main>
      </div>
      <AssistantDrawer />
      <Companion />
      <Suspense fallback={null}>
        <ScrollToHash />
      </Suspense>
    </div>
  );
}
