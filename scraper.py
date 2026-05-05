#!/usr/bin/env python3
"""
IST Bolseiros Scraper — Engenharia Eletrotécnica e de Computadores
Fetches open scholarship/fellowship postings from drh.tecnico.ulisboa.pt,
filters for EEC (via table fields AND PDF content), and notifies via Discord webhook.

Usage:
    python scraper.py --webhook https://discord.com/api/webhooks/...
    python scraper.py --webhook https://discord.com/api/webhooks/... --check-interval 3600

Run once manually or schedule with cron / Task Scheduler.
"""

import argparse
import io
import json
import sys
import time
from datetime import datetime
from pathlib import Path

# Ensure UTF-8 output on Windows terminals
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import logging
import warnings

# Suppress noisy pdfplumber/pdfminer font warnings
logging.getLogger("pdfminer").setLevel(logging.ERROR)
warnings.filterwarnings("ignore", category=UserWarning, module="pdfplumber")

import pdfplumber
import requests
from bs4 import BeautifulSoup

URL = "https://drh.tecnico.ulisboa.pt/bolseiros/recrutamento/"
STATE_FILE  = Path(__file__).parent / ".seen_editais.json"
PDF_CACHE   = Path(__file__).parent / ".pdf_cache.json"

# Keywords checked in table fields (area, tipo, responsavel)
TABLE_KEYWORDS = [
    "eletrotécnica", "eletrotecnica",
    "computadores",
    "eec", "deec",
    "electrical",
]

# Keywords checked inside the PDF text (broader — catches "Eng. Eletrotécnica e de Computadores",
# "DEEC", department headers, etc.)
PDF_KEYWORDS = [
    "eletrotécnica", "eletrotecnica",
    "engenharia eletrot",   # prefix match covers accented variants
    "deec",
    "eec",
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _normalize(text: str) -> str:
    """Lowercase + strip accents for accent-insensitive matching."""
    return (
        text.lower()
        .replace("é", "e").replace("ê", "e").replace("è", "e")
        .replace("á", "a").replace("â", "a").replace("ã", "a")
        .replace("ó", "o").replace("ô", "o").replace("õ", "o")
        .replace("ú", "u").replace("ü", "u")
        .replace("ç", "c").replace("í", "i").replace("ì", "i")
    )


def _contains_kw(text: str, keywords: list[str]) -> bool:
    norm = _normalize(text)
    for kw in keywords:
        if _normalize(kw) in norm:
            return True
    return False


# ---------------------------------------------------------------------------
# State persistence
# ---------------------------------------------------------------------------

def load_seen() -> set:
    if STATE_FILE.exists():
        return set(json.loads(STATE_FILE.read_text(encoding="utf-8")))
    return set()


def save_seen(seen: set):
    STATE_FILE.write_text(json.dumps(sorted(seen), ensure_ascii=False, indent=2), encoding="utf-8")


def load_pdf_cache() -> dict:
    """Maps PDF URL → True/False (whether it matched EEC keywords)."""
    if PDF_CACHE.exists():
        return json.loads(PDF_CACHE.read_text(encoding="utf-8"))
    return {}


def save_pdf_cache(cache: dict):
    PDF_CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# Scraping
# ---------------------------------------------------------------------------

def fetch_editais() -> list[dict]:
    resp = requests.get(
        URL,
        headers={"User-Agent": "Mozilla/5.0 (compatible; IST-EEC-Scraper/1.0)"},
        timeout=20,
    )
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    table = soup.find("table")
    if not table:
        raise RuntimeError("Could not find a table on the page — site structure may have changed.")

    rows = table.find_all("tr")

    # The header spans two <tr> rows (Edital column has PT/EN sub-columns).
    # Data rows have exactly 8 cells.
    # Confirmed column layout:
    #   0: Nº vagas | 1: Tipo | 2: Responsável | 3: Área/Projeto
    #   4: Edital PT (empty) | 5: Edital EN + PDF link
    #   6: Data abertura | 7: Prazo limite
    IDX_VAGAS, IDX_TIPO, IDX_RESP, IDX_AREA = 0, 1, 2, 3
    IDX_EDITAL, IDX_ABERTURA, IDX_PRAZO = 5, 6, 7

    def cell_text(cells, idx):
        return cells[idx].get_text(strip=True) if idx < len(cells) else ""

    def cell_link(cells, idx):
        if idx < len(cells):
            a = cells[idx].find("a", href=True)
            if a:
                href = a["href"]
                return href if href.startswith("http") else "https://drh.tecnico.ulisboa.pt" + href
        return ""

    editais = []
    for row in rows:
        cells = row.find_all(["th", "td"])
        if len(cells) != 8:
            continue
        editais.append({
            "vagas":       cell_text(cells, IDX_VAGAS),
            "tipo":        cell_text(cells, IDX_TIPO),
            "responsavel": cell_text(cells, IDX_RESP),
            "area":        cell_text(cells, IDX_AREA),
            "edital":      cell_text(cells, IDX_EDITAL),
            "link":        cell_link(cells, IDX_EDITAL),
            "abertura":    cell_text(cells, IDX_ABERTURA),
            "prazo":       cell_text(cells, IDX_PRAZO),
            "matched_via": "",  # filled in by is_eec_entry()
        })

    return editais


# ---------------------------------------------------------------------------
# EEC detection
# ---------------------------------------------------------------------------

def _check_pdf(url: str, cache: dict) -> bool:
    """Download the PDF and return True if it mentions EEC. Results are cached."""
    if url in cache:
        return cache[url]

    try:
        r = requests.get(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; IST-EEC-Scraper/1.0)"},
            timeout=30,
        )
        r.raise_for_status()
        with pdfplumber.open(io.BytesIO(r.content)) as pdf:
            for page in pdf.pages:
                text = page.extract_text() or ""
                if _contains_kw(text, PDF_KEYWORDS):
                    cache[url] = True
                    return True
        cache[url] = False
        return False
    except Exception as exc:
        print(f"    [warn] Could not check PDF {url}: {exc}")
        # Don't cache errors — try again next run
        return False


def is_eec_entry(entry: dict, pdf_cache: dict) -> bool:
    """
    Returns True if the entry is for EEC.
    Checks table fields first (fast); falls back to PDF text if no table match.
    Sets entry['matched_via'] for display.
    """
    table_text = " ".join([entry["area"], entry["tipo"], entry["responsavel"]])
    if _contains_kw(table_text, TABLE_KEYWORDS):
        entry["matched_via"] = "table"
        return True

    if entry["link"]:
        if _check_pdf(entry["link"], pdf_cache):
            entry["matched_via"] = "pdf"
            return True

    return False


def entry_id(entry: dict) -> str:
    if entry["edital"]:
        return entry["edital"]
    return f"{entry['area']}|{entry['tipo']}|{entry['prazo']}"


# ---------------------------------------------------------------------------
# Discord
# ---------------------------------------------------------------------------

def build_discord_embeds(new_entries: list[dict]) -> list[dict]:
    embeds = []
    for e in new_entries:
        fields = []
        if e["tipo"]:
            fields.append({"name": "Tipo de bolsa", "value": e["tipo"], "inline": True})
        if e["vagas"]:
            fields.append({"name": "Vagas", "value": e["vagas"], "inline": True})
        if e["responsavel"]:
            fields.append({"name": "Responsável", "value": e["responsavel"], "inline": True})
        if e["abertura"]:
            fields.append({"name": "Data de abertura", "value": e["abertura"], "inline": True})
        if e["prazo"]:
            fields.append({"name": "Prazo limite", "value": e["prazo"], "inline": True})
        if e["area"]:
            fields.append({"name": "Área / Projeto", "value": e["area"], "inline": False})

        embed = {
            "title": e["edital"] or "Novo Edital EEC",
            "url": e["link"] or URL,
            "color": 0x009DE0,
            "fields": fields,
            "footer": {"text": "IST Bolseiros · drh.tecnico.ulisboa.pt"},
            "timestamp": datetime.utcnow().isoformat(),
        }
        embeds.append(embed)
    return embeds


def send_discord(webhook_url: str, new_entries: list[dict]):
    embeds = build_discord_embeds(new_entries)
    for i in range(0, len(embeds), 10):
        batch = embeds[i : i + 10]
        payload = {
            "username": "IST EEC Bolseiros",
            "avatar_url": "https://www.ist.ulisboa.pt/wp-content/uploads/ist-logo.png",
            "content": f"**{len(new_entries)} novo(s) edital(ais) para EEC!** 🎓",
            "embeds": batch,
        }
        r = requests.post(webhook_url, json=payload, timeout=15)
        r.raise_for_status()


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------

def run(webhook_url: str, dry_run: bool = False, force: bool = False, list_all: bool = False):
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] Fetching {URL} …")
    editais = fetch_editais()
    print(f"  Found {len(editais)} total editais. Checking each against EEC keywords + PDF …")

    pdf_cache = load_pdf_cache()

    eec = []
    for e in editais:
        match = is_eec_entry(e, pdf_cache)
        if list_all:
            tag = f"[EEC/{e['matched_via']}]" if match else "           "
            print(f"    {tag:<15} {e['edital']:<18} {e['area'][:60]}")
        if match:
            eec.append(e)

    save_pdf_cache(pdf_cache)

    print(f"  Matched {len(eec)} EEC edital(s).")

    if not eec:
        print("  Nothing to report.")
        return

    seen = load_seen()
    new = [e for e in eec if force or entry_id(e) not in seen]

    if not new:
        print("  All EEC editais already seen — no notification sent.")
        for e in eec:
            print(f"    · {entry_id(e)} | prazo: {e['prazo']}")
        return

    print(f"  {len(new)} new edital(s):")
    for e in new:
        print(f"    + {entry_id(e)} | via={e['matched_via']} | {e['area']} | prazo: {e['prazo']}")

    if dry_run:
        print("  [dry-run] Would send Discord notification — skipping.")
    else:
        if webhook_url:
            send_discord(webhook_url, new)
            print("  Discord notification sent.")
        else:
            print("  No webhook URL — printing to stdout only.")

    for e in new:
        seen.add(entry_id(e))
    save_seen(seen)


def main():
    parser = argparse.ArgumentParser(description="IST EEC Bolseiros scraper & Discord notifier")
    parser.add_argument("--webhook", default="", help="Discord webhook URL")
    parser.add_argument("--dry-run", action="store_true", help="Scrape but do not send notifications")
    parser.add_argument("--force", action="store_true", help="Notify even for already-seen editais")
    parser.add_argument("--list-all", action="store_true", help="Print all editais with match status")
    parser.add_argument(
        "--check-interval",
        type=int,
        default=0,
        help="Run in a loop every N seconds (default: run once and exit)",
    )
    args = parser.parse_args()

    if args.check_interval > 0:
        print(f"Running in loop mode — checking every {args.check_interval}s. Ctrl-C to stop.")
        while True:
            try:
                run(args.webhook, dry_run=args.dry_run, force=args.force, list_all=args.list_all)
            except Exception as exc:
                print(f"  ERROR: {exc}", file=sys.stderr)
            time.sleep(args.check_interval)
    else:
        run(args.webhook, dry_run=args.dry_run, force=args.force, list_all=args.list_all)


if __name__ == "__main__":
    main()
