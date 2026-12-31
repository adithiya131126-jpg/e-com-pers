# Superseded Netlify deployment notes

This file describes the earlier Netlify/storefront setup and is retained for repository history only. The current product is the STREETLANE AI SaaS dashboard, and the documented frontend target is Cloudflare Pages (static Vite build), not Workers or Netlify.

Use [CLOUDFLARE_PAGES_RENDER_DEPLOYMENT.md](CLOUDFLARE_PAGES_RENDER_DEPLOYMENT.md) and [RENDER_DEPLOYMENT.md](RENDER_DEPLOYMENT.md) for current frontend and API configuration. The SPA fallback is `frontend/public/_redirects`; set `VITE_API_URL` to the public Render API origin and configure `FRONTEND_SITE_URL`/`CORS_ORIGINS` to the Pages origin.
