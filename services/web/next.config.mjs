/** Presentation only. The development ingress routes API and WebSocket traffic. */
const config = {
  output: 'export',
  productionBrowserSourceMaps: process.env.CAFE_WEB_COVERAGE === '1',
  reactStrictMode: true,
  poweredByHeader: false,
};
export default config;
