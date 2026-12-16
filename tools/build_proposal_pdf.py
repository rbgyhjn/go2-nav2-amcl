#!/usr/bin/env python3
"""Render the technical proposal Markdown into print-ready HTML for Chromium PDF export."""

from __future__ import annotations

import argparse
import html
import re
from pathlib import Path


def render_inline(text: str) -> str:
    code_tokens: list[str] = []

    def protect_code(match: re.Match[str]) -> str:
        token = f"\x00CODE{len(code_tokens)}\x00"
        code_tokens.append(f"<code>{html.escape(match.group(1))}</code>")
        return token

    protected = re.sub(r"`([^`]+)`", protect_code, text)
    protected = html.escape(protected, quote=False)
    protected = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", protected)
    for index, value in enumerate(code_tokens):
        protected = protected.replace(html.escape(f"\x00CODE{index}\x00"), value)
        protected = protected.replace(f"\x00CODE{index}\x00", value)
    return protected


def table_cells(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def is_separator(line: str) -> bool:
    cells = table_cells(line)
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells)


def markdown_to_html(source: str) -> tuple[str, list[str]]:
    lines = source.splitlines()
    all_h2 = [line.strip()[3:].strip() for line in lines if line.strip().startswith("## ")]
    output: list[str] = []
    headings: list[str] = []
    seen_heading = False
    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if not stripped:
            index += 1
            continue
        if stripped.startswith("# "):
            index += 1
            continue
        if stripped.startswith("## "):
            title = stripped[3:].strip()
            headings.append(title)
            seen_heading = True
            class_attr = (
                ' class="final-section"' if title == all_h2[-1] else ""
            )
            output.append(
                f'<h2{class_attr} id="section-{len(headings)}">{render_inline(title)}</h2>'
            )
            index += 1
            continue
        if stripped.startswith("### "):
            title = stripped[4:].strip()
            output.append(f"<h3>{render_inline(title)}</h3>")
            index += 1
            continue
        if stripped.startswith(">"):
            quote: list[str] = []
            while index < len(lines) and lines[index].strip().startswith(">"):
                quote.append(lines[index].strip()[1:].strip())
                index += 1
            if seen_heading:
                output.append(
                    '<div class="note">'
                    + "<br>".join(render_inline(x) for x in quote)
                    + "</div>"
                )
            continue
        if "|" in stripped and index + 1 < len(lines) and is_separator(lines[index + 1]):
            header = table_cells(stripped)
            output.append("<div class=\"table-wrap\"><table><thead><tr>")
            output.extend(f"<th>{render_inline(cell)}</th>" for cell in header)
            output.append("</tr></thead><tbody>")
            index += 2
            while index < len(lines) and "|" in lines[index].strip():
                cells = table_cells(lines[index])
                output.append("<tr>")
                output.extend(f"<td>{render_inline(cell)}</td>" for cell in cells)
                output.append("</tr>")
                index += 1
            output.append("</tbody></table></div>")
            continue
        if re.match(r"^\d+\.\s+", stripped):
            output.append("<ol>")
            while index < len(lines) and re.match(r"^\d+\.\s+", lines[index].strip()):
                item = re.sub(r"^\d+\.\s+", "", lines[index].strip())
                output.append(f"<li>{render_inline(item)}</li>")
                index += 1
            output.append("</ol>")
            continue
        if stripped.startswith("- "):
            output.append("<ul>")
            while index < len(lines) and lines[index].strip().startswith("- "):
                item = lines[index].strip()[2:]
                output.append(f"<li>{render_inline(item)}</li>")
                index += 1
            output.append("</ul>")
            continue
        paragraph: list[str] = []
        while (
            index < len(lines)
            and lines[index].strip()
            and not lines[index].strip().startswith(("#", ">", "- "))
            and not re.match(r"^\d+\.\s+", lines[index].strip())
            and not (
                "|" in lines[index].strip()
                and index + 1 < len(lines)
                and is_separator(lines[index + 1])
            )
        ):
            paragraph.append(lines[index].strip())
            index += 1
        output.append(f"<p>{render_inline(' '.join(paragraph))}</p>")
    return "\n".join(output), headings


HTML_TEMPLATE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>面向 Go2 导航载荷的边缘 AIOS 资源管控层技术方案书</title>
<style>
  :root {{
    --ink: #18201d;
    --muted: #52605a;
    --green: #145c47;
    --green-soft: #e8f0eb;
    --coral: #c85a32;
    --line: #cdd8d2;
    --paper: #fbfcfa;
  }}
  @page {{
    size: A4;
    margin: 18mm 17mm 18mm 17mm;
    @bottom-left {{
      content: "2026 操作系统设计赛 · 功能挑战赛道 · proj4";
      color: #6a756f;
      font-size: 8pt;
    }}
    @bottom-right {{
      content: counter(page);
      color: #145c47;
      font-size: 9pt;
      font-weight: 700;
    }}
  }}
  * {{
    box-sizing: border-box;
  }}
  html {{
    background: var(--paper);
  }}
  body {{
    margin: 0;
    color: var(--ink);
    background: var(--paper);
    font-family: "Microsoft YaHei", "Noto Sans CJK SC", "Source Han Sans SC", sans-serif;
    font-size: 10.2pt;
    line-height: 1.65;
    -webkit-print-color-adjust: exact;
    print-color-adjust: exact;
  }}
  .cover {{
    min-height: 257mm;
    page-break-after: always;
    display: flex;
    flex-direction: column;
    position: relative;
    overflow: hidden;
    border-top: 10mm solid var(--green);
    padding: 24mm 12mm 16mm;
  }}
  .cover::after {{
    content: "";
    position: absolute;
    right: -35mm;
    bottom: -40mm;
    width: 125mm;
    height: 125mm;
    border: 15mm solid var(--green-soft);
    border-radius: 50%;
    z-index: 0;
  }}
  .cover > * {{
    position: relative;
    z-index: 1;
  }}
  .kicker {{
    color: var(--coral);
    font-size: 10pt;
    font-weight: 700;
    letter-spacing: 0.04em;
  }}
  h1 {{
    margin: 25mm 0 8mm;
    max-width: 155mm;
    font-size: 29pt;
    line-height: 1.25;
    letter-spacing: 0;
  }}
  .subtitle {{
    color: var(--muted);
    font-size: 14pt;
    line-height: 1.45;
  }}
  .cover-rule {{
    width: 48mm;
    height: 2.2mm;
    margin: 12mm 0;
    background: var(--coral);
  }}
  .cover-meta {{
    display: grid;
    grid-template-columns: 35mm 1fr;
    gap: 2.5mm 5mm;
    margin-top: 5mm;
    max-width: 145mm;
    color: #34413c;
    font-size: 10pt;
  }}
  .cover-meta dt {{
    color: var(--green);
    font-weight: 700;
  }}
  .cover-meta dd {{
    margin: 0;
  }}
  .truth-box {{
    margin-top: auto;
    padding: 6mm 7mm;
    border-left: 2.5mm solid var(--coral);
    background: #f7eee9;
    color: #432c22;
    font-size: 9.5pt;
    line-height: 1.6;
  }}
  .toc {{
    page-break-after: always;
  }}
  .toc h2 {{
    margin-top: 0;
    break-before: auto;
  }}
  .toc-list {{
    display: grid;
    grid-template-columns: 15mm 1fr;
    gap: 4mm 3mm;
    margin-top: 10mm;
    font-size: 12pt;
  }}
  .toc-num {{
    color: var(--coral);
    font-weight: 700;
  }}
  .toc-item {{
    color: var(--ink);
  }}
  main {{
    padding: 0;
  }}
  h2 {{
    break-before: page;
    margin: 0 0 6mm;
    padding: 3mm 0 2.5mm;
    border-bottom: 1.2mm solid var(--green);
    color: var(--green);
    font-size: 18pt;
    line-height: 1.3;
  }}
  h2.final-section {{
    break-before: auto;
    margin-top: 10mm;
  }}
  h3 {{
    margin: 7mm 0 2.5mm;
    color: #223b32;
    font-size: 12.5pt;
    break-after: avoid;
  }}
  p {{
    margin: 0 0 4mm;
    text-align: left;
    orphans: 3;
    widows: 3;
  }}
  ul, ol {{
    margin: 2mm 0 4mm 6mm;
    padding-left: 5mm;
  }}
  li {{
    margin: 1.2mm 0;
  }}
  code {{
    padding: 0.4mm 1.2mm;
    border-radius: 1.2mm;
    background: var(--green-soft);
    color: #0c4938;
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 0.91em;
    word-break: break-word;
  }}
  .note {{
    margin: 0 0 5mm;
    padding: 3.5mm 4.5mm;
    border-left: 1.4mm solid var(--coral);
    background: #f7eee9;
    color: #432c22;
    font-size: 9.2pt;
    line-height: 1.55;
  }}
  .table-wrap {{
    margin: 3mm 0 5mm;
    overflow: hidden;
    break-inside: avoid;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    table-layout: fixed;
    font-size: 8.4pt;
    line-height: 1.45;
  }}
  thead {{
    display: table-header-group;
  }}
  th {{
    padding: 2.2mm 2mm;
    background: var(--green);
    color: white;
    text-align: left;
    vertical-align: top;
    word-break: break-word;
  }}
  td {{
    padding: 2.1mm 2mm;
    border-bottom: 0.25mm solid var(--line);
    vertical-align: top;
    word-break: break-word;
  }}
  tbody tr:nth-child(even) {{
    background: #f1f5f2;
  }}
  strong {{
    color: #173a2e;
  }}
  a {{
    color: var(--green);
  }}
</style>
</head>
<body>
  <section class="cover">
    <div class="kicker">2026 全国大学生计算机系统能力大赛 · 功能挑战赛道</div>
    <h1>面向 Go2 导航载荷的<br>边缘 AIOS 资源管控层</h1>
    <div class="subtitle">技术方案书<br>待实测审阅稿 v0.1</div>
    <div class="cover-rule"></div>
    <dl class="cover-meta">
      <dt>申报方向</dt><dd>麒麟软件 proj4：面向边缘智能的 AIOS 设计与优化</dd>
      <dt>目标平台</dt><dd>Unitree Go2 EDU · Ubuntu 22.04 · ROS 2 Humble</dd>
      <dt>项目基线</dt><dd><code>rbgyhjn/go2-nav2-amcl</code> @ <code>8a022d5</code></dd>
      <dt>文档日期</dt><dd>2026-12-16</dd>
    </dl>
    <div class="truth-box">
      <strong>审阅边界：</strong>审计基线只有 1 次提交且无系统层代码；本 fork 已首批合入候选系统层与离线测试，但尚未完成 Go2 真机验证和定量实验。轻量化推理是明确缺口。文中所有“待实测/待填”必须由目标平台原始 CSV 替换，不能作为最终实验结论提交。
    </div>
  </section>

  <section class="toc">
    <h2>目录</h2>
    <div class="toc-list">
      {toc_items}
    </div>
  </section>

  <main>
    {body}
  </main>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    source = args.source.read_text(encoding="utf-8")
    body, headings = markdown_to_html(source)
    if not headings:
        raise SystemExit("No level-2 headings found")
    toc_items = "\n".join(
        f'<div class="toc-num">{index:02d}</div>'
        f'<div class="toc-item"><a href="#section-{index}">{html.escape(title)}</a></div>'
        for index, title in enumerate(headings, start=1)
    )
    rendered = HTML_TEMPLATE.format(body=body, toc_items=toc_items)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(rendered, encoding="utf-8")
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
