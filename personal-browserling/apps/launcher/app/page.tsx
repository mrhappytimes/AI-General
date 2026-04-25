import { BrowserTile } from "@/components/BrowserTile";
import { BROWSERS } from "@/lib/browsers";

export default function HomePage() {
  return (
    <main className="mx-auto flex min-h-screen max-w-5xl flex-col px-6 py-12">
      <header className="mb-10">
        <h1 className="text-3xl font-bold tracking-tight">
          Personal Browserling
        </h1>
        <p className="mt-2 text-zinc-400">
          Pick a sandbox to open. Sessions are persistent — your logins and
          history stick between visits.
        </p>
      </header>

      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {BROWSERS.map((browser) => (
          <BrowserTile key={browser.id} browser={browser} />
        ))}
      </section>
    </main>
  );
}
