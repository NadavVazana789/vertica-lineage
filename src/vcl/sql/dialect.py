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

How the TIMESERIES clause works (sqlglot 25.24.0)
-------------------------------------------------
Vertica supports gap-filling / interpolation via:

    SELECT ... FROM t TIMESERIES <slice> AS '<interval>' OVER ( [PARTITION BY ...] ORDER BY <time> )

It sits between WHERE and GROUP BY. Two distinct probing findings shaped the hook:

1. ``TIMESERIES`` is NOT a sqlglot keyword — it tokenizes as a plain ``VAR``. The Postgres
   parser therefore consumes it as the *table alias* of the FROM table (``FROM t TIMESERIES``
   parses as ``t AS TIMESERIES``) and then chokes on the slice name. We block that by
   overriding ``_parse_table_alias`` to refuse a ``VAR`` whose text is ``TIMESERIES``.

2. With the alias no longer eaten, ``_parse_query_modifiers`` runs its modifier loop, breaks
   at the (now un-consumed) ``TIMESERIES`` VAR (it is not in ``QUERY_MODIFIER_PARSERS``), and
   returns. We override ``_parse_query_modifiers`` to, after super() returns, detect the
   ``TIMESERIES`` VAR, parse the clause into a custom ``TimeSeries`` node attached under the
   ``timeseries`` arg of the Select, then call super() once more so any trailing GROUP BY /
   HAVING / ORDER BY / LIMIT modifiers are still consumed.

The OVER window reuses the very same _parse_window gotcha as AnalyticLimit above (do NOT
pre-consume OVER; hand it a throw-away sentinel ``this`` dropped at generation).

Generator placement is STRUCTURAL, not textual. ``query_modifiers`` is overridden to
mirror sqlglot's own modifier assembly (sqlglot 25.24.0) and emit the rendered TIMESERIES
clause from its fixed AST position — between ``where`` and ``group`` — by calling
``self.sql(expression, "timeseries")`` inline. An earlier implementation substring-searched
the already-rendered query for `` GROUP BY``/`` ORDER BY``/`` LIMIT`` and spliced there;
that matched keywords inside derived tables / subqueries / string literals and could land
the clause in the middle of an inner query. Rendering by AST position is subquery-safe: the
clause attaches to whichever Select owns it and never leaks into nested scopes.
"""
from __future__ import annotations

from sqlglot import exp
from sqlglot.dialects.postgres import Postgres
from sqlglot.helper import csv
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


# Keyword (case-insensitive) that introduces the TIMESERIES clause; it tokenizes as a VAR.
_TIMESERIES_KW = "TIMESERIES"


class TimeSeries(exp.Expression):
    """Vertica ``TIMESERIES <alias> AS '<interval>' OVER (PARTITION BY ... ORDER BY <time>)``.

    arg_types:
      alias    -- the slice-time output identifier (e.g. ``slice_time``)
      interval -- the gap-fill interval string literal (e.g. ``'1 hour'``)
      window   -- the ``exp.Window`` carrying partition_by / order (the ORDER BY holds the
                  time expression that the slice column is derived from)
    """

    arg_types = {"alias": True, "interval": True, "window": True}


class Vertica(Postgres):
    class Parser(Postgres.Parser):
        def _parse_table_alias(self, alias_tokens=None):
            # TIMESERIES tokenizes as a VAR and would otherwise be swallowed as the FROM
            # table's alias. Refuse it here so the query-modifier hook can claim the clause.
            if (
                self._curr is not None
                and self._curr.token_type == TokenType.VAR
                and self._curr.text.upper() == _TIMESERIES_KW
            ):
                return None
            return super()._parse_table_alias(alias_tokens)

        def _parse_timeseries(self) -> "TimeSeries":
            # Cursor is on the TIMESERIES VAR token.
            self._advance()  # consume TIMESERIES
            alias = self._parse_id_var()
            self._match(TokenType.ALIAS)  # AS
            interval = self._parse_string()
            # Same OVER-consumption gotcha as AnalyticLimit: do NOT consume OVER ourselves.
            window = self._parse_window(exp.Anonymous(this=_WINDOW_SENTINEL))
            return self.expression(
                TimeSeries, alias=alias, interval=interval, window=window
            )

        def _parse_query_modifiers(self, this):
            this = super()._parse_query_modifiers(this)
            if (
                isinstance(this, exp.Select)
                and self._curr is not None
                and self._curr.token_type == TokenType.VAR
                and self._curr.text.upper() == _TIMESERIES_KW
            ):
                this.set("timeseries", self._parse_timeseries())
                # Resume modifier parsing for any trailing GROUP BY / HAVING / ORDER BY / LIMIT.
                this = super()._parse_query_modifiers(this)
            return this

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

        def timeseries_sql(self, expression: TimeSeries) -> str:
            alias = self.sql(expression, "alias")
            interval = self.sql(expression, "interval")
            # Render the window without its sentinel ``this`` so only OVER (...) shows.
            window_expr = expression.args["window"].copy()
            window_expr.set("this", None)
            window = self.sql(window_expr).strip()  # -> "OVER (PARTITION BY ...)"
            return self.seg(f"TIMESERIES {alias} AS {interval} {window}")

        def query_modifiers(self, expression: exp.Expression, *sqls: str) -> str:
            # Emit the TIMESERIES clause from its fixed AST position (between WHERE and
            # GROUP BY) rather than by substring-searching the rendered query. When no
            # TIMESERIES is attached to this Select we defer entirely to the base impl so
            # existing behaviour is byte-for-byte preserved.
            if not expression.args.get("timeseries"):
                return super().query_modifiers(expression, *sqls)
            # Mirror sqlglot 25.24.0's Generator.query_modifiers assembly exactly, adding
            # one line: self.sql(expression, "timeseries") between "where" and "group".
            # Because each piece is rendered from its own AST node, a derived table /
            # subquery / string literal that happens to contain GROUP BY / ORDER BY / LIMIT
            # can never capture the clause — it lands on this Select alone.
            limit = expression.args.get("limit")
            if self.LIMIT_FETCH == "LIMIT" and isinstance(limit, exp.Fetch):
                limit = exp.Limit(expression=exp.maybe_copy(limit.args.get("count")))
            elif self.LIMIT_FETCH == "FETCH" and isinstance(limit, exp.Limit):
                limit = exp.Fetch(direction="FIRST", count=exp.maybe_copy(limit.expression))
            return csv(
                *sqls,
                *[self.sql(join) for join in expression.args.get("joins") or []],
                self.sql(expression, "connect"),
                self.sql(expression, "match"),
                *[self.sql(lateral) for lateral in expression.args.get("laterals") or []],
                self.sql(expression, "prewhere"),
                self.sql(expression, "where"),
                self.sql(expression, "timeseries"),  # TIMESERIES: after WHERE, before GROUP BY
                self.sql(expression, "group"),
                self.sql(expression, "having"),
                *[gen(self, expression) for gen in self.AFTER_HAVING_MODIFIER_TRANSFORMS.values()],
                self.sql(expression, "order"),
                *self.offset_limit_modifiers(expression, isinstance(limit, exp.Fetch), limit),
                *self.after_limit_modifiers(expression),
                self.options_modifier(expression),
                sep="",
            )


Vertica  # noqa: B018  — referenced so the import registers the dialect
