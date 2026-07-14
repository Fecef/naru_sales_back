"""Chat-oriented rendering of text-to-SQL results.

Telegram messages are capped at 4096 chars; we keep a margin and cap
tables at MAX_ROWS with an explicit truncation note. PII rules are
enforced upstream (masked CPF, first names only) — this module must
never re-expand or enrich values, only lay them out.
"""

from html import escape

MAX_ROWS = 15
MAX_CHARS = 3900

TRUNCATION_NOTE = "\n\nMostrando {shown} de {total} linhas — veja o resultado completo no painel."


def _cell(value) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:,.2f}"
    return str(value)


def format_result(result: dict) -> str:
    """Renders an `ai.text2sql.ask` result dict as Telegram HTML."""
    columns: list[str] = result.get("columns", [])
    rows: list[list] = result.get("rows", [])

    if not rows:
        return "Não encontrei resultados para essa pergunta. Tente reformular."

    if len(rows) == 1 and len(columns) == 1:
        return f"{escape(str(columns[0]))}: <b>{escape(_cell(rows[0][0]))}</b>"

    shown = [[_cell(v) for v in row] for row in rows[:MAX_ROWS]]
    header = [str(c) for c in columns]
    widths = [
        max(len(header[i]), *(len(row[i]) for row in shown)) for i in range(len(header))
    ]

    def line(cells: list[str]) -> str:
        return "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(cells)).rstrip()

    table_lines = [line(header), line(["-" * w for w in widths])]
    table_lines += [line(row) for row in shown]
    table = "<pre>" + escape("\n".join(table_lines)) + "</pre>"

    while len(table) > MAX_CHARS and len(shown) > 1:
        shown.pop()
        table_lines = table_lines[: 2 + len(shown)]
        table = "<pre>" + escape("\n".join(table_lines)) + "</pre>"

    if len(shown) < len(rows):
        table += TRUNCATION_NOTE.format(shown=len(shown), total=len(rows))
    return table
