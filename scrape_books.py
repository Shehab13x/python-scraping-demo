#!/usr/bin/env python3
"""Portfolio demo: scrape a public book catalogue, clean the data, and build a report.

This is a demonstration project, not client work. It scrapes
https://books.toscrape.com/ - a site that exists for scraping practice - so the
code can be run and checked by anyone.

What it shows:
  * polite crawling with a session, a user agent and a delay between requests
  * HTML parsing with BeautifulSoup (listing pages plus one detail page per item)
  * data cleaning with pandas (prices as floats, ratings as numbers)
  * two deliverables a client would actually ask for: a clean CSV and a
    one-page report (Markdown + HTML + chart)

Usage:
    python scrape_books.py --pages 3 --out output
    python scrape_books.py --pages 1 --no-detail     # faster, listing data only
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import time
from dataclasses import dataclass, asdict
from datetime import date
from pathlib import Path
from urllib.parse import urljoin

import pandas as pd
import requests
from bs4 import BeautifulSoup

BASE_URL = "https://books.toscrape.com/"
LISTING_URL = urljoin(BASE_URL, "catalogue/page-{page}.html")
USER_AGENT = "portfolio-demo-scraper/1.0 (+https://github.com/Shehab13x/python-scraping-demo)"
RATINGS = {"One": 1, "Two": 2, "Three": 3, "Four": 4, "Five": 5}
PRICE_RE = re.compile(r"[\d.]+")
STOCK_RE = re.compile(r"\((\d+) available\)")


@dataclass
class Book:
    upc: str
    title: str
    category: str
    price_gbp: float
    rating: int
    stock: int
    availability: str
    product_url: str


def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    return session


def get_soup(session: requests.Session, url: str, delay: float) -> BeautifulSoup:
    """Fetch one page and return parsed HTML. Sleeps first so the site is not hammered."""
    time.sleep(delay)
    response = session.get(url, timeout=20)
    response.raise_for_status()
    return BeautifulSoup(response.text, "html.parser")


def parse_price(text: str) -> float:
    """'£51.77' -> 51.77. Strips the currency symbol and any stray characters."""
    match = PRICE_RE.search(text or "")
    return float(match.group()) if match else float("nan")


def parse_listing(soup: BeautifulSoup, page_url: str) -> list[dict]:
    """Pull the fields that are visible on a listing page."""
    rows = []
    for card in soup.select("article.product_pod"):
        link = card.select_one("h3 a")
        rating_class = card.select_one("p.star-rating")["class"]
        rows.append(
            {
                "title": link["title"].strip(),
                "price_gbp": parse_price(card.select_one("p.price_color").get_text()),
                "rating": RATINGS.get(rating_class[-1], 0),
                "availability": card.select_one("p.instock.availability").get_text(strip=True),
                "product_url": urljoin(page_url, link["href"]),
            }
        )
    return rows


def parse_detail(soup: BeautifulSoup) -> dict:
    """Detail pages carry the category (breadcrumb) and the UPC / stock table."""
    crumbs = soup.select("ul.breadcrumb li a")
    category = crumbs[-1].get_text(strip=True) if len(crumbs) >= 3 else "Unknown"

    table = {}
    for row in soup.select("table.table.table-striped tr"):
        head, cell = row.find("th"), row.find("td")
        if head and cell:
            table[head.get_text(strip=True)] = cell.get_text(strip=True)

    availability = table.get("Availability", "")
    stock_match = STOCK_RE.search(availability)
    return {
        "category": category,
        "upc": table.get("UPC", ""),
        "stock": int(stock_match.group(1)) if stock_match else 0,
    }


def scrape(pages: int, delay: float, with_detail: bool) -> list[Book]:
    session = make_session()
    books: list[Book] = []

    for page in range(1, pages + 1):
        page_url = BASE_URL if page == 1 else LISTING_URL.format(page=page)
        soup = get_soup(session, page_url, delay)
        rows = parse_listing(soup, page_url)
        if not rows:
            print(f"  page {page}: no products found, stopping", file=sys.stderr)
            break

        for row in rows:
            detail = {"category": "Unknown", "upc": "", "stock": 0}
            if with_detail:
                detail = parse_detail(get_soup(session, row["product_url"], delay))
            books.append(Book(**row, **detail))

        print(f"  page {page}: {len(rows)} items (total {len(books)})", file=sys.stderr)

    return books


def build_report(df: pd.DataFrame, out_dir: Path, pages: int) -> None:
    """Write summary.md, report.html and the chart a client can look at."""
    by_category = (
        df.groupby("category")
        .agg(books=("title", "count"), mean_price=("price_gbp", "mean"), stock=("stock", "sum"))
        .sort_values("books", ascending=False)
    )
    top_expensive = df.nlargest(5, "price_gbp")[["title", "category", "price_gbp"]]
    rating_counts = df["rating"].value_counts().sort_index()

    lines = [
        "# Catalogue report",
        "",
        f"Source: {BASE_URL} - {pages} listing page(s), scraped {date.today().isoformat()}.",
        "",
        "## Headline numbers",
        "",
        f"- Books scraped: **{len(df)}**",
        f"- Categories: **{df['category'].nunique()}**",
        f"- Mean price: **GBP {df['price_gbp'].mean():.2f}**",
        f"- Median price: **GBP {df['price_gbp'].median():.2f}**",
        f"- Total stock: **{int(df['stock'].sum())}** copies",
        "",
        "## Categories (top 8 by number of books)",
        "",
        "| Category | Books | Mean price (GBP) | Stock |",
        "| --- | --- | --- | --- |",
    ]
    for name, row in by_category.head(8).iterrows():
        lines.append(f"| {name} | {int(row['books'])} | {row['mean_price']:.2f} | {int(row['stock'])} |")

    lines += ["", "## Most expensive books", "", "| Title | Category | Price (GBP) |", "| --- | --- | --- |"]
    for _, row in top_expensive.iterrows():
        lines.append(f"| {row['title']} | {row['category']} | {row['price_gbp']:.2f} |")

    lines += ["", "## Rating distribution", "", "| Stars | Books |", "| --- | --- |"]
    for stars, count in rating_counts.items():
        lines.append(f"| {int(stars)} | {int(count)} |")

    lines += [
        "",
        "_Generated by `scrape_books.py`. Portfolio demo project - not client work._",
        "",
    ]
    (out_dir / "summary.md").write_text("\n".join(lines), encoding="utf-8")

    # Chart: mean price per category for the categories with the most books.
    chart_path = out_dir / "price_by_category.png"
    chart_data = by_category.head(10)["mean_price"].sort_values()
    ax = chart_data.plot(kind="barh", figsize=(8, 4.5), color="#3f6f5f")
    ax.set_xlabel("Mean price (GBP)")
    ax.set_title("Mean book price by category")
    ax.figure.tight_layout()
    ax.figure.savefig(chart_path, dpi=150)
    ax.figure.clf()

    # One-page HTML report with the chart and the summary tables inlined.
    table_html = by_category.head(10).reset_index().to_html(
        index=False, float_format=lambda value: f"{value:.2f}", border=0, classes="grid"
    )
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Catalogue report</title>
<style>
  body {{ font-family: -apple-system, Segoe UI, Roboto, sans-serif; margin: 32px auto; max-width: 860px; color: #1c1c1c; }}
  h1 {{ font-size: 26px; margin-bottom: 4px; }}
  p.sub {{ color: #666; margin-top: 0; }}
  table.grid {{ border-collapse: collapse; width: 100%; font-size: 14px; }}
  table.grid th, table.grid td {{ text-align: left; padding: 6px 10px; border-bottom: 1px solid #e6e6e6; }}
  .kpi {{ display: flex; gap: 28px; margin: 20px 0 8px; }}
  .kpi div span {{ display: block; color: #666; font-size: 12px; text-transform: uppercase; letter-spacing: .04em; }}
  .kpi div strong {{ font-size: 22px; }}
  img {{ max-width: 100%; margin: 12px 0 20px; }}
  footer {{ color: #888; font-size: 12px; margin-top: 28px; }}
</style></head>
<body>
  <h1>Catalogue report</h1>
  <p class="sub">{len(df)} books from {pages} listing page(s) of books.toscrape.com, scraped {date.today().isoformat()}.</p>
  <div class="kpi">
    <div><span>Books</span><strong>{len(df)}</strong></div>
    <div><span>Categories</span><strong>{df['category'].nunique()}</strong></div>
    <div><span>Mean price</span><strong>GBP {df['price_gbp'].mean():.2f}</strong></div>
    <div><span>Total stock</span><strong>{int(df['stock'].sum())}</strong></div>
  </div>
  <img src="price_by_category.png" alt="Mean price by category">
  <h2>Categories</h2>
  {table_html}
  <footer>Generated by scrape_books.py. Portfolio demo project - not client work.</footer>
</body></html>
"""
    (out_dir / "report.html").write_text(html, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Scrape books.toscrape.com and build a clean report.")
    parser.add_argument("--pages", type=int, default=3, help="listing pages to crawl (50 books each)")
    parser.add_argument("--out", default="output", help="output folder")
    parser.add_argument("--delay", type=float, default=0.25, help="seconds to wait between requests")
    parser.add_argument("--no-detail", action="store_true", help="skip detail pages (no category/UPC/stock)")
    args = parser.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"Scraping {args.pages} page(s) from {BASE_URL}", file=sys.stderr)
    books = scrape(args.pages, args.delay, not args.no_detail)
    if not books:
        print("Nothing scraped - check your internet connection.", file=sys.stderr)
        return 1

    df = pd.DataFrame([asdict(book) for book in books])
    df = df.drop_duplicates(subset=["upc", "title"]).sort_values(["category", "title"]).reset_index(drop=True)

    csv_path = out_dir / "books.csv"
    df.to_csv(csv_path, index=False, quoting=csv.QUOTE_MINIMAL, encoding="utf-8")

    build_report(df, out_dir, args.pages)

    print(f"\nWrote {len(df)} rows to {csv_path}", file=sys.stderr)
    print(f"Wrote {out_dir / 'summary.md'}, {out_dir / 'report.html'} and {out_dir / 'price_by_category.png'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
