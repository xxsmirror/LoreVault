"""LoreVault CLI entry point."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from lorevault.config.loader import load_all_sites, load_site_config
from lorevault.extractor.html_extractor import HtmlExtractor
from lorevault.frontier.db import FrontierDB
from lorevault.frontier.url_utils import filter_urls
from lorevault.paths import db_path, output_dir
from lorevault.runner import build_discovery

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent


def cmd_validate(args: argparse.Namespace) -> None:
    """Validate site YAML configurations and print merged effective parameters."""
    if args.site_id:
        yaml_path = _PROJECT_ROOT / "sites" / f"{args.site_id}.yaml"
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
    print(f"  enabled:           {merged['enabled']}")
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
    db = FrontierDB(db_path())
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
        description="LoreVault - Local-first polite web content archiver",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # validate
    p_validate = subparsers.add_parser("validate", help="Validate site YAML configurations")
    p_validate.add_argument("site_id", nargs="?", default=None, help="Specific site ID to validate")

    # status
    p_status = subparsers.add_parser("status", help="Show queue and document statistics")
    p_status.add_argument("site_id", nargs="?", default=None, help="Specific site ID")

    # errors
    p_errors = subparsers.add_parser("errors", help="List recent failed crawl records")
    p_errors.add_argument("site_id", nargs="?", default=None, help="Specific site ID")
    p_errors.add_argument("--limit", type=int, default=20, help="Max rows to show (default 20)")

    # run
    p_run = subparsers.add_parser("run", help="Run crawl for a site")
    p_run.add_argument("site_id", help="Site ID to crawl")
    p_run.add_argument("--max-pages", type=int, default=None, help="Override max pages per run")
    p_run.add_argument("--dry-run", action="store_true", help="Discovery only, no fetch")
    p_run.add_argument("--refresh", action="store_true", help="Re-check done pages")
    p_run.add_argument("--retry-failed", action="store_true",
                       help="Reset failed queue items to pending before running")

    # runall
    subparsers.add_parser("runall", help="Crawl all enabled sites sequentially")

    # backup
    p_backup = subparsers.add_parser("backup", help="Hot-backup DB + output/ to a timestamped zip")
    p_backup.add_argument("--out", default="backups", help="Backup directory (default backups/)")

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
    elif args.command == "errors":
        cmd_errors(args)
    elif args.command == "run":
        cmd_run(args)
    elif args.command == "runall":
        cmd_runall(args)
    elif args.command == "backup":
        cmd_backup(args)
    elif args.command == "sample":
        cmd_sample(args)
    else:
        parser.print_help()


def cmd_errors(args: argparse.Namespace) -> None:
    """List the most recent failed crawl records (time, site, URL, status, reason)."""
    db = FrontierDB(db_path())
    try:
        rows = db.recent_failures(args.site_id, limit=args.limit)
        if not rows:
            print("No failed records found.")
            return
        print(f"{'Time (UTC)':<22} {'Site':<16} {'Status':<7} URL")
        print("-" * 100)
        for row in rows:
            time_str = (row["updated_at"] or "")[:19]
            status = row["http_status"] if row["http_status"] is not None else "-"
            reason = row["error_msg"] or "unknown"
            print(f"{time_str:<22} {row['site_id']:<16} {status!s:<7} {row['url']}")
            print(f"{'':<22} {'':<16} {'':<7} -> {reason}")
    finally:
        db.close()


def cmd_backup(args: argparse.Namespace) -> None:
    """Hot-backup the SQLite DB + output/ tree into a timestamped zip."""
    from lorevault.backup import create_backup

    zip_path = create_backup(args.out)
    print(f"[OK] Backup created: {zip_path}")


def _load_site_or_exit(site_id: str):
    yaml_path = _PROJECT_ROOT / "sites" / f"{site_id}.yaml"
    try:
        return load_site_config(yaml_path)
    except FileNotFoundError:
        print(f"[ERROR] Site config not found: {yaml_path}")
        sys.exit(1)
    except Exception as e:
        print(f"[ERROR] Invalid config for '{site_id}': {e}")
        sys.exit(1)


def _execute_run(cfg, site_id: str, max_pages: int | None, refresh: bool) -> None:
    """Run one site end-to-end and print the audit summary line."""
    db = FrontierDB(db_path())
    try:
        fetcher = _build_fetcher(cfg)
        runner = _build_runner(cfg, db, fetcher)
        summary = runner.run(max_pages=max_pages, refresh=refresh)
        print(f"[RUN] Site '{site_id}' run #{summary.run_id} finished: "
              f"stop_reason={summary.stop_reason} "
              f"fetched={summary.pages_fetched} saved={summary.pages_saved} "
              f"unchanged={summary.pages_unchanged} failed={summary.pages_failed}")
    finally:
        db.close()


def cmd_run(args: argparse.Namespace) -> None:
    """Run a crawl for a site (Discovery -> Frontier -> Robots -> Fetcher -> Extractor -> Storage)."""
    cfg = _load_site_or_exit(args.site_id)

    max_pages = args.max_pages or cfg.max_pages_per_run
    if max_pages is not None and not (1 <= max_pages <= 500):
        print(f"[ERROR] --max-pages must be between 1 and 500, got {max_pages}")
        sys.exit(1)

    if args.dry_run:
        fetcher = _build_fetcher(cfg)
        discovery = build_discovery(cfg, fetcher)
        discovered = discovery.discover()
        filtered = filter_urls(
            discovered,
            cfg.allowed_domains,
            cfg.discovery.include_patterns,
            cfg.discovery.exclude_patterns,
        )
        print(f"[DRY-RUN] Site: {args.site_id}")
        print(f"[DRY-RUN] Discovered {len(discovered)} URLs, "
              f"{len(filtered)} after domain/pattern filters (max_pages={max_pages})")
        for url in filtered[:20]:
            print(f"  {url}")
        if len(filtered) > 20:
            print(f"  ... and {len(filtered) - 20} more")
        return

    db = FrontierDB(db_path())
    try:
        if args.retry_failed:
            requeued = db.retry_failed(args.site_id)
            print(f"[RETRY] Reset {requeued} failed item(s) to pending for '{args.site_id}'")
        if not cfg.enabled:
            print(f"[SKIP] Site '{args.site_id}' is disabled (enabled: false) - nothing to run")
            return
    finally:
        db.close()

    _execute_run(cfg, args.site_id, max_pages, args.refresh)


def cmd_runall(args: argparse.Namespace) -> None:
    """Sequentially crawl every enabled site in sites/*.yaml."""
    sites = load_all_sites()
    if not sites:
        print("No site configurations found in sites/ directory.")
        return
    enabled = {sid: cfg for sid, cfg in sorted(sites.items()) if cfg.enabled}
    for sid, cfg in sorted(sites.items()):
        if not cfg.enabled:
            print(f"[SKIP] Site '{sid}' is disabled (enabled: false)")
    if not enabled:
        print("No enabled sites to run.")
        return
    print(f"[RUNALL] {len(enabled)} enabled site(s): {', '.join(enabled.keys())}")
    for site_id, cfg in enabled.items():
        print(f"\n=== {site_id} ===")
        _execute_run(cfg, site_id, None, False)


def _build_runner(cfg, db: FrontierDB, fetcher) -> "CrawlRunner":
    """Assemble the full pipeline (robots gate, rate limiter, breaker, extractor, store)."""
    from lorevault.fetcher.circuit_breaker import CircuitBreaker
    from lorevault.fetcher.rate_limit import RateLimiter
    from lorevault.fetcher.robots import RobotsGatekeeper
    from lorevault.runner import CrawlRunner
    from lorevault.storage.markdown_store import MarkdownStore

    merged = cfg.merged_view()
    out_dir = output_dir()
    robots_gate = RobotsGatekeeper(
        policy=merged["robots_policy"],
        user_agent=merged["fetcher"]["user_agent"],
        use_proxy=merged["use_proxy"],
        timeout_sec=merged["fetcher"]["timeout_sec"],
    )
    rate_limiter = RateLimiter(
        min_delay_sec=merged["rate_limit"]["min_delay_sec"],
        jitter_sec=merged["rate_limit"]["jitter_sec"],
    )
    breaker = CircuitBreaker(
        error_statuses=set(merged["circuit_breaker"]["error_statuses"]),
        max_consecutive_errors=merged["circuit_breaker"]["max_consecutive_errors"],
    )
    extractor = HtmlExtractor(
        mode=cfg.extractor.mode,
        content_selector=cfg.extractor.content_selector,
        remove_selectors=cfg.extractor.remove_selectors,
        preserve_embed_links=cfg.extractor.preserve_embed_links,
        plugin=cfg.extractor.plugin,
    )
    store = MarkdownStore(out_dir)
    return CrawlRunner(
        cfg=cfg,
        db=db,
        fetcher=fetcher,
        output_dir=out_dir,
        robots_gate=robots_gate,
        rate_limiter=rate_limiter,
        breaker=breaker,
        extractor=extractor,
        store=store,
    )


def _build_fetcher(cfg):
    """Build a fetcher from site config (httpx by default, playwright if selected)."""
    merged = cfg.merged_view()
    fetcher_cfg = merged["fetcher"]

    if fetcher_cfg["engine"] == "playwright":
        from lorevault.fetcher.playwright_fetcher import PlaywrightFetcher

        return PlaywrightFetcher(
            timeout_sec=fetcher_cfg["timeout_sec"],
            max_bytes=fetcher_cfg["max_bytes"],
            user_agent=fetcher_cfg["user_agent"],
            use_proxy=merged["use_proxy"],
            headers=fetcher_cfg["headers"],
            cookie_env=fetcher_cfg["cookie_env"],
        )

    from lorevault.fetcher.httpx_fetcher import HttpxFetcher

    return HttpxFetcher(
        timeout_sec=fetcher_cfg["timeout_sec"],
        max_bytes=fetcher_cfg["max_bytes"],
        user_agent=fetcher_cfg["user_agent"],
        use_proxy=merged["use_proxy"],
        headers=fetcher_cfg["headers"],
    )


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
