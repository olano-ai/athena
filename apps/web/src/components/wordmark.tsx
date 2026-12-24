export function Wordmark({ className = "" }: { className?: string }) {
  return (
    <span className={`display text-2xl tracking-wide text-fg ${className}`}>
      Athena<span className="text-accent">.</span>
    </span>
  );
}
