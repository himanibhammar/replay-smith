/** @type {import('next').NextConfig} */
const snapshot = process.env.NEXT_PUBLIC_DATA_MODE === "snapshot";
export default {
  distDir: process.env.NEXT_DIST_DIR || ".next",
  reactStrictMode: true,
  poweredByHeader: false,
  // snapshot build: static pages only, no backend (every panel is STORED RESULT)
  ...(snapshot ? { output: "export", images: { unoptimized: true } } : {}),
};
