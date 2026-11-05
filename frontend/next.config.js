/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  swcMinify: true,
  // 不用 output: 'standalone'：实际部署是 Windows 原生 `next start`
  // （launcher 优先 .next-prod），standalone 与 `next start` 不兼容，
  // 每次启动都会告警 "next start" does not work with "output: standalone"。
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
