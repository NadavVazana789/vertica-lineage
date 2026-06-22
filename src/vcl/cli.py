import argparse, json, sys
from datetime import datetime, timezone
from pathlib import Path

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="vcl", description="Vertica column-lineage compiler")
    sub = p.add_subparsers(dest="command")
    b = sub.add_parser("build", help="Build the lineage artifact from a repo")
    b.add_argument("--repo", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--report")
    b.add_argument("--catalog")
    s = sub.add_parser("serve", help="Serve the lineage artifact as a read-only HTTP API")
    s.add_argument("--artifact", required=True, help="Path to the .duckdb artifact")
    s.add_argument("--host", default="127.0.0.1", help="Bind host (default 127.0.0.1)")
    s.add_argument("--port", type=int, default=8000, help="Bind port (default 8000)")
    return p

def cmd_build(args) -> int:
    repo = Path(args.repo)
    if not repo.is_dir():
        print(f"error: repo not found: {repo}", file=sys.stderr)
        return 2
    from vcl.collector import collect
    from vcl.schema import DdlCatalog, SchemaResolver
    from vcl.assemble import assemble
    from vcl.artifact import write_artifact

    def _looks_like_ddl(sql: str) -> bool:
        # Ignore leading line comments so a commented CREATE TABLE still counts.
        body = "\n".join(
            ln for ln in sql.splitlines() if not ln.lstrip().startswith("--")
        ).strip().lower()
        return body.startswith("create table")

    ddl_texts = [u.sql for u in collect(str(repo)) if _looks_like_ddl(u.sql)]
    ddl_catalog = DdlCatalog.from_sql_texts(ddl_texts)
    if args.catalog:
        from vcl.catalog_config import load_vertica_catalog
        resolver = SchemaResolver(primary=load_vertica_catalog(args.catalog), fallback=ddl_catalog)
    else:
        resolver = SchemaResolver(primary=ddl_catalog, fallback=None)

    graph, report = assemble(str(repo), resolver)
    report.timestamp = datetime.now(timezone.utc).isoformat()
    write_artifact(graph, report, args.out)
    if args.report:
        Path(args.report).write_text(json.dumps(report.__dict__, indent=2), encoding="utf-8")
    print(f"built {len(graph.tables)} tables, {len(graph.columns)} columns -> {args.out}")
    return 0

def main(argv=None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 1
    if args.command == "build":
        return cmd_build(args)
    if args.command == "serve":
        from vcl.viewer.serve import run
        run(args.artifact, host=args.host, port=args.port)
        return 0
    parser.print_help()
    return 0
