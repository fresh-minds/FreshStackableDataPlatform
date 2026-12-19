# Marketing site: eu-sovereigndataplatform.com

A static site, Dutch first (plus a short English page at `/en/`), that
presents the platform for the Dutch market and links to the live public demo.
Seller: FreshMinds (public company details from freshminds.nl).

- `build.py`: generates `dist/` from the page functions in the file itself.
  Plain Python, no dependencies.
- `src/assets/`: stylesheet, favicon, screenshots (WebP), the social preview
  image `og.png`, the FreshMinds logo and the Poppins font (SIL Open Font
  License, see `fonts/LICENSE-Poppins.txt`). The look follows freshminds.nl:
  Poppins, blue `#2f45c2`, black, lavender `#d1d1ff`, one large rounded corner.
- `deploy.sh`: builds and installs the site on the relay VM in
  `/srv/eusdp-site`. Needs the relay admin SSH key.
- `edge/Caddyfile.excerpt`: the edge Caddy config for the site and the
  public demo (one-click sign-in, refusals for the shared demo account), and
  the routes of the MCP server (`/mcp`, its OAuth metadata, Keycloak's
  well-known rewrites and the client-registration rate limit).

`/ai/` (*AI-koppeling*) presents the platform's MCP server
(`platform-overlays/k3d-odap/24-mcp`, ADR-0015): what an AI assistant can do
with it, the governance, setup per client and example questions. The chat
example on that page and on the homepage (`chat_example()`) shows a real
result on the demo data (quarter 2026-Q2); update it when the data changes
much. Client setup steps name the menus of third-party apps, which change:
check them now and then.

No cookies, no analytics, no JavaScript and no external resources: the
edge sends a strict Content-Security-Policy (`default-src 'self'`, no inline
styles or scripts), so keep styles in `site.css` and never add `style="…"`.

Preview locally:

```bash
python3 build.py && python3 -m http.server 8000 --directory dist
```

The one-click demo button points to
`https://platform.eu-sovereigndataplatform.com/demo-login`; how that signs a
visitor in as `demo`/`demo` is described in
`platform-overlays/k3d-odap/README.md` (*Public demo*).

Before publishing changes to the text: claims about regulation are written
as "helps with", never as compliance or certification. The privacy statement
(`/privacy/`) describes the log retention only in general terms; agree on a
concrete period before adding one.
