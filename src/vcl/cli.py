import argparse

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="vcl", description="Vertica column-lineage compiler")
    sub = p.add_subparsers(dest="command")
    b = sub.add_parser("build", help="Build the lineage artifact from a repo")
    b.add_argument("--repo", required=True, help="Path to the SQL/DAG repo")
    b.add_argument("--out", required=True, help="Output artifact path (.duckdb)")
    b.add_argument("--report", help="Output build report path (.json)")
    b.add_argument("--catalog", help="Catalog config (omit to use repo DDL only)")
    return p

def main(argv=None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 0
    if args.command is None:
        parser.print_help()
        return 0
    return 0
