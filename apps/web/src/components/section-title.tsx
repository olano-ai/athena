import { Children, type ComponentType, type ReactNode } from "react";

/** "Brand library" → "brand-library", "Past their time (3)" → "past-their-time": a section's link name. */
export function sectionId(children: ReactNode): string | undefined {
  const text = Children.toArray(children)
    .filter((c) => typeof c === "string" || typeof c === "number")
    .join("");
  const slug = text
    .replace(/\(.*?\)/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return slug || undefined;
}

/**
 * The title of a section on any page: an accent icon tile and the title in the accent colour, as on
 * the brief screens. One pattern everywhere, so sections are easy to tell apart at a glance. Each
 * title is also the section's link target (#competitors, #brand-library), so links can open it.
 */
export function SectionTitle({
  icon: Icon,
  id,
  as: Tag = "h2",
  size = "md",
  children,
}: {
  icon: ComponentType<{ className?: string; "aria-hidden"?: boolean }>;
  id?: string;
  as?: "h2" | "h3";
  size?: "md" | "sm";
  children: ReactNode;
}) {
  return (
    <div className="flex items-center gap-3">
      <span
        className={`grid shrink-0 place-items-center rounded-control bg-accent-soft text-accent ${size === "sm" ? "size-8" : "size-10"}`}
      >
        <Icon aria-hidden className={size === "sm" ? "size-4" : "size-5"} />
      </span>
      <Tag
        id={id ?? sectionId(children)}
        tabIndex={-1}
        className={`display scroll-mt-20 leading-tight text-accent outline-none ${size === "sm" ? "text-lg" : "text-xl sm:text-2xl"}`}
      >
        {children}
      </Tag>
    </div>
  );
}
