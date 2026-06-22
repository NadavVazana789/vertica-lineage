r"""Generate a large stress repo to eyeball the viewer at scale.

60 schemas arranged as 6 parallel chains of 10 layers, each table 50 columns
wide (wide tables feeding wide tables), plus a Vertica ``LIMIT n OVER (...)``.

Usage (from the project root):
    .\.venv\Scripts\python.exe examples\stress_demo\generate.py
    .\.venv\Scripts\vcl.exe build --repo examples\stress_demo --out examples\stress_demo\lineage.duckdb
    .\.venv\Scripts\vcl.exe serve --artifact examples\stress_demo\lineage.duckdb
"""
from pathlib import Path

N_CHAINS = 6
DEPTH = 10           # N_CHAINS * DEPTH = 60 schemas
N_COLS = 50


def main():
    root = Path(__file__).parent
    (root / "ddl").mkdir(parents=True, exist_ok=True)
    (root / "sql").mkdir(parents=True, exist_ok=True)

    cols = [f"c{i:02d}" for i in range(N_COLS)]
    coldef = ", ".join(f"{c} INT" for c in cols)
    collist = ", ".join(cols)

    ddl, sql = [], []
    for k in range(N_CHAINS):
        # every table is named 't' -> the same name reused across all 60 schemas
        schemas = [f"src_c{k}"] + [f"wh_c{k}_{j}" for j in range(1, DEPTH)]
        for j, sch in enumerate(schemas):
            ddl.append(f"CREATE TABLE {sch}.t ({coldef});")
            if j > 0:
                sql.append(f"INSERT INTO {sch}.t SELECT {collist} FROM {schemas[j-1]}.t;")

    ddl.append(f"CREATE TABLE src_c0.topk ({cols[0]} INT, {cols[1]} INT);")
    sql.append(
        f"INSERT INTO src_c0.topk SELECT {cols[0]}, {cols[1]} FROM src_c0.t "
        f"LIMIT 1 OVER (PARTITION BY {cols[0]} ORDER BY {cols[1]} DESC);")

    (root / "ddl" / "all.sql").write_text("\n".join(ddl), encoding="utf-8")
    (root / "sql" / "build.sql").write_text("\n".join(sql), encoding="utf-8")
    print(f"generated {N_CHAINS*DEPTH} schemas, {N_COLS}-col tables under {root}")


if __name__ == "__main__":
    main()
