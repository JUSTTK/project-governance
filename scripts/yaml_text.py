"""Shared lexical helpers for the supported YAML subset."""


def uncomment(line: str, *, hide_quotes: bool = False) -> str:
    """仅去掉引号外的行尾注释。检查失败吞没时另外屏蔽引号内的示例文本。"""
    quote = ""
    result: list[str] = []
    escaped = False
    for i, char in enumerate(line):
        if escaped:
            escaped = False
        elif char == "\\" and quote != "'":
            escaped = True
        elif quote:
            if char == quote:
                quote = ""
        elif char == "#" and (not i or line[i - 1].isspace()):
            break
        elif char in "\"'":
            quote = char
        result.append(" " if hide_quotes and quote else char)
    return "".join(result).strip()
