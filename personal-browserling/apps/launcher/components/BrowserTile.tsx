import type { BrowserEntry } from "@/lib/browsers";

export function BrowserTile({ browser }: { browser: BrowserEntry }) {
  const disabled = !browser.url;

  const content = (
    <div className="flex h-full flex-col gap-3">
      <div className="flex items-center justify-between">
        <h2 className="text-xl font-semibold tracking-tight">{browser.name}</h2>
        <span
          aria-hidden
          className="rounded-full bg-zinc-800 px-2 py-0.5 text-xs text-zinc-400"
        >
          {browser.id}
        </span>
      </div>
      <p className="text-sm text-zinc-400">{browser.blurb}</p>
      <div className="mt-auto pt-3 text-sm font-medium text-zinc-200">
        {disabled ? (
          <span className="text-amber-400">
            Set NEXT_PUBLIC_CHROMIUM_URL to enable
          </span>
        ) : (
          <span>Open session →</span>
        )}
      </div>
    </div>
  );

  const baseClasses =
    "block rounded-2xl border border-zinc-800 bg-zinc-900/60 p-5 shadow-sm transition";

  if (disabled) {
    return (
      <div
        aria-disabled
        className={`${baseClasses} cursor-not-allowed opacity-60`}
      >
        {content}
      </div>
    );
  }

  return (
    <a
      href={browser.url}
      target="_blank"
      rel="noopener noreferrer"
      className={`${baseClasses} hover:border-zinc-700 hover:bg-zinc-900`}
    >
      {content}
    </a>
  );
}
