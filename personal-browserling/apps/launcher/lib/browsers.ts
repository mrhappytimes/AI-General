export type BrowserEntry = {
  id: string;
  name: string;
  blurb: string;
  url: string;
};

const chromiumUrl = process.env.NEXT_PUBLIC_CHROMIUM_URL ?? "";

export const BROWSERS: BrowserEntry[] = [
  {
    id: "chromium",
    name: "Chromium",
    blurb: "Persistent profile. Your logins, cookies, and history stick.",
    url: chromiumUrl,
  },
];
