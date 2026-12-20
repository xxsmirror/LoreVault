"""LoreVault CLI entry point."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from lorevault.config.loader import load_all_sites, load_site_config
from lorevault.frontier.db import FrontierDB


def cmd_validate(args: argparse.Namespace) -> None:
    """Validate site YAML configurations and print merged effective parameters."""
    if args.site_id:
        sites_dir = Path(__file__).resolve().parent.parent.parent / "sites"
        yaml_path = sites_dir / f"{args.site_id}.yaml"
        try:
            cfg = load_site_config(yaml_path)
        except FileNotFoundError:
            print(f"[ERROR] Site config not found: {yaml_path}")
            sys.exit(1)
        except Exception as e:
            print(f"[ERROR] Invalid config for '{args.site_id}': {e}")
            sys.exit(1)
        _print_site_config(cfg)
    else:
        sites = load_all_sites()
        if not sites:
            print("No site configurations found in sites/ directory.")
            return
        for site_id, cfg in sorted(sites.items()):
            print(f"\n{'=' * 60}")
            print(f"  Site: {site_id}")
            print(f"{'=' * 60}")
            _print_site_config(cfg)


def _print_site_config(cfg) -> None:
    merged = cfg.merged_view()
    print(f"  name:              {merged['name']}")
    print(f"  profile:           {merged['profile']}")
    print(f"  base_url:          {merged['base_url']}")
    print(f"  allowed_domains:   {', '.join(merged['allowed_domains'])}")
    print(f"  use_proxy:         {merged['use_proxy']}")
    print(f"  robots_policy:     {merged['robots_policy']}")
    print(f"  max_pages_per_run: {merged['max_pages_per_run']}")
    print(f"  rate_limit:        {merged['rate_limit']}")
    print(f"  circuit_breaker:   {merged['circuit_breaker']}")
    print(f"  fetcher:           engine={merged['fetcher']['engine']}, "
          f"timeout={merged['fetcher']['timeout_sec']}s, "
          f"max_bytes={merged['fetcher']['max_bytes']}")
    print(f"  discovery:         mode={merged['discovery']['mode']}, "
          f"entry_urls={merged['discovery']['entry_urls']}")
    print(f"  extractor:         mode={merged['extractor']['mode']}")


def cmd_status(args: argparse.Namespace) -> None:
    """Show queue statistics and document counts."""
    db_path = Path(__file__).resolve().parent.parent.parent / "data" / "lorevault.db"
    db = FrontierDB(db_path)
    try:
        sites = load_all_sites()
        if args.site_id:
            _print_site_status(db, args.site_id, sites)
        else:
            if not sites:
                print("No site configurations found.")
                return
            for site_id in sorted(sites.keys()):
                _print_site_status(db, site_id, sites)
    finally:
        db.close()


def _print_site_status(db: FrontierDB, site_id: str, sites: dict) -> None:
    stats = db.queue_stats(site_id)
    doc_count = db.document_count(site_id)
    latest_run = db.get_latest_run(site_id)
    print(f"\n--- {site_id} ---")
    print(f"  Queue:  pending={stats['pending']}  done={stats['done']}  "
          f"failed={stats['failed']}  skipped={stats['skipped']}")
    print(f"  Documents saved: {doc_count}")
    if latest_run:
        stop = latest_run.get("stop_reason") or "running"
        print(f"  Last run: {stop} "
              f"(fetched={latest_run['pages_fetched']}, saved={latest_run['pages_saved']}, "
              f"failed={latest_run['pages_failed']})")
    else:
        print(f"  Last run: (none)")


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="lv",
        description="LoreVault — Local-first polite web content archiver",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # validate
    p_validate = subparsers.add_parser("validate", help="Validate site YAML configurations")
    p_validate.add_argument("site_id", nargs="?", default=None, help="Specific site ID to validate")

    # status
    p_status = subparsers.add_parser("status", help="Show queue and document statistics")
    p_status.add_argument("site_id", nargs="?", default=None, help="Specific site ID")

    # run (stub for later slices)
    p_run = subparsers.add_parser("run", help="Run crawl for a site")
    p_run.add_argument("site_id", help="Site ID to crawl")
    p_run.add_argument("--max-pages", type=int, default=None, help="Override max pages per run")
    p_run.add_argument("--dry-run", action="store_true", help="Discovery only, no fetch")
    p_run.add_argument("--refresh", action="store_true", help="Re-check done pages")

    # sample (stub for later slices)
    p_sample = subparsers.add_parser("sample", help="Fetch a single URL for testing")
    p_sample.add_argument("url", help="URL to sample")
    p_sample.add_argument("--out", required=True, help="Output file path")
    p_sample.add_argument("--proxy", action="store_true", help="Use proxy")

    args = parser.parse_args()
    if args.command == "validate":
        cmd_validate(args)
    elif args.command == "status":
        cmd_status(args)
    elif args.command == "run":
        cmd_run(args)
    elif args.command == "sample":
        cmd_sample(args)
    else:
        parser.print_help()


def cmd_run(args: argparse.Namespace) -> None:
    """Run discovery for a site. --dry-run prints discovered URLs without fetching."""
    sites_dir = Path(__file__).resolve().parent.parent.parent / "sites"
    yaml_path = sites_dir / f"{args.site_id}.yaml"
    try:
        cfg = load_site_config(yaml_path)
    except FileNotFoundError:
        print(f"[ERROR] Site config not found: {yaml_path}")
        sys.exit(1)
    except Exception as e:
        print(f"[ERROR] Invalid config for '{args.site_id}': {e}")
        sys.exit(1)

    max_pages = args.max_pages or cfg.max_pages_per_run
    if max_pages is not None and not (1 <= max_pages <= 500):
        print(f"[ERROR] --max-pages must be between 1 and 500, got {max_pages}")
        sys.exit(1)

    # Build discovery
    fetcher = _build_fetcher(cfg)
    discovery = _build_discovery(cfg, fetcher)
    urls = discovery.discover()

    if args.dry_run:
        print(f"[DRY-RUN] Site: {args.site_id}")
        print(f"[DRY-RUN] Discovered {len(urls)} URLs (max_pages={max_pages})")
        for url in urls[:20]:
            print(f"  {url}")
        if len(urls) > 20:
            print(f"  ... and {len(urls) - 20} more")
        return

    # Non-dry-run: enqueue into SQLite (full crawl loop in slice 3)
    db_path = Path(__file__).resolve().parent.parent.parent / "data" / "lorevault.db"
    db = FrontierDB(db_path)
    try:
        inserted = db.enqueue_urls(args.site_id, urls[:max_pages])
        print(f"[RUN] Enqueued {inserted} new URLs for '{args.site_id}' (discovered={len(urls)})")
        print("[INFO] Full crawl loop will be implemented in slice 3.")
    finally:
        db.close()


def _build_fetcher(cfg):
    """Build a HttpxFetcher from site config."""
    from lorevault.fetcher.httpx_fetcher import HttpxFetcher

    merged = cfg.merged_view()
    return HttpxFetcher(
        timeout_sec=merged["fetcher"]["timeout_sec"],
        max_bytes=merged["fetcher"]["max_bytes"],
        user_agent=merged["fetcher"]["user_agent"],
        use_proxy=merged["use_proxy"],
        headers=merged["fetcher"]["headers"],
    )


def _build_discovery(cfg, fetcher):
    """Build the appropriate discovery strategy from config."""
    from lorevault.discovery.list_page import ListPageDiscovery
    from lorevault.discovery.sitemap import SitemapDiscovery
    from lorevault.discovery.url_list import UrlListDiscovery

    d = cfg.discovery
    if d.mode == "sitemap":
        return SitemapDiscovery(entry_urls=d.entry_urls, fetcher=fetcher)
    elif d.mode == "list_page":
        return ListPageDiscovery(
            entry_urls=d.entry_urls,
            link_selector=d.link_selector or "",
            next_page_selector=d.next_page_selector,
            max_discovery_pages=d.max_discovery_pages,
            fetcher=fetcher,
        )
    elif d.mode == "url_list":
        return UrlListDiscovery(entry_urls=d.entry_urls)
    else:
        raise ValueError(f"Unknown discovery mode: {d.mode}")


def cmd_sample(args: argparse.Namespace) -> None:
    """Fetch a single URL and save raw HTML to the output path (for offline testing)."""
    from lorevault.fetcher.httpx_fetcher import HttpxFetcher

    use_proxy = args.proxy
    fetcher = HttpxFetcher(use_proxy=use_proxy)
    result = fetcher.fetch(args.url)

    if not result.ok:
        print(f"[ERROR] Fetch failed: {result.error or result.status_code}")
        sys.exit(1)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(result.html)
    print(f"[OK] Saved {len(result.html)} bytes to {out_path}")
    print(f"     Status: {result.status_code}, Content-Type: {result.headers.get('content-type', 'unknown')}")


if __name__ == "__main__":
    main()
