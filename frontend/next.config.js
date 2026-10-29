/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  swcMinify: true,
  output: 'standalone',
  // The dev server and the production build used to share `.next`, so
  // running `next build` while `next dev` was up overwrote the build
  // output and the production server then failed every dynamic route
  // with a 500 (measured 2026-10-29). Separate directories let both run
  // side by side, which is also what the shadow diff needs:
  //
  //   next dev                              -> .next
  //   NEXT_DIST_DIR=.next-prod next build   -> .next-prod
  //   NEXT_DIST_DIR=.next-prod next start   -> serves .next-prod
  distDir: process.env.NEXT_DIST_DIR || '.next',
}

module.exports = nextConfig
