# non-DAG helper module; the DAG-only collector must ignore this.
def target_table(env: str) -> str:
    return f'{env}_sales.orders'
