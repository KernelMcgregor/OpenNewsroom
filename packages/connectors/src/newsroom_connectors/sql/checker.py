"""The SQL checker (docs/memory.md, Part 3; ADR 0068): before any query reaches the owner's
database it must be one read-only SELECT, checked in code on the whole parsed query.

A write can hide inside a SELECT (a data-modifying WITH, SELECT INTO, FOR UPDATE), and a function
can have side effects (pg_sleep, lo_export, load_extension), so every node is walked; a check of
the first word would pass all of them. This is one of three locks, never the only one: the
connection is opened read-only and runs in a read-only transaction (runners, ADR 0068), and the
owner is asked for a read-only database user.

Parsed with sqlglot (MIT, no dependencies of its own).
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import traverse_scope
from sqlglot.schema import MappingSchema

Dialect = Literal["sqlite", "postgres"]
MAX_SCOPE_CHARS = 400  # which rows an answer covers, shown whole to the judge (ADR 0071)

# The most rows a query may return to the agent; the checker asks for one more, so a runner can
# tell a full answer from a cut one.
MAX_ROWS = 200

# Statements and clauses that write, lock, change the session or reach outside the database.
# Found anywhere in the tree, not just at its top.
FORBIDDEN: dict[type[exp.Expression], str] = {
    exp.Insert: "INSERT",
    exp.Update: "UPDATE",
    exp.Delete: "DELETE",
    exp.Merge: "MERGE",
    exp.Create: "CREATE",
    exp.Drop: "DROP",
    exp.Alter: "ALTER",
    exp.Into: "SELECT INTO (it creates a table)",
    exp.Lock: "FOR UPDATE or FOR SHARE (it takes a lock)",
    exp.Set: "SET",
    exp.Pragma: "PRAGMA",
    exp.Attach: "ATTACH",
    exp.Detach: "DETACH",
    exp.Copy: "COPY",
    exp.Command: "a command",
    exp.Transaction: "a transaction",
    exp.Commit: "COMMIT",
    exp.Rollback: "ROLLBACK",
    exp.Grant: "GRANT",
    exp.NextValueFor: "nextval (it moves a sequence)",
}

# Functions are allowed only by name, from these lists; everything else is refused. sqlglot knows
# hundreds of functions from every dialect, some of which read files (READ_CSV, READ_PARQUET) or
# have side effects, and a new sqlglot release can learn more, so "sqlglot knows it" proves
# nothing. These only compute: aggregates, windows, strings, numbers, dates, casts.
SAFE_FUNCTIONS = frozenset({
    "Abs", "ArrayAgg", "Avg", "Case", "Cast", "Ceil", "Coalesce", "Concat", "Count",
    "CurrentDate", "CurrentTimestamp", "Date", "DateAdd", "DateDiff", "DateSub", "DateTrunc",
    "Datetime", "DenseRank", "Exp", "Extract", "Floor", "Greatest", "GroupConcat", "If",
    "Initcap", "Lag", "Lead", "Least", "Left", "Length", "Ln", "Log", "LogicalAnd", "LogicalOr",
    "Lower", "Max", "Min", "Nullif", "Pow", "Rank", "Replace", "Reverse", "Right", "Round",
    "RowNumber", "Sign", "Sqrt", "Stddev", "StrPosition", "StrToDate", "StrToTime", "Substring",
    "Sum", "TimeToStr", "TimestampTrunc", "ToChar", "Trim", "TryCast", "TsOrDsToDate",
    "TsOrDsToTimestamp", "Typeof", "Upper", "Variance",
    # Operators sqlglot types as functions: AND, OR, COLLATE, regex matches, JSON reads.
    "And", "Or", "Xor", "Collate", "Exists", "RegexpLike", "RegexpILike", "JSONExtract",
    "JSONExtractScalar", "JSONBExtract", "JSONBExtractScalar", "JSONBContains",
})  # fmt: skip
# And every function call, as written out for the database, must name one of that database's own
# built-ins. A name that isn't one can only reach a function the owner's database defines
# (Postgres looks in pg_catalog first, then the search path), which can do anything.
BUILTINS: dict[str, frozenset[str]] = {
    "postgres": frozenset({
        "abs", "age", "array_agg", "avg", "bool_and", "bool_or", "btrim", "cast", "ceil", "exists",
        "ceiling", "coalesce", "concat", "count", "date_part", "date_trunc", "dense_rank",
        "every", "exp", "extract", "floor", "greatest", "initcap", "lag", "lead", "least", "left",
        "length", "ln", "log", "lower", "ltrim", "max", "min", "now", "nullif", "position", "power",
        "rank", "replace", "reverse", "right", "round", "row_number", "rtrim", "sign", "sqrt",
        "stddev", "string_agg", "strpos", "substr", "substring", "sum", "to_char", "to_date",
        "to_timestamp", "trim", "upper", "variance",
    }),
    "sqlite": frozenset({
        "abs", "avg", "cast", "ceil", "ceiling", "coalesce", "concat", "count", "date", "datetime",
        "exists",
        "dense_rank", "exp", "floor", "group_concat", "ifnull", "iif", "instr", "julianday", "lag",
        "lead", "length", "ln", "log", "lower", "ltrim", "max", "min", "nullif", "pow", "power",
        "printf", "format", "rank", "replace", "round", "row_number", "rtrim", "sign", "sqrt",
        "strftime", "substr", "substring", "sum", "time", "total", "trim", "typeof", "unixepoch",
        "upper", "json_extract",
    }),
}  # fmt: skip
_CALL = re.compile(r'\s*"?([A-Za-z_][A-Za-z0-9_]*)"?\s*\(')


class UnsafeQuery(ValueError):
    """The query isn't one read-only SELECT; `problems` says every reason, in plain words."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("; ".join(problems))


@dataclass(frozen=True)
class CheckedQuery:
    sql: str  # as it will run: in the dialect, with its row limit
    tables: frozenset[str]  # the tables it reads, schema.table when named so, CTEs left out
    dialect: Dialect
    # With a usage policy: every column it reads, "table.column" as the catalog names them in
    # the policy (lower case on SQLite), so a claim can be held to each one's meaning (ADR 0071)
    reads: tuple[str, ...] = ()


def check_query(
    sql: str,
    dialect: Dialect,
    limit: int = MAX_ROWS,
    readable: Mapping[str, Sequence[str]] | None = None,
) -> CheckedQuery:
    """`sql` if it's one read-only SELECT, with a row limit of at most `limit` (+1 to show a cut);
    UnsafeQuery with every problem otherwise. With `readable` (the owner's usage policy, ADR
    0069: each table that may be read, by name, with its columns), it may read only those, and
    `*` is written out as exactly those columns."""
    if not 1 <= limit <= MAX_ROWS:
        raise ValueError(f"limit: 1 to {MAX_ROWS}, not {limit}")
    try:
        return _checked(sql, dialect, limit, readable)
    except RecursionError as exc:  # nested past what a parser can walk: no real query is
        raise UnsafeQuery(["the query is nested too deeply to check"]) from exc


def _checked(
    sql: str, dialect: Dialect, limit: int, readable: Mapping[str, Sequence[str]] | None
) -> CheckedQuery:
    if not sql.strip():
        raise UnsafeQuery(["the query is empty"])
    try:
        statements = [s for s in sqlglot.parse(sql, read=dialect) if s is not None]
    except SqlglotError as exc:
        raise UnsafeQuery([f"can't read this as SQL ({first_line(exc)})"]) from exc
    if len(statements) != 1:
        raise UnsafeQuery([f"one statement only, not {len(statements)}"])
    root = statements[0]
    if isinstance(root, exp.Command):  # sqlglot's word for a statement it couldn't parse
        raise UnsafeQuery(["only a SELECT can run, and this checker can't read this statement"])
    if not isinstance(root, exp.Query):
        raise UnsafeQuery([f"only a SELECT can run, not {root.key.upper()}"])
    problems = []
    forbidden = tuple(FORBIDDEN)
    for node in root.walk():
        if isinstance(node, forbidden):
            words = next(w for k, w in FORBIDDEN.items() if isinstance(node, k))
            problems.append(f"{words} isn't allowed: a query only reads")
        elif isinstance(node, exp.Dot) and isinstance(node.expression, exp.Func):
            problems.append(f"the function {node.sql(dialect=dialect)} names a schema: only "
                            "plain built-in functions are allowed")  # fmt: skip
        elif (
            dialect == "postgres"
            and isinstance(node, (exp.Literal, exp.RawString))  # 'text' and $$text$$
            and "\\" in node.name
        ):
            # Read differently by a server with standard_conforming_strings off: a backslash
            # could end the string early and let what follows run. Refused on any server.
            problems.append("a backslash in a string isn't allowed")
        elif isinstance(node, exp.Operator):
            problems.append("OPERATOR(...) isn't allowed: it can call the database's own code")
        elif isinstance(node, exp.DataType) and node.this == exp.DataType.Type.USERDEFINED:
            kind = node.sql(dialect=dialect)
            problems.append(f"a cast to {kind} isn't allowed: only built-in types, since a type "
                            "of the database's own can run its own code")  # fmt: skip
        elif isinstance(node, exp.Anonymous):
            # A name sqlglot doesn't know: allowed only as one of the database's own built-ins,
            # written plainly (a quoted name is matched exactly, and could be anyone's).
            quoted = isinstance(node.this, exp.Identifier) and node.this.quoted
            if quoted or node.name.lower() not in BUILTINS[dialect]:
                problems.append(f"the function {node.name} isn't allowed")
        elif isinstance(node, exp.Func):
            call = _CALL.match(node.sql(dialect=dialect))
            if type(node).__name__ not in SAFE_FUNCTIONS or (
                call and call.group(1).lower() not in BUILTINS[dialect]
            ):
                problems.append(f"the function {node.sql_name()} isn't allowed")
    if problems:
        raise UnsafeQuery(list(dict.fromkeys(problems)))
    tables = _tables(root, dialect)
    reads: tuple[str, ...] = ()
    if readable is not None:
        root, reads = _within(root, tables, dialect, readable)
    limited = _limited(root, limit + 1)
    # Written out from the checked tree, never the text as given, and without comments: what
    # runs is exactly what was checked. Read back, it must be that same one query.
    out = limited.sql(dialect=dialect, comments=False)
    try:
        again = [s for s in sqlglot.parse(out, read=dialect) if s is not None]
    except SqlglotError:
        again = []
    if len(again) != 1 or again[0].sql(dialect=dialect, comments=False) != out:
        raise UnsafeQuery(["the query doesn't read back as itself once written out"])
    return CheckedQuery(out, tables, dialect, reads)


def _limited(root: exp.Query, cap: int) -> exp.Query:
    """The query with a row limit of at most `cap`; a set operation is wrapped, so its own
    ORDER BY and LIMIT keep their meaning."""
    if isinstance(root, exp.Select):
        current = root.args.get("limit")
        number = current.expression if isinstance(current, exp.Limit) else None
        if isinstance(number, exp.Literal) and number.is_int and int(number.name) <= cap:
            return root
        return root.limit(cap, copy=True)
    return exp.select("*").from_(root.subquery("q")).limit(cap)


def _within(
    root: exp.Query, tables: frozenset[str], dialect: Dialect, readable: Mapping[str, Sequence[str]]
) -> tuple[exp.Query, tuple[str, ...]]:
    """The query, with every column it reads resolved to its table, if it reads only what the
    owner's usage policy allows; UnsafeQuery otherwise. Each column is resolved against the
    readable columns alone, so a hidden one can't be named, and `*` stands for those only."""
    if not readable:
        raise UnsafeQuery(["nothing on this connection can be read yet: turn on sampling for it"])
    problems = []
    if dialect == "postgres":
        problems += [f"name the schema of {t}, e.g. myschema.{t}: a bare name can find another "
                     "table at run time" for t in sorted(tables) if "." not in t]  # fmt: skip
    problems += [f"{t} can't be read: it's excluded, waiting for review, or not on this "
                 "connection" for t in sorted(tables) if "." in t or dialect == "sqlite"
                 if t not in readable]  # fmt: skip
    if problems:
        raise UnsafeQuery(problems)
    if any(isinstance(alias.parent, exp.Table) and alias.columns
           for alias in root.find_all(exp.TableAlias)):  # fmt: skip
        # `members AS m(name)` renames the table's real columns in order, hidden ones too.
        raise UnsafeQuery(["a table's columns can't be renamed in FROM: alias each column "
                           "in the SELECT"])  # fmt: skip
    if any(join.args.get("kind") == "NATURAL" or join.args.get("method") == "NATURAL"
           for join in root.find_all(exp.Join)):  # fmt: skip
        # It joins on every column the tables share, hidden ones included: qualified against
        # the usable ones alone it would quietly mean something else.
        raise UnsafeQuery(["a NATURAL JOIN isn't allowed: name the join's columns with ON"])
    mapping: dict[str, Any] = {}
    for name, columns in readable.items():
        if not columns:
            continue  # nothing of it can be read
        place = mapping
        *parents, table = name.split(".")
        for part in parents:
            place = place.setdefault(part, {})
        place[table] = {column: "TEXT" for column in columns}
    # SQLite folds every name; Postgres keeps a quoted name's case, so its names are kept as
    # the catalog gives them, and what runs quotes them.
    fold = dialect == "sqlite"
    try:
        qualified = qualify(
            root.copy(),
            schema=MappingSchema(mapping, dialect=dialect, normalize=fold),
            dialect=dialect,
            validate_qualify_columns=True,
            quote_identifiers=not fold,
        )
    except SqlglotError as exc:
        raise UnsafeQuery([f"it reads something it can't: {first_line(exc)}"]) from exc
    if not isinstance(qualified, exp.Query):
        raise UnsafeQuery(["can't tell which columns this reads"])
    if (
        any(True for _ in qualified.find_all(exp.TableColumn))
        or any(isinstance(c.this, exp.Star) for c in qualified.find_all(exp.Column))
        or any(
            isinstance(e, exp.Star) for s in qualified.find_all(exp.Select) for e in s.expressions
        )
    ):
        # On Postgres an alias alone, or `m.*` inside an expression (`count(m.*)`,
        # `(m.*)::text`), is the whole row: every column, the hidden ones too.
        raise UnsafeQuery(["a whole row can't be read: name each column it needs"])
    for column in qualified.find_all(exp.Column):
        if not column.table and not _output_alias(column):
            # Every column it reads is resolved to its table; a bare name left is no column of
            # a readable table (a hidden one, in HAVING say) or, on Postgres, a whole row.
            raise UnsafeQuery([f"{column.name} isn't a column it can read: name each column "
                               "it needs"])  # fmt: skip

    def key(name: str) -> str:
        return name.lower() if fold else name

    allowed = {(t, key(c)) for t, cs in readable.items() for c in cs}
    reads: set[str] = set()
    for scope in traverse_scope(qualified):
        for column in scope.columns:
            source = scope.sources.get(column.table)
            if isinstance(source, exp.Table):
                name = _qualified(source, dialect)
                if (name, key(column.name)) not in allowed:
                    raise UnsafeQuery([f"{name}.{column.name} can't be read"])
                reads.add(f"{name}.{key(column.name)}")
    return qualified, tuple(sorted(reads))


def _output_alias(column: exp.Column) -> bool:
    """A bare name that's a whole ORDER BY item, naming one of its own SELECT's outputs: no
    table's column. Inside an expression (`-x`, `x COLLATE "C"`) Postgres reads it as the
    table's column, hidden or not, so only the name alone counts."""
    ordered = column.parent
    if not isinstance(ordered, exp.Ordered) or ordered.this is not column:
        return False
    order = ordered.parent
    select = order.parent if isinstance(order, exp.Order) else None
    if not isinstance(select, exp.Select):
        return False
    return column.name in {e.alias for e in select.expressions if isinstance(e, exp.Alias)}


def tables_read(sql: str, dialect: Dialect) -> frozenset[str] | None:
    """The tables a query or view definition reads, never fewer; None if it can't be read (a
    view whose tables aren't known is treated as reading anything: safe, never usable)."""
    try:
        root = sqlglot.parse_one(sql, read=dialect)
        if isinstance(root, exp.Create):
            root = root.expression
        return _tables(root, dialect) if isinstance(root, exp.Query) else None
    except (SqlglotError, RecursionError, UnsafeQuery):
        return None


def _tables(root: exp.Query, dialect: Dialect) -> frozenset[str]:
    """Every table the query reads, never fewer: what sqlglot's scopes resolve, and any table
    reference that isn't the name of one of the query's own WITHs. A WITH in one part of a query
    can't hide a real table of the same name read in another (the beat's allow-list, step 3)."""
    try:
        resolved = [src for scope in traverse_scope(root) for src in scope.sources.values()
                    if isinstance(src, exp.Table)]  # fmt: skip
    except SqlglotError as exc:
        raise UnsafeQuery([f"can't tell which tables this reads ({first_line(exc)})"]) from exc
    own = {cte.alias_or_name.lower() for cte in root.find_all(exp.CTE)}
    named = [t for t in root.find_all(exp.Table) if t.name.lower() not in own]
    return frozenset(_qualified(t, dialect) for t in [*resolved, *named] if t.name)


def _qualified(table: exp.Table, dialect: Dialect) -> str:
    """catalog.schema.table as written. Unquoted names fold to lower case, as both databases
    fold them; a quoted Postgres name keeps its case ("Fighters" isn't fighters there)."""
    parts = [table.args.get(k) for k in ("catalog", "db", "this")]
    return ".".join(_identifier(p, dialect) for p in parts if isinstance(p, exp.Identifier))


def _identifier(part: exp.Identifier, dialect: Dialect) -> str:
    return part.name if part.quoted and dialect == "postgres" else part.name.lower()


def _fold(name: str, dialect: Dialect) -> str:
    return name.lower() if dialect == "sqlite" else name


def first_line(exc: Exception, limit: int = 300) -> str:
    """An error's first line, for a message the agent or the owner reads."""
    text = str(exc).strip()
    return text.splitlines()[0][:limit] if text else type(exc).__name__


_AGGREGATES = (exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max)


# A declared foreign key: (table, its columns, the table they reference, the columns there),
# tables named as `_qualified` names them
Key = tuple[str, tuple[str, ...], str, tuple[str, ...]]


def made_up(sql: str, dialect: Dialect, keys: Sequence[Key]) -> list[str]:
    """Why a query's answer could say anything but what its tables hold (ADR 0071). Empty when
    it's plain; it's checked as the checker wrote it out. A plain answer:
    - returns only columns it reads, or a count, sum, average, min or max of one: a literal, a
      CASE or a REPLACE could make up a fact the database never held;
    - is one SELECT (no subquery, WITH or UNION) reading each table once;
    - joins only along a declared foreign key, by equality: a cross join or a join on anything
      else pairs real values that were never related ("Brooks" with "no");
    - joins to more rows (a table that references one already read) only from a table whose
      rows aren't already repeated, so no row is paired with another it isn't related to;
    - sums, averages or counts a column only of the table each row stands for, since a join
      repeats the others' rows (min, max and a count of distinct values hold either way)."""
    return _shape(sql, dialect, keys)[0]


def answer_labels(sql: str, dialect: Dialect, keys: Sequence[Key]) -> tuple[str, ...]:
    """What each value a plain answer returns is, from the query itself: `table.column`, or
    `COUNT(table.column)`, never a name it gave it (`AS result`), so a value is never shown to
    the judge under a label that isn't its own."""
    return _shape(sql, dialect, keys)[1]


def answer_scope(sql: str, dialect: Dialect, keys: Sequence[Key]) -> str:
    """Which rows a plain answer covers, from the query itself, each column named by its table:
    its filters, the groups it keeps, its order and how many rows it keeps. A count or a list
    covers only those ("1" on a transit budget vote is the votes Lena Brooks cast, not every
    vote), so the judge is shown it beside the answer. Empty when it covers every row."""
    try:
        root = sqlglot.parse_one(sql, read=dialect)
    except SqlglotError:
        return ""
    if not isinstance(root, exp.Select):
        return ""
    names = {}
    for table in root.find_all(exp.Table):
        alias = table.args.get("alias")
        given = alias.this if isinstance(alias, exp.TableAlias) else table.this
        if isinstance(given, exp.Identifier):
            names[_identifier(given, dialect)] = _qualified(table, dialect)
    only = next(iter(names.values())) if len(names) == 1 else "?"

    def said(node: exp.Expression) -> str:
        def labelled(n: exp.Expression) -> exp.Expression:
            if isinstance(n, exp.Column):
                where = n.args.get("table")
                table = names.get(_identifier(where, dialect), "?") if isinstance(
                    where, exp.Identifier) else only  # fmt: skip
                return exp.Var(this=f"{table}.{n.name}")
            return n

        return node.copy().transform(labelled).sql(dialect=dialect)

    def source(column: exp.Column) -> str:
        where = column.args.get("table")
        return names.get(_identifier(where, dialect), "?") if isinstance(
            where, exp.Identifier) else only  # fmt: skip

    # A key's own column pairs only join; every other condition in an ON filters, and is said
    pairs = {frozenset({(child, _fold(c, dialect)), (parent, _fold(r, dialect))})
             for child, columns, parent, references in keys
             for c, r in zip(columns, references, strict=True)}  # fmt: skip
    parts = ["distinct rows only: equal rows are shown once"] if root.args.get("distinct") else []
    for join in root.args.get("joins") or []:
        on = join.args.get("on")
        conditions: list[exp.Expression] = (
            [c for c in on.flatten() if isinstance(c, exp.Expression)]
            if isinstance(on, exp.And)
            else [on]
            if on is not None
            else []
        )
        shown = [
            c for c in conditions
            if not (isinstance(c, exp.EQ) and isinstance(c.this, exp.Column)
                    and isinstance(c.expression, exp.Column)
                    and frozenset({(source(c.this), _fold(c.this.name, dialect)),
                                   (source(c.expression), _fold(c.expression.name, dialect))})
                    in pairs)
        ]  # fmt: skip
        if shown:
            side = "only joined rows where" if join.side != "LEFT" else "joined only where"
            parts.append(f"{side} {' AND '.join(said(c) for c in shown)}")
    if isinstance(where := root.args.get("where"), exp.Where):
        parts.append(f"only rows where {said(where.this)}")
    if isinstance(having := root.args.get("having"), exp.Having):
        parts.append(f"only groups where {said(having.this)}")
    limit = root.args.get("limit")
    kept = limit.expression if isinstance(limit, exp.Limit) else None
    order = root.args.get("order")
    ordered = ", ".join(said(o) for o in order.expressions) if isinstance(order, exp.Order) else ""
    by = f", ordered by {ordered}" if ordered else ""
    if isinstance(kept, exp.Literal) and kept.is_int:
        if int(kept.this) <= MAX_ROWS:  # not the checker's own cap, which a cut answer shows
            parts.append(f"at most {kept.this} rows{by}")
    elif kept is not None:
        parts.append(f"at most {said(kept)} rows{by}")
    if isinstance(offset := root.args.get("offset"), exp.Offset):
        parts.append(f"skipping the first {said(offset.expression)} rows")
    return "; ".join(parts)


def _shape(sql: str, dialect: Dialect, keys: Sequence[Key]) -> tuple[list[str], tuple[str, ...]]:
    try:
        root = sqlglot.parse_one(sql, read=dialect)
    except SqlglotError as exc:
        return [f"it can't be read: {first_line(exc)}"], ()
    if not isinstance(root, exp.Select):
        return ["it isn't one SELECT: an answer is one plain SELECT, with no UNION"], ()
    if any(s is not root for s in root.find_all(exp.Select)) or root.find(exp.CTE):
        return ["it has a query inside it: an answer is one plain SELECT, with no WITH or "
                "subquery"], ()  # fmt: skip
    tables = [t for t in root.find_all(exp.Table)]
    if not tables:
        return ["it reads no table: an answer's values come from the database"], ()
    names: dict[str, str] = {}  # alias (or name) -> the table
    for table in tables:
        alias = table.args.get("alias")
        said = alias.this if isinstance(alias, exp.TableAlias) else table.this
        named = _identifier(said, dialect) if isinstance(said, exp.Identifier) else table.name
        if named in names or _qualified(table, dialect) in names.values():
            return [f"it reads {_qualified(table, dialect)} twice: read each table once"], ()
        names[named] = _qualified(table, dialect)
    only = next(iter(names.values())) if len(names) == 1 else None

    def source(column: exp.Column) -> str | None:
        said = column.args.get("table")
        if isinstance(said, exp.Identifier):
            return names.get(_identifier(said, dialect))
        return only

    problems, grain, left = _joins(root, dialect, keys, source)
    labels = []
    for output in root.expressions:
        value = output.this if isinstance(output, exp.Alias) else output
        if isinstance(value, exp.Column):
            if (origin := source(value)) is None:
                problems.append(f"say which table {value.name} is from (table.{value.name})")
                continue
            labels.append(f"{origin}.{value.name}")
            continue
        if isinstance(value, _AGGREGATES):
            distinct = isinstance(value.this, exp.Distinct)
            inner = value.this.expressions[0] if distinct and value.this.expressions else value.this
            func = type(value).__name__.upper()
            if isinstance(inner, exp.Star) and isinstance(value, exp.Count) and not distinct:
                if left:
                    problems.append("COUNT(*) with a LEFT JOIN counts rows with nothing joined: "
                                    "count a column of what you're counting")  # fmt: skip
                labels.append("COUNT(*)")
                continue
            if isinstance(inner, exp.Column):
                if (origin := source(inner)) is None:
                    problems.append(f"say which table {inner.name} is from (table.{inner.name})")
                    continue
                repeats = not distinct and not isinstance(value, exp.Min | exp.Max)
                if repeats and origin != grain:
                    problems.append(f"{output.sql(dialect=dialect)[:60]} counts {origin} rows the "
                                    f"joins repeat: use COUNT(DISTINCT ...), or {func} a column "
                                    f"of {grain}")  # fmt: skip
                labels.append(f"{func}({'DISTINCT ' if distinct else ''}{origin}.{inner.name})")
                continue
        problems.append(f"it returns {output.sql(dialect=dialect)[:60]}, not a column it reads: "
                        "return the columns themselves (or a count, sum, average, min or max "
                        "of one)")  # fmt: skip
    problems += _apart(root, dialect, source)
    if len(answer_scope(sql, dialect, keys)) > MAX_SCOPE_CHARS:
        problems.append("its filters are too long to show beside its answer: filter on less")
    return list(dict.fromkeys(problems)), tuple(labels)


def _apart(root: exp.Select, dialect: Dialect, source: Any) -> list[str]:
    """With an aggregate, or a GROUP BY or HAVING, one answer row can hold values from different
    rows: a column not grouped on comes from any one row (SQLite fills it from an arbitrary
    one, and drops the rest), and a MIN or MAX is one row's value, so beside another aggregate
    it reads as that row's ("Lena Brooks" beside a count of 3, which isn't hers). So each column
    returned is grouped on, every column grouped on is returned (a count of a smaller group
    than its line shows reads as the whole: "Maria Alvarez; 1" when she cast 2), and a MIN or
    MAX stands beside nothing but grouped columns."""
    values = [o.this if isinstance(o, exp.Alias) else o for o in root.expressions]
    group = root.args.get("group")
    if not any(isinstance(v, _AGGREGATES) for v in values) and not (
        group or root.args.get("having")
    ):
        return []
    items = group.expressions if isinstance(group, exp.Group) else []
    if isinstance(group, exp.Group) and (
        any(not isinstance(c, exp.Column) for c in items)
        or any(v for k, v in group.args.items() if k != "expressions")
    ):
        return ["GROUP BY only columns: no expression, ROLLUP, CUBE or GROUPING SETS, whose "
                "rows the labels don't show"]  # fmt: skip
    grouped = {(source(c), _fold(c.name, dialect)) for c in items}
    shown = {(source(v), _fold(v.name, dialect)) for v in values if isinstance(v, exp.Column)}
    hidden = sorted(f"{t}.{c}" for t, c in grouped - shown)
    problems = [
        f"it groups on {', '.join(hidden)} without returning it: return every column it groups "
        "on, or a count reads as the whole of a bigger group"
    ] if hidden else []  # fmt: skip
    problems += [
        f"{v.sql(dialect=dialect)[:60]} is returned beside an aggregate or a GROUP BY but not "
        "grouped on: GROUP BY it, or it comes from any one row"
        for v in values
        if isinstance(v, exp.Column) and (source(v), _fold(v.name, dialect)) not in grouped
    ]
    aggregates = [v for v in values if isinstance(v, _AGGREGATES)]
    if any(isinstance(v, exp.Min | exp.Max) for v in aggregates) and len(aggregates) > 1:
        problems.append("a MIN or MAX is one row's value: return it beside only the columns "
                        "grouped on, never another aggregate (a count included)")  # fmt: skip
    return problems


def _joins(
    root: exp.Select,
    dialect: Dialect,
    keys: Sequence[Key],
    source: Any,
) -> tuple[list[str], str, bool]:
    """Problems with how it joins, the table each row stands for, and whether any join is LEFT."""
    first = root.args.get("from_")
    start = first.this if isinstance(first, exp.From) else None
    if not isinstance(start, exp.Table):
        return ["it reads from something other than a table"], "", False
    read = [_qualified(start, dialect)]
    grain, left = read[0], False
    problems = []
    for join in root.args.get("joins") or []:
        table = join.this
        if not isinstance(table, exp.Table):
            return ["it joins something other than a table"], grain, left
        new = _qualified(table, dialect)
        on = join.args.get("on")
        if join.kind not in ("", "INNER", "OUTER") or join.side not in ("", "LEFT") or join.method:
            problems.append(f"{new} is joined by {join.sql(dialect=dialect)[:40]}: join with "
                            "JOIN or LEFT JOIN ... ON a listed join")  # fmt: skip
        elif on is None or join.args.get("using"):
            problems.append(f"{new} isn't joined ON a listed join: join each table ON one")
        else:
            pairs = set()
            for part in on.flatten() if isinstance(on, exp.And) else [on]:
                if isinstance(part, exp.EQ) and all(
                    isinstance(x, exp.Column) for x in part.args.values()
                ):
                    a, b = [
                        (source(x), _fold(x.name, dialect)) for x in (part.this, part.expression)
                    ]
                    pairs |= {(a, b), (b, a)}
            found = None
            for child, columns, parent, references in keys:
                if child == parent or new not in (child, parent):
                    continue
                if {child, parent} - {new} - set(read):
                    continue  # the other end isn't read before it
                on_key = zip(columns, references, strict=True)
                ends = [
                    ((child, _fold(c, dialect)), (parent, _fold(r, dialect))) for c, r in on_key
                ]
                if ends and all(end in pairs for end in ends):
                    found = (child, parent)
                    break
            if found is None:
                problems.append(f"{new} isn't joined along a listed join (its key columns "
                                "equal): a join on anything else pairs rows that aren't "
                                "related")  # fmt: skip
            elif found[0] == new:  # more rows: each row of the table it hangs off, repeated
                if found[1] != grain:
                    problems.append(f"{new} joins more rows to {found[1]}, whose rows the "
                                    "joins already repeat: that pairs rows that aren't "
                                    "related")  # fmt: skip
                grain = new
            left = left or join.side == "LEFT"
        read.append(new)
    return problems, grain, left
