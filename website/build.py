#!/usr/bin/env python3
"""Build the marketing site of the EU Sovereign Data Platform into dist/.

    python3 build.py            # writes dist/
    ./deploy.sh                 # build + install on the edge server

Plain Python, no dependencies: every page is a function returning its main
content; layout() adds header, footer and metadata. The site has no cookies,
no analytics, no JavaScript and no external resources (fonts are self-hosted),
matching the Content-Security-Policy the edge Caddy sends.
"""
from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC, DIST = HERE / "src", HERE / "dist"

SITE = "https://eu-sovereigndataplatform.com"
PORTAL = "https://platform.eu-sovereigndataplatform.com"
DEMO_LOGIN = PORTAL + "/demo-login"
BRAND = "EU Sovereign Data Platform"
UPDATED = date(2026, 12, 18)

# Seller: public company details from freshminds.nl (chosen by the owner).
COMPANY = {
    "name": "FreshMinds",
    "street": "Dellaertweg 9-E",
    "city": "2316 WZ Leiden",
    "email": "hello@freshminds.nl",
    "phone": "+31 (0)85-303 1092",
    "phone_href": "+31853031092",
    "kvk": "80095119",
    "btw": "NL861553251B01",
    "site": "https://freshminds.nl/",
}
MAIL_DEMO = f"mailto:{COMPANY['email']}?subject=Gesprek%20over%20het%20EU%20Sovereign%20Data%20Platform"
MCP_URL = PORTAL + "/mcp"

NAV = [("/platform/", "Platform"), ("/soevereiniteit/", "Soevereiniteit"),
       ("/demo/", "Live demo"), ("/ai/", "AI-koppeling"), ("/aanpak/", "Aanpak"), ("/contact/", "Contact")]

LOGO = '<img class="logo" src="/assets/img/freshminds.png" alt="" width="44" height="44">'


def icon(name: str) -> str:
    paths = {
        "flow": '<path d="M4 6h10M4 12h16M4 18h7"/><circle cx="17" cy="6" r="2"/><circle cx="14" cy="18" r="2"/>',
        "db": '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
        "book": '<path d="M4 4h6a3 3 0 0 1 3 3v13a2 2 0 0 0-2-2H4z"/><path d="M20 4h-6a3 3 0 0 0-3 3v13a2 2 0 0 1 2-2h7z"/>',
        "lock": '<rect x="4" y="10" width="16" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>',
        "chart": '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
        "spark": '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6"/>',
        "scale": '<path d="M12 3v18M5 7h14M7 7l-3 7a3 3 0 0 0 6 0zM17 7l-3 7a3 3 0 0 0 6 0z"/>',
        "flag": '<path d="M5 21V4M5 4h11l-2 4 2 4H5"/>',
        "key": '<circle cx="8" cy="15" r="4"/><path d="m11 12 9-9M16 7l3 3"/>',
        "exit": '<path d="M14 4h5a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1h-5"/><path d="M10 16l4-4-4-4M14 12H3"/>',
        "server": '<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01"/>',
        "eye": '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
        "search": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
        "graph": '<circle cx="5" cy="12" r="2.5"/><circle cx="19" cy="5" r="2.5"/><circle cx="19" cy="19" r="2.5"/><path d="M7.3 11 16.7 6M7.3 13l9.4 5"/>',
        "code": '<path d="m8 8-5 4 5 4M16 8l5 4-5 4M14 4l-4 16"/>',
        "box": '<path d="M3 7l9-4 9 4-9 4zM3 7v10l9 4 9-4V7M12 11v10"/>',
    }
    return (f'<span class="icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{paths[name]}</svg></span>')


def shot(img: str, alt: str, caption: str = "", w: int = 1600, h: int = 1000) -> str:
    cap = f"<figcaption>{caption}</figcaption>" if caption else ""
    return (f'<figure class="shot">'
            f'<img src="/assets/img/{img}" alt="{alt}" width="{w}" height="{h}" loading="lazy" decoding="async">{cap}</figure>')


def demo_buttons(primary_label: str = "Open de live demo") -> str:
    return (f'<div class="actions"><a class="btn btn-primary" href="{DEMO_LOGIN}">{primary_label} <span aria-hidden="true">→</span></a>'
            f'<a class="btn btn-ghost" href="{MAIL_DEMO}">Plan een gesprek</a></div>'
            '<p class="creds">Je logt automatisch in met het openbare demo-account '
            '<span class="cred">demo</span> / <span class="cred">demo</span></p>')


def chat_example() -> str:
    """A real exchange with the MCP server on the demo data (query_metrics, quarter 2026-Q2)."""
    rows = [("Nederland", "133,6"), ("Estland", "119,9"), ("IJsland", "118,9")]
    trs = "".join(f"<tr><td>{c}</td><td>{v}</td></tr>" for c, v in rows)
    return f"""<figure class="chat" aria-label="Voorbeeld van een gesprek met een AI-assistent via MCP">
  <p class="q">Welk Europees land heeft de meeste open-source ontwikkelaars per 1000 inwoners?</p>
  <p class="tool">query_metrics · developers_per_1000_inhabitants per land<br>uitgevoerd in Trino als <b>demo</b> · 0,7 s</p>
  <div class="table-wrap"><table><thead><tr><th scope=col>Land</th><th scope=col>Per 1000 inwoners</th></tr></thead><tbody>{trs}</tbody></table></div>
  <p class="a">Nederland, met ongeveer 134 ontwikkelaars per 1000 inwoners in het tweede kwartaal van 2026, gevolgd door Estland en IJsland.
  Dit is een momentopname van het laatste kwartaal, met de vaste definitie uit de semantische laag.</p>
  <figcaption class="small muted">Echte uitkomst op de demodata (GitHub Innovation Graph).</figcaption>
 </figure>"""


def layout(path: str, title: str, description: str, body: str, lang: str = "nl") -> str:
    full = f"{title} · {BRAND}" if title else f"{BRAND}: data- en AI-platform onder eigen regie"
    nav = "".join(f'<a href="{href}"{" aria-current=page" if path.startswith(href) else ""}>{label}</a>'
                  for href, label in NAV)
    alt_lang = ('<a class="lang" href="/" hreflang="nl" lang="nl">Nederlands</a>' if lang == "en"
                else '<a class="lang" href="/en/" hreflang="en" lang="en">English</a>')
    year = UPDATED.year
    c = COMPANY
    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{full}</title>
<meta name="description" content="{description}">
<link rel="canonical" href="{SITE}{path}">
<link rel="alternate" hreflang="nl" href="{SITE}/">
<link rel="alternate" hreflang="en" href="{SITE}/en/">
<link rel="icon" href="/assets/favicon.svg" type="image/svg+xml">
<link rel="preload" href="/assets/fonts/poppins-latin-700.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="/assets/fonts/poppins-latin-400.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/assets/site.css">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{BRAND}">
<meta property="og:title" content="{full}">
<meta property="og:description" content="{description}">
<meta property="og:url" content="{SITE}{path}">
<meta property="og:image" content="{SITE}/assets/img/og.png">
<meta property="og:locale" content="{'en_GB' if lang == 'en' else 'nl_NL'}">
<meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#2f45c2">
</head>
<body>
<a class="skip" href="#main">{'Skip to content' if lang == 'en' else 'Naar de inhoud'}</a>
<header class="site-header"><div class="wrap">
 <a class="brand" href="/">{LOGO}<span>{BRAND}<small>door {c['name']}</small></span></a>
 <nav class="nav" aria-label="Hoofdmenu">{nav}{alt_lang}
  <a class="btn btn-primary btn-sm" href="{DEMO_LOGIN}">Open demo</a></nav>
 <details class="menu"><summary>Menu</summary><nav aria-label="Menu">{nav}{alt_lang}
  <a href="{DEMO_LOGIN}"><b>Open de live demo →</b></a></nav></details>
</div></header>
<main id="main">
{body}
</main>
<footer class="site-footer"><div class="wrap">
 <div class="footer-grid">
  <div><a class="brand" href="/">{LOGO}<span>{BRAND}</span></a>
   <p class="small muted mt-s">Een compleet data- en AI-platform op open source, in Europa en onder eigen regie. Een propositie van <a href="{c['site']}">{c['name']}</a>.</p></div>
  <div><h3>Platform</h3><ul><li><a href="/platform/">Onderdelen</a></li><li><a href="/soevereiniteit/">Soevereiniteit &amp; compliance</a></li><li><a href="/aanpak/">Aanpak</a></li><li><a href="/demo/">Live demo</a></li><li><a href="/ai/">AI-koppeling (MCP)</a></li></ul></div>
  <div><h3>Over</h3><ul><li><a href="/contact/">Contact</a></li><li><a href="/privacy/">Privacyverklaring</a></li><li><a href="/en/" lang="en">English</a></li></ul></div>
  <div><h3>Contact</h3><ul><li><a href="mailto:{c['email']}">{c['email']}</a></li><li><a href="tel:{c['phone_href']}">{c['phone']}</a></li><li>{c['street']}, {c['city']}</li></ul></div>
 </div>
 <div class="legal"><span>© {year} {c['name']}</span><span>KVK {c['kvk']}</span><span>BTW {c['btw']}</span><span>Geen cookies, geen tracking</span></div>
</div></footer>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
def home() -> str:
    return f"""
<section class="hero"><div class="wrap hero-grid">
 <div>
  <span class="eyebrow">Open source · Europees · Onder eigen regie</span>
  <h1>Je data- en AI-platform, in Europa en in eigen hand.</h1>
  <p class="lead">Een compleet dataplatform op bewezen open-source componenten: van inname en lakehouse tot datacatalogus,
  dashboards en een AI-assistent die je data kent. Zonder Amerikaanse cloud, zonder vendor lock-in, met een exitstrategie die er al in zit.</p>
  {demo_buttons()}
 </div>
 <div>{shot("portal.webp", "Het portaal van het EU Sovereign Data Platform met tegels voor alle onderdelen")}</div>
</div></section>

<section class="dark"><div class="wrap">
 <div class="section-head"><span class="eyebrow">Waarom nu</span>
  <h2>Regie over data is geen bijzaak meer</h2></div>
 <div class="grid g3 numbered">
  <div class="card"><h3>Nieuwe plichten</h3><p>De Cyberbeveiligingswet (de Nederlandse invulling van NIS2) geldt sinds 15 augustus 2026, zonder overgangstermijn.
  Daarnaast vragen DORA, de AI Act en de AVG om aantoonbare grip op waar data staat en wie erbij kan.</p></div>
  <div class="card"><h3>Afhankelijkheid</h3><p>De Tweede Kamer vroeg in maart 2025 om risicoanalyses en exitstrategieën voor overheidssystemen bij
  Amerikaanse techbedrijven. Reden: via de US CLOUD Act kunnen die bedrijven verplicht worden data af te geven, ook als die in Europa staat.</p></div>
  <div class="card"><h3>Eigendom telt</h3><p>Wie de infrastructuur bezit, bepaalt uiteindelijk de toegang. De discussie over de overname van
  DigiD-leverancier Solvinity liet zien hoe snel dat een bestuurlijke vraag wordt.</p></div>
 </div>
</div></section>

<section class="blue"><div class="wrap">
 <div class="section-head"><span class="eyebrow">Het platform</span>
  <h2>Alles wat een datateam nodig heeft, in één samenhangend geheel</h2>
  <p class="lead">Geen losse proeftuin, maar een werkend platform met één login, één catalogus en toegangsregels die overal gelden.</p></div>
 <div class="grid g3 numbered">
  <div class="card"><h3>Inname &amp; orkestratie</h3><p>Pipelines plannen en bewaken, transformaties als code met tests en documentatie.</p>
   <div class="tags"><span class="tag">Apache Airflow</span><span class="tag">dbt</span></div></div>
  <div class="card"><h3>Lakehouse</h3><p>Open tabelformaten op S3-opslag, met één SQL-engine voor brons-, zilver- en goudlagen.</p>
   <div class="tags"><span class="tag">Trino</span><span class="tag">Delta Lake</span><span class="tag">MinIO</span><span class="tag">Hive Metastore</span></div></div>
  <div class="card"><h3>Catalogus &amp; governance</h3><p>Lineage van bron tot dashboard, eigenaarschap, begrippenlijst, datakwaliteit en een ontologie van je domein.</p>
   <div class="tags"><span class="tag">OpenMetadata</span><span class="tag">Apache Ossie</span></div></div>
  <div class="card"><h3>Toegang per dataproduct</h3><p>Single sign-on en beleidsregels als code. Gebruikers vragen toegang aan, eigenaren keuren goed, de regels gaan direct in.</p>
   <div class="tags"><span class="tag">Keycloak</span><span class="tag">Open Policy Agent</span></div></div>
  <div class="card"><h3>Analyse &amp; dashboards</h3><p>Dashboards en SQL voor analisten, notebooks voor data scientists, op dezelfde gegevens en met dezelfde rechten.</p>
   <div class="tags"><span class="tag">Apache Superset</span><span class="tag">JupyterHub</span></div></div>
  <div class="card"><h3>AI op je eigen data</h3><p>Een assistent die vragen in gewone taal beantwoordt met SQL op je platform, met lokale taalmodellen en volledige tracing.</p>
   <div class="tags"><span class="tag">nao</span><span class="tag">LiteLLM</span><span class="tag">Langfuse</span><span class="tag">Lokale LLM's</span></div></div>
 </div>
 <p class="small muted mt-m">Draait op Kubernetes met de open-source operators van het Stackable Data Platform. Monitoring en logging met Prometheus, Grafana en OpenSearch.
 <a href="/platform/">Bekijk alle onderdelen →</a></p>
</div></section>

<section class="alt"><div class="wrap split">
 <div><span class="eyebrow">Eén waarheid</span>
  <h2>Eén definitie per KPI, voor mensen én AI</h2>
  <p class="lead">Wat is “actieve gebruiker”, “dichtheid” of “marktaandeel”? Je legt het één keer vast in een semantische laag.</p>
  <ul class="checks">
   <li>Metrics en hun formules in dbt, uitgewisseld via de open standaard Apache Ossie</li>
   <li>Een ontologie van je domein, gekoppeld aan tabellen, kolommen en de begrippenlijst in de catalogus</li>
   <li>De AI-assistent gebruikt dezelfde definities, zodat antwoorden kloppen met je dashboards</li>
  </ul></div>
 {shot("semantic.webp", "De semantische laag: een conceptgraaf van de ontologie met kwartaalobservaties en entiteiten")}
</div></section>

<section class="lavender"><div class="wrap split">
 <div><span class="eyebrow">AI-koppeling (MCP)</span>
  <h2>Je eigen AI-assistent aan je data, met jouw rechten</h2>
  <p class="lead">Koppel Claude, ChatGPT, Copilot in VS Code of een andere assistent via de open standaard MCP.
  Hij zoekt in de catalogus, rekent met de vaste KPI-definities en vraagt data op, altijd als jij.</p>
  <ul class="checks">
   <li>Inloggen via de eigen inlogdienst van het platform; de AI krijgt je wachtwoord nooit</li>
   <li>Elke query draait als jij: de toegangsregels gelden per tabel en kolom, ook voor de AI</li>
   <li>Alleen lezen, met limieten, en elke aanroep wordt vastgelegd</li>
  </ul>
  <div class="actions"><a class="btn btn-primary" href="/ai/">Zo koppel je je assistent <span aria-hidden="true">→</span></a></div></div>
 {chat_example()}
</div></section>

<section><div class="wrap split rev">
 {shot("lineage.webp", "Lineage in OpenMetadata: van ruwe bron via zilver en goud tot het dashboard")}
 <div><span class="eyebrow">Transparant</span>
  <h2>Van bron tot dashboard navolgbaar</h2>
  <p class="lead">Elke tabel heeft een eigenaar, een domein, een classificatie en een volledige herkomst. Zo beantwoord je de vraag van een auditor in minuten in plaats van weken.</p>
  <ul class="checks">
   <li>Automatische lineage uit dbt, Airflow en Superset</li>
   <li>Classificaties (zoals persoonsgegevens) en kwaliteitstests zichtbaar per dataset</li>
   <li>Toegangsaanvragen per dataproduct, met goedkeuring door de eigenaar</li>
  </ul></div>
</div></section>

<section class="lavender"><div class="wrap">
 <div class="section-head"><span class="eyebrow">Aanpak</span><h2>In drie stappen naar productie</h2></div>
 <div class="steps">
  <div class="step"><div class="meta">± 6 weken</div><h3>Pilot</h3><p>Eén concrete use case live op jouw infrastructuur of bij een Europese cloudaanbieder naar keuze, met je eigen data.</p></div>
  <div class="step"><div class="meta">Inrichting</div><h3>Productie</h3><p>Beveiliging, koppelingen met bronnen en identiteit, beheerprocessen en overdracht aan je team.</p></div>
  <div class="step"><div class="meta">Doorlopend</div><h3>Beheer &amp; groei</h3><p>Updates, monitoring en ondersteuning, en nieuwe dataproducten in je eigen tempo. Zelf beheren kan ook.</p></div>
 </div>
 <p class="mt-m"><a href="/aanpak/">Meer over de aanpak →</a></p>
</div></section>

<section><div class="wrap"><div class="cta-band">
 <div><h2>Zie het zelf, nu meteen</h2><p>De live demo draait op echte open data over open source in Europa. Eén klik en je bent binnen.</p></div>
 <div class="actions"><a class="btn btn-light" href="{DEMO_LOGIN}">Open de live demo</a><a class="btn btn-outline-light" href="/demo/">Wat zie ik?</a></div>
</div></div></section>
"""


def platform() -> str:
    layers = [
        ("Toegang &amp; identiteit", "Keycloak voor single sign-on over alle onderdelen. Rollen en groepen uit je eigen identiteitsomgeving (bijvoorbeeld Entra ID of een andere OIDC/SAML-bron) via federatie."),
        ("Beleid", "Open Policy Agent bepaalt per gebruiker welke catalogi, schema's, tabellen en kolommen zichtbaar zijn in Trino. Toegang per dataproduct, aan te vragen en goed te keuren in de catalogus."),
        ("Analyse &amp; AI", "Apache Superset voor dashboards en SQL, JupyterHub voor notebooks, en nao: een AI-assistent die vragen in gewone taal vertaalt naar SQL. Taalmodellen via LiteLLM, lokaal of bij een Europese aanbieder; tracing met Langfuse."),
        ("Semantische laag", "Metrics en definities in dbt, uitgewisseld als Apache Ossie. Een ontologie van je domein, gekoppeld aan tabellen en kolommen in de catalogus."),
        ("Catalogus &amp; governance", "OpenMetadata: zoeken, lineage, eigenaarschap, domeinen en dataproducten, begrippenlijst, classificaties, datakwaliteit en toegangsaanvragen."),
        ("Transformatie &amp; orkestratie", "dbt voor transformaties als code (met tests en documentatie), Apache Airflow voor planning en bewaking van pipelines."),
        ("Query &amp; verwerking", "Trino als gedistribueerde SQL-engine over alle lagen; Apache Spark voor zware batchverwerking."),
        ("Opslag", "S3-compatibele objectopslag (MinIO) met open tabelformaten (Delta Lake, Parquet) en de Hive Metastore. Je data staat in open formaten, leesbaar zonder ons."),
        ("Fundament", "Kubernetes met de open-source operators van het Stackable Data Platform. Monitoring met Prometheus en Grafana, centrale logging met OpenSearch, versleuteld verkeer met een eigen certificaatautoriteit."),
    ]
    stack = "".join(f'<div class="layer"><b>{n}</b><p>{d}</p></div>' for n, d in layers)
    return f"""
<section class="page-hero"><div class="wrap">
 <span class="eyebrow">Platform</span>
 <h1>Bewezen open source, als één platform opgeleverd</h1>
 <p class="lead">Elk onderdeel is een gangbaar open-source project met een actieve gemeenschap. Wij leveren ze als samenhangend geheel:
 één login, één catalogus, één set toegangsregels, en alles als code beschreven.</p>
 {demo_buttons("Bekijk het in de demo")}
</div></section>

<section class="tight"><div class="wrap">
 <div class="section-head"><h2>Opbouw in lagen</h2><p class="muted">Van fundament (onder) tot gebruiker (boven).</p></div>
 <div class="stack">{stack}</div>
</div></section>

<section class="alt"><div class="wrap">
 <div class="section-head"><h2>Waar het draait</h2><p class="lead">Jij kiest de infrastructuur. Het platform is overal hetzelfde.</p></div>
 <div class="grid g3">
  <div class="card">{icon("server")}<h3>Eigen datacenter</h3><p>Op je eigen Kubernetes-cluster, volledig binnen je eigen netwerk en beheerprocessen.</p></div>
  <div class="card">{icon("flag")}<h3>Europese cloud</h3><p>Bij een Europese cloudaanbieder naar keuze, onder Europese jurisdictie.</p></div>
  <div class="card">{icon("exit")}<h3>Wisselen kan</h3><p>Omdat alles als code is vastgelegd en data in open formaten staat, verhuis je zonder herbouw naar een andere omgeving.</p></div>
 </div>
</div></section>

<section><div class="wrap split">
 <div><span class="eyebrow">Beveiliging</span><h2>Veilig ingericht vanaf de eerste dag</h2>
  <ul class="checks">
   <li>Single sign-on; geen losse wachtwoorden per tool</li>
   <li>Rechten tot op kolomniveau, afgedwongen in de query-engine zelf</li>
   <li>Versleuteld verkeer tussen alle onderdelen</li>
   <li>Centrale logging en monitoring, voor beheer en voor audits</li>
   <li>Alle configuratie als code: reviewbaar, herhaalbaar en terug te draaien</li>
  </ul></div>
 {shot("lineage.webp", "Een tabel in de catalogus met eigenaar, domein, tier en lineage")}
</div></section>

<section><div class="wrap"><div class="cta-band">
 <div><h2>Benieuwd hoe het in jouw omgeving past?</h2><p>We denken graag mee over je architectuur, bronnen en eisen.</p></div>
 <div class="actions"><a class="btn btn-light" href="{MAIL_DEMO}">Plan een gesprek</a><a class="btn btn-outline-light" href="{DEMO_LOGIN}">Open de demo</a></div>
</div></div></section>
"""


def sovereignty() -> str:
    rows = [
        ("AVG", "Persoonsgegevens verwerken met een doel, minimaal en beveiligd.",
         "Data blijft in de omgeving die jij kiest. Classificaties markeren persoonsgegevens; toegang per dataproduct en per kolom; volledige lineage."),
        ("Cyberbeveiligingswet (NIS2)", "Sinds 15 augustus 2026: zorgplicht, meldplicht en verantwoordelijkheid van het bestuur.",
         "Toegangsbeheer, logging, monitoring en configuratie als code geven je de onderbouwing voor je maatregelen."),
        ("DORA", "Digitale weerbaarheid in de financiële sector, inclusief beheersing van ICT-derden.",
         "Minder afhankelijkheid van één leverancier; exitplan en herstel zijn uitvoerbaar omdat alles open en reproduceerbaar is."),
        ("AI Act", "Transparantie en toezicht op AI-toepassingen, afhankelijk van het risico.",
         "Lokale of Europese taalmodellen, met tracing van elke vraag en elk antwoord, en vaste definities in de semantische laag."),
        ("Data Act", "Overstappen tussen cloudaanbieders moet eenvoudiger worden.",
         "Open formaten en open source maken overstappen een verhuizing in plaats van een migratieproject."),
    ]
    trs = "".join(f"<tr><th scope=row>{a}</th><td>{b}</td><td>{c}</td></tr>" for a, b, c in rows)
    return f"""
<section class="page-hero"><div class="wrap">
 <span class="eyebrow">Soevereiniteit &amp; compliance</span>
 <h1>Soevereiniteit is meer dan een datacenter in Europa</h1>
 <p class="lead">Het gaat om drie vragen: onder welk recht valt je leverancier, wie beheert de omgeving, en kun je weg als dat nodig is?
 Dit platform is ontworpen om op alle drie “ja, wij” te antwoorden.</p>
</div></section>

<section class="tight"><div class="wrap"><div class="grid g3">
 <div class="card">{icon("scale")}<h3>Jurisdictie</h3><p>Een Amerikaanse aanbieder kan via de US CLOUD Act verplicht worden gegevens af te geven, ook als die in een Europees datacenter staan.
 Met Europese infrastructuur en open source zonder Amerikaanse moedermaatschappij voorkom je dat.</p></div>
 <div class="card">{icon("key")}<h3>Operationele regie</h3><p>Jij bepaalt wie beheert, wie de sleutels heeft en waar logbestanden staan. Geen beheertoegang vanaf een ander continent, geen verplichte telemetrie.</p></div>
 <div class="card">{icon("exit")}<h3>Technische onafhankelijkheid</h3><p>Open formaten, standaard-SQL en open-source licenties. Geen licentiekosten per gebruiker en geen gesloten formaat waar je data in vastzit.</p></div>
</div></div></section>

<section class="alt"><div class="wrap">
 <div class="section-head"><h2>Hoe het platform helpt bij regelgeving</h2>
  <p class="muted">Een platform maakt je niet vanzelf compliant: dat doen je processen en je organisatie. Wel geeft het je de technische bouwstenen en het bewijs.</p></div>
 <div class="table-wrap"><table>
  <thead><tr><th scope=col>Regelgeving</th><th scope=col>Waar het om gaat</th><th scope=col>Wat het platform biedt</th></tr></thead>
  <tbody>{trs}</tbody></table></div>
</div></section>

<section><div class="wrap split">
 <div><span class="eyebrow">Exitstrategie</span><h2>Ingebouwd, niet achteraf</h2>
  <p class="lead">De Tweede Kamer vraagt om exitstrategieën voor kritieke systemen. Hier is die strategie onderdeel van het ontwerp.</p>
  <ul class="checks">
   <li>Data in Parquet en Delta Lake: leesbaar met elke moderne data-engine</li>
   <li>Transformaties en definities als code in je eigen Git-repository</li>
   <li>Infrastructuur en configuratie reproduceerbaar op elk Kubernetes-cluster</li>
   <li>Geen afhankelijkheid van ons: je team kan het platform zelf beheren</li>
  </ul></div>
 <div class="note"><h3>Zie het in de praktijk</h3>
  <p>In de live demo zie je hoe data van bron tot dashboard in open formaten staat, met transformaties en definities als code.
  Alles wat je daar ziet, draait in productie op de infrastructuur die jij kiest.</p>
  <p class="mb-0"><a href="/demo/">Naar de live demo →</a></p></div>
</div></section>

<section><div class="wrap"><div class="cta-band">
 <div><h2>Je exitstrategie concreet maken?</h2><p>We brengen in een gesprek in kaart welke data en processen je zelf in de hand wilt hebben.</p></div>
 <div class="actions"><a class="btn btn-light" href="{MAIL_DEMO}">Plan een gesprek</a></div>
</div></div></section>
"""


def demo() -> str:
    tour = [
        ("Het portaal", "Alle onderdelen achter één login. De tegels brengen je naar de tools; de zoekbalk doorzoekt dashboards, tabellen en pipelines."),
        ("Het dashboard", "<b>Superset</b> → dashboard <i>Open source usage in Europe</i>: ontwikkelaars, repositories en licenties per land en kwartaal, Europa tegenover de rest van de wereld."),
        ("De herkomst", "<b>OpenMetadata</b> → tabel <i>mart_oss_country_quarter</i> → tab <i>Lineage</i>: van de ruwe GitHub-bestanden via de zilverlaag naar het dashboard, met eigenaar, domein en classificaties."),
        ("De semantische laag", "<b>Semantic layer</b> in het portaal: de ontologie als graaf, elke KPI met zijn formule, en welke kolom wat betekent."),
        ("Vraag het de AI", "<b>nao</b>: stel een vraag in gewone taal, bijvoorbeeld <i>“Welk Europees land heeft de meeste open-source ontwikkelaars per 1000 inwoners?”</i> en bekijk de SQL die het antwoord oplevert."),
        ("De pipeline", "<b>Airflow</b> → DAG <i>DFU_opensource_usage</i>: inname, dbt-transformaties, tests, documentatie en catalogus in één wekelijkse run."),
    ]
    steps = "".join(f"<li><div><h3>{t}</h3><p>{d}</p></div></li>" for t, d in tour)
    return f"""
<section class="page-hero"><div class="wrap split">
 <div><span class="eyebrow">Live demo</span>
  <h1>Probeer het platform, zonder aanmelden</h1>
  <p class="lead">Een volledig werkende omgeving met echte open data: de GitHub Innovation Graph (CC0) over open-source activiteit in Europa,
  van ruwe bestanden tot dashboard, catalogus en AI-assistent.</p></div>
 <div class="demo-box">
  <span class="badge">● Openbaar demo-account</span>
  <dl><dt>Gebruikersnaam</dt><dd>demo</dd><dt>Wachtwoord</dt><dd>demo</dd></dl>
  <a class="btn btn-primary" href="{DEMO_LOGIN}">Open de live demo <span aria-hidden="true">→</span></a>
  <p class="small muted mt-s mb-0">De knop logt je automatisch in. Het adres van het portaal is
  <a href="{PORTAL}/">platform.eu-sovereigndataplatform.com</a>.</p>
 </div>
</div></section>

<section class="tight"><div class="wrap">
 <div class="section-head"><h2>Een rondleiding in zes stappen</h2></div>
 <ol class="tour">{steps}</ol>
</div></section>

<section class="alt"><div class="wrap split">
 <div><h2>Goed om te weten</h2>
  <ul class="checks">
   <li><b>Het account is gedeeld.</b> Iedereen logt in als <span class="cred">demo</span>. Andere bezoekers kunnen zien wat je in de AI-chat vraagt: vul geen persoonsgegevens of vertrouwelijke informatie in.</li>
   <li><b>Alleen lezen.</b> Je kunt alles bekijken en query's uitvoeren, maar niets wijzigen, starten of verwijderen.</li>
   <li><b>Niet alles is open.</b> Notebooks (code uitvoeren), uploads, logbestanden, objectopslag, de AI-gateway en LLM-tracing zijn niet beschikbaar met het gedeelde account. Die laten we graag zien in een begeleide demo.</li>
   <li><b>Je eigen AI-assistent.</b> Koppel Claude, ChatGPT of VS Code aan de demo via MCP. Zie <a href="/ai/">AI-koppeling</a>.</li>
   <li><b>Beschikbaarheid.</b> De demo is soms even niet bereikbaar, bijvoorbeeld tijdens onderhoud.</li>
  </ul></div>
 {shot("superset.webp", "Het Superset-dashboard Open Source Usage in Europe in de demo")}
</div></section>

<section><div class="wrap"><div class="cta-band">
 <div><h2>Liever een begeleide demo met je eigen vragen?</h2><p>Dan laten we ook notebooks, toegangsaanvragen en het beheer zien.</p></div>
 <div class="actions"><a class="btn btn-light" href="{MAIL_DEMO}">Plan een gesprek</a></div>
</div></div></section>
"""


def approach() -> str:
    faq = [
        ("Wat kost het?", "De kerncomponenten zijn open source: je betaalt geen licentiekosten per gebruiker, per query of per gigabyte. "
         "Je betaalt voor je infrastructuur en voor onze diensten: een vaste prijs voor de pilot, daarna inrichting en beheer naar keuze. We maken graag een voorstel op maat."),
        ("Waar draait het platform?", "Op elk Kubernetes-cluster: in je eigen datacenter of bij een Europese cloudaanbieder naar keuze. Wij adviseren over de keuze, maar leggen je niets op."),
        ("Kunnen we het zelf beheren?", "Ja. Alles is als code beschreven en gedocumenteerd. We dragen over aan je eigen team, of we beheren het voor je; ook een mengvorm kan."),
        ("Hoe sluit het aan op wat we al hebben?", "Via standaarden: OIDC/SAML voor identiteit, S3 en JDBC/SQL voor data, en connectors voor gangbare bronnen. In de pilot koppelen we je belangrijkste bron."),
        ("Wat als we later willen overstappen?", "Je data staat in open formaten, je logica in je eigen Git-repository. Overstappen naar een andere omgeving of leverancier is een verhuizing, geen herbouw."),
        ("Is het geschikt voor gevoelige gegevens?", "Het platform is gebouwd voor fijnmazige toegang, classificatie, logging en versleuteling. Of het past bij jouw eisen bespreken we graag concreet, inclusief je informatiebeveiligingsbeleid."),
    ]
    items = "".join(f"<details><summary>{q}</summary><p>{a}</p></details>" for q, a in faq)
    return f"""
<section class="page-hero"><div class="wrap">
 <span class="eyebrow">Aanpak</span>
 <h1>Klein beginnen, direct waarde, zonder lock-in</h1>
 <p class="lead">We starten met één use case die ertoe doet en bouwen van daaruit door. Na elke stap kun je zelf verder, met ons of zonder ons.</p>
</div></section>

<section class="tight"><div class="wrap"><div class="steps">
 <div class="step"><div class="meta">± 6 weken · vaste prijs</div><h3>Pilot</h3>
  <p>Het platform op jouw infrastructuur of bij een Europese cloudaanbieder, gekoppeld aan je identiteitsomgeving en één belangrijke bron.
  Resultaat: een eerste dataproduct met dashboard, lineage en toegangsregels, en een besluit op basis van feiten.</p></div>
 <div class="step"><div class="meta">Inrichting</div><h3>Productie</h3>
  <p>Beveiliging en beheer op productieniveau, back-up en herstel, monitoring, extra bronnen en dataproducten,
  en opleiding van je beheerders en datateams.</p></div>
 <div class="step"><div class="meta">Doorlopend</div><h3>Beheer &amp; doorontwikkeling</h3>
  <p>Updates van alle componenten, monitoring en ondersteuning met afspraken over beschikbaarheid. Of we dragen volledig over aan je eigen team.</p></div>
</div></div></section>

<section class="alt"><div class="wrap">
 <div class="section-head"><h2>Veelgestelde vragen</h2></div>
 <div class="faq prose">{items}</div>
</div></section>

<section><div class="wrap"><div class="cta-band">
 <div><h2>Een pilot verkennen?</h2><p>Vertel ons over je use case, dan denken we mee over een eerste stap.</p></div>
 <div class="actions"><a class="btn btn-light" href="{MAIL_DEMO}">Neem contact op</a><a class="btn btn-outline-light" href="{DEMO_LOGIN}">Open de demo</a></div>
</div></div></section>
"""


def contact() -> str:
    c = COMPANY
    return f"""
<section class="page-hero"><div class="wrap split">
 <div><span class="eyebrow">Contact</span>
  <h1>Laten we kennismaken</h1>
  <p class="lead">Het {BRAND} is een propositie van {c['name']}, een Nederlands technologiebedrijf uit Leiden met
  expertise in cloud, data, security, software en AI.</p>
  <div class="actions"><a class="btn btn-primary" href="{MAIL_DEMO}">Mail {c['email']}</a>
   <a class="btn btn-ghost" href="tel:{c['phone_href']}">Bel {c['phone']}</a></div></div>
 <div class="card">
  <h3>{c['name']}</h3>
  <p>{c['street']}<br>{c['city']}</p>
  <p><a href="mailto:{c['email']}">{c['email']}</a><br><a href="tel:{c['phone_href']}">{c['phone']}</a><br>
  <a href="{c['site']}">freshminds.nl</a></p>
  <p class="small muted mb-0">KVK {c['kvk']} · BTW {c['btw']}</p>
 </div>
</div></section>
<section class="tight"><div class="wrap">
 <div class="note">Je e-mail gebruiken we alleen om je vraag te beantwoorden. Zie de <a href="/privacy/">privacyverklaring</a>.</div>
</div></section>
"""


def privacy() -> str:
    c = COMPANY
    return f"""
<section class="page-hero"><div class="wrap prose">
 <span class="eyebrow">Privacy</span>
 <h1>Privacyverklaring</h1>
 <p class="muted">Laatst bijgewerkt: {UPDATED.day} december {UPDATED.year}</p>

 <h2>Wie zijn wij</h2>
 <p>Deze website (eu-sovereigndataplatform.com) en de publieke demo (platform.eu-sovereigndataplatform.com en de bijbehorende
 subdomeinen) worden aangeboden door {c['name']}, {c['street']}, {c['city']}, KVK {c['kvk']}.
 {c['name']} is verwerkingsverantwoordelijke. Vragen over privacy: <a href="mailto:{c['email']}">{c['email']}</a>.</p>

 <h2>Deze website</h2>
 <ul>
  <li><b>Geen cookies, geen tracking.</b> De website plaatst geen cookies, gebruikt geen analysediensten en laadt geen lettertypen,
  scripts of andere bestanden van derden.</li>
  <li><b>Serverlogboeken.</b> Bij elk bezoek registreert de webserver technische gegevens: IP-adres, tijdstip, opgevraagde pagina,
  statuscode en hostnaam (zonder zoekparameters en zonder headers). Grondslag: ons gerechtvaardigd belang bij het beveiligen en beheren van de dienst.
  We gebruiken deze gegevens alleen voor beveiliging en beheer, delen ze niet en bewaren ze niet langer dan daarvoor nodig is.</li>
  <li><b>Hosting.</b> De website en de demo draaien op servers binnen de Europese Unie. Waar we daarvoor een hostingpartij inschakelen, treedt die op als verwerker.</li>
 </ul>

 <h2>De publieke demo</h2>
 <ul>
  <li><b>Gedeeld account.</b> In de demo log je in met het openbare account <code>demo</code>. Wat je daar doet (bijvoorbeeld vragen aan de
  AI-assistent of query's) wordt opgeslagen onder dat gedeelde account en is zichtbaar voor andere bezoekers en voor ons.
  Vul daarom geen persoonsgegevens of vertrouwelijke informatie in.</li>
  <li><b>Functionele cookies.</b> Om je ingelogd te houden gebruikt de demo noodzakelijke sessiecookies. De knop “Open de live demo” zet
  daarnaast één cookie (<code>odap_demo</code>) dat na twee minuten vervalt en alleen dient om je automatisch in te loggen.</li>
  <li><b>Logboeken.</b> De demo registreert aanmeldingen en technische gegevens (zoals hierboven) voor beveiliging en beheer.</li>
  <li><b>AI-assistent.</b> De AI-assistent gebruikt een taalmodel dat binnen het platform draait; je vragen gaan niet naar een externe AI-dienst.</li>
  <li><b>AI-koppeling (MCP).</b> Koppel je een eigen AI-assistent (zoals Claude of ChatGPT), dan registreert die zich bij de inlogdienst van het platform en
  logt hij namens jou in, na jouw toestemming. We leggen elke aanroep vast (account, AI-client, gebruikte functie en query) voor beveiliging en beheer.
  De antwoorden die het platform geeft, gaan naar de AI-dienst die jij koppelt; wat die ermee doet, valt onder de voorwaarden van die dienst.</li>
 </ul>

 <h2>Contact per e-mail</h2>
 <p>Als je ons mailt, gebruiken we je naam, e-mailadres en bericht om je vraag te beantwoorden en eventueel een vervolg af te spreken.
 Grondslag: je verzoek en ons gerechtvaardigd belang. We bewaren correspondentie zolang dat voor het contact nodig is, en daarna niet langer dan wettelijk vereist.</p>

 <h2>Je rechten</h2>
 <p>Je hebt het recht op inzage, correctie, verwijdering, beperking van de verwerking, overdraagbaarheid en bezwaar.
 Stuur je verzoek naar <a href="mailto:{c['email']}">{c['email']}</a>; we reageren binnen een maand.
 Ben je het niet eens met hoe we met je gegevens omgaan, dan kun je een klacht indienen bij de
 <a href="https://www.autoriteitpersoonsgegevens.nl/">Autoriteit Persoonsgegevens</a>.</p>
</div></section>
"""


def english() -> str:
    return f"""
<section class="hero"><div class="wrap hero-grid">
 <div lang="en">
  <span class="eyebrow">Open source · European · Under your control</span>
  <h1>Your data and AI platform, in Europe and in your hands.</h1>
  <p class="lead">A complete data platform built from proven open-source components: ingestion, lakehouse, data catalog, dashboards
  and an AI assistant that knows your data. No US cloud, no vendor lock-in, with an exit strategy built in.</p>
  <div class="actions"><a class="btn btn-primary" href="{DEMO_LOGIN}">Open the live demo <span aria-hidden="true">→</span></a>
   <a class="btn btn-ghost" href="mailto:{COMPANY['email']}?subject=EU%20Sovereign%20Data%20Platform">Talk to us</a></div>
  <p class="creds">You are signed in automatically with the public demo account <span class="cred">demo</span> / <span class="cred">demo</span></p>
 </div>
 <div>{shot("portal.webp", "The portal of the EU Sovereign Data Platform")}</div>
</div></section>
<section class="alt"><div class="wrap" lang="en">
 <div class="grid g3">
  <div class="card">{icon("db")}<h3>Complete platform</h3><p>Airflow and dbt, Trino on Delta Lake and S3, OpenMetadata, Superset and JupyterHub, behind one sign-on (Keycloak) and one set of access policies (Open Policy Agent).</p></div>
  <div class="card">{icon("spark")}<h3>AI on your own data</h3><p>A natural-language assistant that answers with SQL on your platform, using local or European language models, with full tracing.</p></div>
  <div class="card">{icon("exit")}<h3>Sovereign by design</h3><p>Runs on any Kubernetes, on premises or with a European cloud provider. Open formats, open licences, everything as code.</p></div>
 </div>
 <div class="note mt-m"><h3>Connect your own AI assistant (MCP)</h3>
  <p>Claude, ChatGPT, Copilot in VS Code and other MCP clients can work with the platform through its MCP server, as the signed-in person:
  same access policies, same metric definitions, read-only and audited. Add the server URL <code>{MCP_URL}</code> to your assistant and sign in
  (demo account: demo / demo). Setup per assistant: <a href="/ai/">AI-koppeling</a> (in Dutch, with code snippets).</p></div>
 <p class="mt-m">The rest of this site is in Dutch. Questions in English are welcome at <a href="mailto:{COMPANY['email']}">{COMPANY['email']}</a>.</p>
</div></section>
"""


def ai() -> str:
    can = [
        ("search", "Zoeken in de catalogus", "Tabellen, kolommen, begrippen en dashboards vinden, met eigenaar, classificatie en uitleg per kolom.",
         "search_catalog · describe_table"),
        ("chart", "Rekenen met vaste KPI's", "De metrics uit de semantische laag, met dezelfde uitkomst als het dashboard. De server weet welke cijfers "
         "momentopnames zijn en telt die niet op over kwartalen.", "list_metrics · query_metrics"),
        ("flow", "Herkomst en vertrouwen", "Lineage van bron tot dashboard als diagram, en een vertrouwensrapport: eigenaar, tests, documentatie, actualiteit.",
         "get_lineage · data_trust_report"),
        ("graph", "De taal van je domein", "Wat begrippen betekenen, hoe ze samenhangen en in welke tabellen en kolommen ze staan.",
         "explore_ontology"),
        ("code", "SQL, alleen lezen", "Voor vragen buiten de vaste KPI's: één leesquery per keer, met een maximum aantal rijen en een tijdslimiet.",
         "run_sql"),
        ("box", "Dataproducten en toegang", "Welke dataproducten er zijn, welke tabellen jij mag gebruiken en waar je toegang aanvraagt.",
         "list_data_products · whoami"),
    ]
    cards = "".join(f'<div class="card">{icon(i)}<h3>{t}</h3><p>{d}</p><p class="small muted mono">{tools}</p></div>'
                    for i, t, d, tools in can)
    vscode = ('{\n  "servers": {\n    "eu-sovereign-data": {\n      "type": "http",\n'
              f'      "url": "{MCP_URL}"\n    }}\n  }}\n}}')
    cursor = ('{\n  "mcpServers": {\n    "eu-sovereign-data": {\n'
              f'      "url": "{MCP_URL}"\n    }}\n  }}\n}}')
    clients = [
        ("Claude", "In claude.ai of de desktop-app: <i>Settings → Connectors → Add custom connector</i>. Plak de URL, klik op <i>Connect</i> en log in.", ""),
        ("ChatGPT", "Met <i>developer mode</i> aan: voeg onder <i>Settings → Apps &amp; Connectors</i> een eigen connector toe met deze URL en kies OAuth.", ""),
        ("VS Code (Copilot)", "Zet dit in <code>.vscode/mcp.json</code> en klik op <i>Start</i> boven de server:", vscode),
        ("Claude Code", "Voeg de server toe, typ daarna <code>/mcp</code> en kies <i>Authenticate</i>:",
         f"claude mcp add --transport http eu-sovereign-data {MCP_URL}"),
        ("Cursor", "Zet dit in <code>~/.cursor/mcp.json</code> en log in via <i>Settings → MCP</i>:", cursor),
        ("Andere assistenten", "Elke MCP-client met ondersteuning voor remote servers en OAuth werkt: de server publiceert zijn inloggegevens "
         "volgens de standaard, de client registreert zichzelf.", ""),
    ]
    client_cards = "".join(
        f'<div class="card"><h3>{n}</h3><p>{d}</p>' + (f'<pre class="code"><code>{c}</code></pre>' if c else "") + "</div>"
        for n, d, c in clients)
    questions = [
        "Welk Europees land heeft de meeste open-source ontwikkelaars per 1000 inwoners?",
        "Hoe groeide het aantal ontwikkelaars in de EU27 per jaar sinds 2022?",
        "Kan ik de tabel mart_oss_country_quarter vertrouwen? Laat de herkomst zien.",
        "Welke licenties gebruiken Europese ontwikkelaars, en verschuift dat?",
        "Wat betekent het begrip EconomyQuarter, en waar staat het in de data?",
        "Geef me een kwartaalbriefing over open source in Europa.",
    ]
    qs = "".join(f"<li>{q}</li>" for q in questions)
    faq = [
        ("Gaan mijn gegevens naar de AI-dienst?", "De assistent krijgt de antwoorden op zijn vragen, zoals een queryresultaat (maximaal 1.000 rijen, in de demo 200), "
         "net als wanneer je die zelf in de chat zou plakken. Welke AI-dienst dat is, bepaal jij. Wil je dat niets je eigen omgeving verlaat, "
         "gebruik dan een MCP-client met een lokaal of Europees taalmodel."),
        ("Kan de AI iets wijzigen of verwijderen?", "Nee. De server voert alleen leesquery's uit, één per keer, en weigert alles wat schrijft of beheert. "
         "Daarnaast gelden de toegangsregels van het platform, die ook voor mensen gelden."),
        ("Ziet de AI meer dan ik?", "Nee. De server stelt elke vraag aan de query-engine als jou. Een collega zonder toegang krijgt bij dezelfde vraag "
         "“geen toegang” met een link om toegang aan te vragen bij de eigenaar van het dataproduct."),
        ("Hoe log ik in?", "Via de inlogdienst van het platform (Keycloak), met OAuth en PKCE. Je ziet een toestemmingsscherm en bevestigt wat de assistent mag. "
         "De assistent krijgt een kortlevend token dat alleen voor deze server geldt; je wachtwoord ziet hij nooit."),
        ("Werkt dit met onze eigen identiteitsomgeving?", "Ja. Keycloak koppelt aan Entra ID of een andere OIDC- of SAML-bron. Rechten, rollen en toegangsaanvragen werken "
         "voor de AI-koppeling precies zoals in de rest van het platform."),
        ("Wat is MCP?", "Het Model Context Protocol: een open standaard waarmee AI-assistenten met systemen en data werken, ondersteund door onder meer "
         "Claude, ChatGPT, Visual Studio Code en Cursor. Eén koppeling, voor elke assistent die de standaard volgt."),
    ]
    items = "".join(f"<details><summary>{q}</summary><p>{a}</p></details>" for q, a in faq)
    return f"""
<section class="page-hero"><div class="wrap split">
 <div><span class="eyebrow">AI-koppeling · Model Context Protocol</span>
  <h1>Je eigen AI-assistent, aan je eigen data</h1>
  <p class="lead">Het platform heeft een MCP-server: de open standaard waarmee AI-assistenten veilig met systemen werken.
  Je assistent zoekt in de catalogus, rekent met de vaste KPI-definities en vraagt data op. Altijd als jij: met jouw rechten, alleen lezen en volledig gelogd.</p></div>
 <div class="demo-box">
  <span class="badge">● Live op de demo</span>
  <dl><dt>Server-URL</dt><dd class="url">{MCP_URL}</dd><dt>Inloggen</dt><dd>demo / demo</dd></dl>
  <a class="btn btn-primary" href="#koppelen">Koppel je assistent <span aria-hidden="true">→</span></a>
  <p class="small muted mt-s mb-0">Met je eigen account op je eigen platform werkt het precies zo.</p>
 </div>
</div></section>

<section class="tight"><div class="wrap">
 <div class="section-head"><h2>Wat je assistent ermee kan</h2>
  <p class="muted">Elf functies, zes werkterreinen. Uitkomsten komen als tabellen, diagrammen en uitleg, met de gebruikte SQL erbij.</p></div>
 <div class="grid g3">{cards}</div>
</div></section>

<section class="dark"><div class="wrap split">
 <div><span class="eyebrow">Governance</span><h2>Dezelfde regels voor mens en AI</h2>
  <ul class="checks">
   <li>Elke query draait in de query-engine als jij; de toegangsregels (Open Policy Agent) gelden per tabel en kolom</li>
   <li>Inloggen met OAuth en PKCE via de eigen inlogdienst, met een toestemmingsscherm; tokens zijn kortlevend en alleen geldig voor deze server</li>
   <li>Alleen lezen: schrijven, wijzigen en beheren kan niet</li>
   <li>Limieten per persoon en per AI-client, op rijen en op rekentijd</li>
   <li>Elke aanroep vastgelegd: wie, welke assistent, welke functie, welke query</li>
  </ul></div>
 <div class="note"><h3>Twee mensen, één vraag</h3>
  <p>Vraag als <span class="cred">demo</span> naar de ontwikkelaars per land en je krijgt de cijfers. Een collega zonder toegang tot dat dataproduct
  krijgt bij precies dezelfde vraag “geen toegang”, met een link om die aan te vragen bij de eigenaar.</p>
  <p class="mb-0">Geen apart AI-account met brede rechten, geen kopie van de data: de AI werkt binnen de governance die je al hebt.</p></div>
</div></section>

<section class="tight" id="koppelen"><div class="wrap">
 <div class="section-head"><h2>Koppelen in een minuut</h2>
  <p class="muted">Server-URL: <code>{MCP_URL}</code>. Bij de eerste verbinding log je in en geef je toestemming.
  De precieze menunamen verschillen per versie.</p></div>
 <div class="grid g3">{client_cards}</div>
</div></section>

<section class="alt"><div class="wrap split">
 <div><h2>Probeer deze vragen</h2>
  <p class="lead">Op de demodata over open source in Europa. De server stuurt de assistent naar de vaste definities, dus de cijfers kloppen met het dashboard.</p>
  <ul class="checks">{qs}</ul></div>
 {chat_example()}
</div></section>

<section><div class="wrap">
 <div class="section-head"><h2>Veelgestelde vragen</h2></div>
 <div class="faq prose">{items}</div>
</div></section>

<section><div class="wrap"><div class="cta-band">
 <div><h2>Jouw data, jouw AI-assistent</h2><p>We laten graag zien hoe dit werkt met je eigen bronnen, rechten en identiteitsomgeving.</p></div>
 <div class="actions"><a class="btn btn-light" href="{MAIL_DEMO}">Plan een gesprek</a><a class="btn btn-outline-light" href="{DEMO_LOGIN}">Open de demo</a></div>
</div></div></section>
"""


def not_found() -> str:
    return f"""
<section class="page-hero"><div class="wrap prose">
 <span class="eyebrow">404</span><h1>Deze pagina bestaat niet</h1>
 <p class="lead">Misschien is de pagina verplaatst. Ga naar de <a href="/">startpagina</a> of open direct de <a href="{DEMO_LOGIN}">live demo</a>.</p>
</div></section>
"""


PAGES = [
    ("/", "index.html", "", "Een compleet data- en AI-platform op open source, in Europa en onder eigen regie. Bekijk de live demo met één klik.", home, "nl"),
    ("/platform/", "platform/index.html", "Platform", "Alle onderdelen van het platform: Airflow, dbt, Trino, Delta Lake, OpenMetadata, Superset, JupyterHub, Keycloak, Open Policy Agent en een AI-assistent.", platform, "nl"),
    ("/soevereiniteit/", "soevereiniteit/index.html", "Soevereiniteit & compliance", "Jurisdictie, operationele regie en een ingebouwde exitstrategie. Hoe het platform helpt bij AVG, Cyberbeveiligingswet (NIS2), DORA, AI Act en Data Act.", sovereignty, "nl"),
    ("/demo/", "demo/index.html", "Live demo", "Probeer het platform zonder aanmelden: één klik, openbaar demo-account demo / demo, met echte open data over open source in Europa.", demo, "nl"),
    ("/ai/", "ai/index.html", "AI-koppeling (MCP)", "Koppel Claude, ChatGPT, Copilot of een andere AI-assistent via MCP aan het platform: catalogus, vaste KPI-definities en data, met jouw rechten, alleen lezen en gelogd.", ai, "nl"),
    ("/aanpak/", "aanpak/index.html", "Aanpak", "Van pilot in zes weken naar productie en beheer, zonder lock-in. Veelgestelde vragen over kosten, hosting en beheer.", approach, "nl"),
    ("/contact/", "contact/index.html", "Contact", f"Neem contact op met {COMPANY['name']} over het {BRAND}.", contact, "nl"),
    ("/privacy/", "privacy/index.html", "Privacyverklaring", "Hoe we omgaan met gegevens op deze website en in de publieke demo. Geen cookies, geen tracking.", privacy, "nl"),
    ("/en/", "en/index.html", "In English", "A complete open-source data and AI platform, in Europe and under your control. Open the live demo in one click.", english, "en"),
    ("/404.html", "404.html", "Pagina niet gevonden", "Deze pagina bestaat niet.", not_found, "nl"),
]


def build() -> None:
    if DIST.exists():
        shutil.rmtree(DIST)
    shutil.copytree(SRC, DIST)
    for path, out, title, desc, fn, lang in PAGES:
        target = DIST / out
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(layout(path, title, desc, fn(), lang), encoding="utf-8")
    urls = [p for p, *_ in PAGES if p != "/404.html"]
    (DIST / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(f"  <url><loc>{SITE}{u}</loc><lastmod>{UPDATED.isoformat()}</lastmod></url>\n" for u in urls)
        + "</urlset>\n", encoding="utf-8")
    (DIST / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {SITE}/sitemap.xml\n", encoding="utf-8")
    print(f"built {len(PAGES)} pages into {DIST}")


if __name__ == "__main__":
    build()
