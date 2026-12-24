import type { Metadata } from "next";

// The client's review page: never indexed, and never sends its address (which carries the link's key
// in the fragment) anywhere as a referrer.
export const metadata: Metadata = {
  title: "Review posts",
  description: "Review the posts your agency has prepared for you.",
  referrer: "no-referrer",
  robots: { index: false, follow: false },
};

export default function ReviewLayout({ children }: { children: React.ReactNode }) {
  return children;
}
