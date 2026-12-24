"""アメリカの州（4州。ロードアイランドは 2026-12-24）の紹介ページ（英語）を作る。/en/overseas/<州>/index.html

検索で「1930 aerial photos New Jersey」のように探す人に、見られる年・街・出典を文章で読ませ、地図のその場所へ案内する。
地図（/en/overseas/）は JavaScript で中身を作るので、検索エンジンが読める文章がほとんど無い（2026-12-13 オーナー確認で作成）。

年・範囲は overseas/overseas.js の USA と合わせる。年を足したら、ここも直して流し直す:
    python3 tools/build_state_pages.py
仕様: docs/spec/release_overseas_en.md「州の紹介ページ」
"""
from html import escape
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://immersamap.github.io"

# (年, 種類, 範囲[, 開く街])。最新の年は overseas.js の「最新」と同じ。範囲が一部だけの年は、写っている街で開く
STATES = {
    "delaware": {
        "name": "Delaware", "abbr": "DE", "first": 1926, "last": 2024, "start_year": 1937,
        "years": [
            (1926, "Black & white", "Some areas only"),
            (1937, "Black & white", "Statewide"),
            (1954, "Black & white", "Statewide"),
            (1961, "Black & white", "Statewide"),
            (1968, "Black & white", "Statewide"),
            (1992, "Color", "Statewide"),
            (1997, "Black & white", "Statewide"),
            (2002, "Color", "Statewide"),
            (2007, "Color", "Statewide"),
            (2012, "Color", "Statewide"),
            (2017, "Color", "Statewide"),
            (2022, "Color", "Statewide"),
            (2024, "Color", "Statewide (latest)"),
        ],
        "towns": [
            ("Wilmington", 39.7400, -75.5500), ("Newark", 39.6837, -75.7497), ("Dover", 39.1582, -75.5244),
            ("Lewes", 38.7746, -75.1393), ("Rehoboth Beach", 38.7209, -75.0760),
        ],
        "source": ('Delaware FirstMap', "https://firstmap.delaware.gov/",
                   "The 1937–1968 photos come from the Delaware Archives, the National Archives and the USDA ASCS (public domain)."),
        "note": "The 1926 photos cover only part of the state. Wilmington and the area around it are a good place to start.",
    },
    "new-jersey": {
        "name": "New Jersey", "abbr": "NJ", "first": 1920, "last": 2020, "start_year": 1930,
        "years": [
            (1920, "Black & white", "Coast only", "Atlantic City"),
            (1930, "Black & white", "Statewide"),
            (1970, "Black & white", "Wetland areas only", "Atlantic City"),
            (1977, "Black & white", "Tidal areas only", "Atlantic City"),
            (1995, "Infrared (colors differ slightly)", "Statewide"),
            (2006, "Color", "Statewide"),
            (2007, "Color", "Statewide"),
            (2010, "Color", "Statewide"),
            (2012, "Color", "Statewide"),
            (2015, "Color", "Statewide"),
            (2017, "Color", "Statewide"),
            (2019, "Color", "Statewide"),
            (2020, "Color", "Statewide (latest)"),
        ],
        "towns": [
            ("Jersey City", 40.7178, -74.0350), ("Hoboken", 40.7440, -74.0324), ("Newark", 40.7357, -74.1724),
            ("Trenton", 40.2206, -74.7597), ("Princeton", 40.3487, -74.6591), ("Camden", 39.9259, -75.1196),
            ("Atlantic City", 39.3600, -74.4300), ("Cape May", 38.9351, -74.9060),
        ],
        "source": ("NJ Office of Information Technology, Office of GIS", "https://njgin.nj.gov/", ""),
        "note": "The 1930 photos cover the whole state. The 1920 photos show only the coast, so try Atlantic City or Cape May for the oldest views.",
    },
    "connecticut": {
        "name": "Connecticut", "abbr": "CT", "first": 1934, "last": 2023, "start_year": 1934,
        "years": [
            (1934, "Black & white", "Statewide"),
            (1990, "Black & white", "Statewide"),
            (2004, "Black & white", "Statewide"),
            (2012, "Color", "Statewide"),
            (2016, "Color", "Statewide"),
            (2019, "Color", "Statewide"),
            (2023, "Color", "Statewide (latest)"),
        ],
        "towns": [
            ("Hartford", 41.7640, -72.6830), ("New Haven", 41.3083, -72.9279), ("Bridgeport", 41.1792, -73.1894),
            ("Stamford", 41.0534, -73.5387), ("New London", 41.3557, -72.0995), ("Mystic", 41.3543, -71.9665),
        ],
        "source": ("CT ECO (University of Connecticut)", "https://cteco.uconn.edu/",
                   "The 1934 photos were scanned and mosaicked by UConn MAGIC from originals at the Connecticut State Library."),
        "note": "The 1934 photos cover the whole state, so you can start from any town.",
    },
    # 2026-12-24。年は overseas.js の us_ri と同じ（1951 は 1951〜52年の層）
    "rhode-island": {
        "name": "Rhode Island", "abbr": "RI", "first": 1939, "last": 2020, "start_year": 1939,
        "years": [
            (1939, "Black & white", "Statewide"),
            (1951, "Black & white", "Statewide (flown 1951–52)"),
            (1962, "Black & white", "Statewide"),
            (1972, "Black & white", "Statewide"),
            (1981, "Black & white", "Statewide"),
            (1985, "Infrared (colors differ)", "Statewide"),
            (1988, "Black & white", "Statewide"),
            (1997, "Black & white", "Statewide"),
            (2008, "Color", "Statewide"),
            (2011, "Color", "Statewide"),
            (2014, "Color", "Statewide"),
            (2018, "Color", "Statewide"),
            (2020, "Color", "Statewide (latest)"),
        ],
        "towns": [
            ("Providence", 41.8240, -71.4128), ("Newport", 41.4901, -71.3128), ("Pawtucket", 41.8787, -71.3826),
            ("Warwick", 41.7001, -71.4162), ("Woonsocket", 42.0029, -71.5148), ("Westerly", 41.3776, -71.8273),
            ("Block Island", 41.1720, -71.5580),
        ],
        "source": ("RIGIS and the University of Rhode Island Environmental Data Center", "https://www.rigis.org/",
                   "The 1939–1988 photos were scanned from originals held by the Rhode Island Statewide Planning Program. Licensed under CC BY 4.0."),
        "note": "Every year covers the whole state, including Block Island, so you can start from any town.",
    },
    # 2026-12-24。州ではないので、文の「state」「town」を area・spot で言い換える。年は overseas.js の us_dc と同じ（1927 は 1927〜30年の層）
    "washington-dc": {
        "name": "Washington, D.C.", "abbr": "DC", "first": 1927, "last": 2025, "start_year": 1927,
        "area": "the District", "spot": "neighborhood", "schema": "City",
        "years": [
            (1927, "Black & white", "Most of the District (flown 1927–30, some gaps)"),
            (1995, "Color", "Whole District"),
            (1999, "Color", "Whole District"),
            (2002, "Color", "Whole District"),
            (2005, "Color", "Whole District"),
            (2009, "Color", "Whole District"),
            (2013, "Color", "Whole District"),
            (2015, "Color", "Whole District"),
            (2017, "Color", "Whole District"),
            (2019, "Color", "Whole District"),
            (2021, "Color", "Whole District"),
            (2023, "Color", "Whole District"),
            (2025, "Color", "Whole District (latest)"),
        ],
        "towns": [
            ("Capitol Hill", 38.8899, -77.0091), ("National Mall", 38.8893, -77.0281), ("Georgetown", 38.9076, -77.0650),
            ("Dupont Circle", 38.9097, -77.0434), ("Navy Yard", 38.8762, -77.0000), ("Anacostia", 38.8640, -76.9870),
        ],
        "source": ("Open Data DC (Office of the Chief Technology Officer)", "https://opendata.dc.gov/",
                   "The 1927–1930 photos are from the National Archives (NARA ID 139056920). Licensed under CC BY 4.0."),
        "note": "The 1927–30 photos have a few gaps where no photo survives; today's map shows through there.",
    },
}


LATEST = 2026   # overseas.js の「最新」の start。最新の行はこの年で開く（2024 のままだと 2022 と同じ近さで、古い方を選ぶ州がある）


def year_link(s, row):
    """年の表のリンク。範囲が一部だけの年は、その年の写っている街で開く。"""
    y, _, cov = row[:3]
    town = next(t for t in s["towns"] if t[0] == (row[3] if len(row) > 3 else s["towns"][0][0]))
    return map_link(town[1], town[2], LATEST if "latest" in cov else y)


def map_link(lat, lng, year, rel="../"):
    """地図（/en/overseas/）のその場所・その年を開くリンク。# の形は overseas.js の readHash と同じ。"""
    return f"{rel}#15/{lat:.5f}/{lng:.5f}/photo/{year}"


def page(slug, s):
    name, url = s["name"], f"{BASE}/en/overseas/{slug}/"
    years = [row[0] for row in s["years"]]
    title = f"Historical Aerial Photos of {name} ({s['first']}–{s['last']}) | ImmersaMap"
    desc = (f"See old aerial photos of {name} from {s['first']} to {s['last']} over today's map. "
            f"Slide between {len(years)} years ({', '.join(str(y) for y in years[:4])} and more). Free, no sign-up.")
    first_town = s["towns"][0]
    others = [(k, v["name"]) for k, v in STATES.items() if k != slug]
    src_name, src_url, src_extra = s["source"]
    area, spot = s.get("area", "the state"), s.get("spot", "town")

    faq = [
        ("Is it free?", "Yes. ImmersaMap is free and needs no sign-up or app. It works in the browser on a computer or a phone."),
        (f"Which years of {name} aerial photos can I see?",
         f"{', '.join(str(y) for y in years[:-1])} and {years[-1]}. Some years cover only part of {area} (see the table)."),
        ("Why is the photo missing in some places?",
         f"Some years were flown only over part of {area}{', for example the coast or wetlands' if area == 'the state' else ''}. Where a year has no photo, today's map shows through."),
        ("Where do the photos come from?",
         f"From {src_name}. {src_extra}".strip()),
    ]
    ld = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "WebPage", "@id": url, "url": url, "name": title, "description": desc, "inLanguage": "en",
             "isPartOf": {"@type": "WebSite", "name": "ImmersaMap", "url": f"{BASE}/en/"},
             "about": {"@type": s.get("schema", "State"), "name": name, "containedInPlace": {"@type": "Country", "name": "United States"}}},
            {"@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "ImmersaMap", "item": f"{BASE}/en/"},
                {"@type": "ListItem", "position": 2, "name": "Historical aerial photos around the world", "item": f"{BASE}/en/overseas/"},
                {"@type": "ListItem", "position": 3, "name": name, "item": url}]},
            {"@type": "FAQPage", "mainEntity": [
                {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq]},
        ],
    }
    rows = "\n".join(f'      <tr><th scope="row"><a href="{escape(year_link(s, row))}">{row[0]}</a></th>'
                     f"<td>{escape(row[1])}</td><td>{escape(row[2])}</td></tr>" for row in s["years"])
    towns = "\n".join(f'      <li><a href="{escape(map_link(lat, lng, s["start_year"]))}">{escape(t)} in {s["start_year"]}</a></li>'
                      for t, lat, lng in s["towns"])
    faq_html = "\n".join(f"    <h3>{escape(q)}</h3>\n    <p>{escape(a)}</p>" for q, a in faq)
    other_html = " · ".join(f'<a href="../{k}/">{escape(n)}</a>' for k, n in others)
    e = escape
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<!-- tools/build_state_pages.py で作る。手で直さない -->
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<meta name="robots" content="index,follow">
<link rel="canonical" href="{url}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="ImmersaMap">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{url}">
<meta property="og:locale" content="en_US">
<meta property="og:image" content="{BASE}/ogp_en.png">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" type="image/png" sizes="192x192" href="{BASE}/favicon.png">
<link rel="stylesheet" href="../state.css">
<script type="application/ld+json">
{json.dumps(ld, ensure_ascii=False, indent=1)}
</script>
</head>
<body>
<header>
  <a class="brand" href="../../">ImmersaMap</a>
  <nav aria-label="Breadcrumb"><a href="../../">Home</a> › <a href="../">Around the world</a> › <span aria-current="page">{e(name)}</span></nav>
</header>
<main>
  <h1>Historical aerial photos of {e(name)}</h1>
  <p class="lead">See {e(name)} from the air in {', '.join(str(y) for y in years[:3])} and today, laid over today's map.
  Slide between {len(years)} years to see how your {spot}, street or {'farm' if spot == 'town' else 'block'} has changed. Free, in your browser, no sign-up.</p>
  <p><a class="cta" href="{e(map_link(first_town[1], first_town[2], s['start_year']))}">Open the map of {e(name)} ({s['start_year']}) →</a></p>

  <h2>Start from a {spot}</h2>
  <ul class="towns">
{towns}
  </ul>
  <p class="note">{e(s['note'])} You can move the map to any place in {e(name)}.</p>

  <h2>Years you can see</h2>
  <table>
    <thead><tr><th scope="col">Year</th><th scope="col">Type</th><th scope="col">Coverage</th></tr></thead>
    <tbody>
{rows}
    </tbody>
  </table>

  <h2>How to use</h2>
  <ol>
    <li>Open the map and move to the place you want to see (drag, or zoom with + and −).</li>
    <li>Move the year slider at the bottom left to switch between years.</li>
    <li>Use the opacity slider on the right to fade the old photo and compare it with today's map.</li>
  </ol>

  <h2>Where the photos come from</h2>
  <p>Aerial photos: <a href="{e(src_url)}" rel="noopener">{e(src_name)}</a>. {e(src_extra)}
  Base map: © <a href="https://www.openstreetmap.org/copyright" rel="noopener">OpenStreetMap</a> contributors.
  ImmersaMap shows the photos directly from these providers.</p>

  <h2>Questions</h2>
{faq_html}

  <h2>Other places</h2>
  <p>Other US places: {other_html}.<br>
  Also on the map: Toronto, Taiwan, Japan, Switzerland, France, Spain, Belgium (Flanders, Brussels), Germany (NRW, Berlin, Bavaria) and Vienna —
  <a href="../">open the map</a>.</p>
</main>
<footer>
  <p>ImmersaMap is an independent, ad-free project. This map is a prototype. <a href="../../">About ImmersaMap</a></p>
</footer>
</body>
</html>
"""


def main():
    for slug, s in STATES.items():
        out = ROOT / "en" / "overseas" / slug / "index.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(page(slug, s), encoding="utf-8")
        print("wrote", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
