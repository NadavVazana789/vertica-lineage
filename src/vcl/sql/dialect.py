"""A Vertica sqlglot dialect: Postgres base plus the analytic ``LIMIT n OVER (...)``.

Corpus-hardening seam — extend Parser/Generator here as new Vertica idioms appear
in tests/corpus/. The round-trip tests are the contract.

How the analytic LIMIT works (sqlglot 25.24.0)
----------------------------------------------
Vertica supports an analytic top-k clause:

    SELECT ... LIMIT <n> OVER (PARTITION BY ... ORDER BY ...)

sqlglot's Postgres parser handles ``LIMIT <n>`` via ``_parse_limit`` (registered in
``QUERY_MODIFIER_PARSERS`` under ``TokenType.LIMIT``) but raises ``ParseError`` when an
``OVER`` window follows. We model the whole clause as a custom ``AnalyticLimit`` node
(``this`` = the inner ``exp.Limit``; ``window`` = an ``exp.Window``).

The crucial detail discovered by probing: ``_parse_window`` itself consumes the ``OVER``
token (it calls ``self._match_set(self.WINDOW_BEFORE_PAREN_TOKENS)``, which is ``{OVER}``).
If we ``_match(TokenType.OVER)`` ourselves first, ``_parse_window`` no longer sees ``OVER``,
returns ``this`` unchanged and leaves the ``(`` unconsumed → ParseError. So we must NOT
consume ``OVER`` — we only peek at it, then hand a throw-away ``this`` to ``_parse_window``
and let it consume ``OVER`` plus the parenthesised window spec (PARTITION BY / ORDER BY).
The throw-away ``this`` is dropped at generation time so only ``OVER (...)`` is rendered.
"""
from __future__ import annotations

from sqlglot import exp
from sqlglot.dialects.postgres import Postgres
from sqlglot.tokens import TokenType

# Sentinel attached as the Window's ``this`` during parsing; never rendered (dropped in
# the generator). It exists only because ``_parse_window`` expects a non-None expression
# to hang the OVER spec on.
_WINDOW_SENTINEL = "__vcl_analytic_limit__"


class AnalyticLimit(exp.Expression):
    """Vertica ``LIMIT <n> OVER (PARTITION BY ... ORDER BY ...)`` clause.

    arg_types:
      this   -- the inner ``exp.Limit`` (carries the count, e.g. ``LIMIT 1``)
      window -- the ``exp.Window`` carrying partition_by / order
    """

    arg_types = {"this": True, "window": True}


class Vertica(Postgres):
    class Parser(Postgres.Parser):
        def _parse_limit(self, this=None, top=False, skip_limit_token=False):
            limit = super()._parse_limit(
                this=this, top=top, skip_limit_token=skip_limit_token
            )
            # Only the plain ``LIMIT <n>`` form can carry an analytic OVER clause.
            if (
                isinstance(limit, exp.Limit)
                and self._curr is not None
                and self._curr.token_type == TokenType.OVER
            ):
                # Do NOT consume OVER here — _parse_window consumes it itself.
                window = self._parse_window(exp.Anonymous(this=_WINDOW_SENTINEL))
                if isinstance(window, exp.Window):
                    return self.expression(AnalyticLimit, this=limit, window=window)
            return limit

    class Generator(Postgres.Generator):
        # Override Postgres's TRANSFORMS that convert Vertica-native functions to
        # PostgreSQL equivalents. Each override renders the function as Vertica expects.
        TRANSFORMS = {
            **Postgres.Generator.TRANSFORMS,
            # Postgres converts DateDiff → AGE(...). Vertica spells it DATEDIFF(part, start, end).
            # The Vertica parse (default Func builder) maps: this=part, expression=start, unit=end.
            # function_fallback_sql iterates arg_types in order → DATEDIFF(this, expression, unit).
            exp.DateDiff: lambda self, e: self.function_fallback_sql(e),
        }

        def analyticlimit_sql(self, expression: AnalyticLimit) -> str:
            count = self.sql(expression, "this").strip()  # -> "LIMIT 1"
            count = count if count.upper().startswith("LIMIT") else f"LIMIT {count}"
            # Render the window without its sentinel ``this`` so only OVER (...) shows.
            window_expr = expression.args["window"].copy()
            window_expr.set("this", None)
            window = self.sql(window_expr).strip()  # -> "OVER (PARTITION BY ...)"
            return f"{self.seg(count)} {window}"


Vertica  # noqa: B018  — referenced so the import registers the dialect
