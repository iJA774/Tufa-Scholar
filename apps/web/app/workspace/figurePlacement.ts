type Node = { type: string; children?: Node[]; data?: object; position?: {start: {line?: number}} };

// Insert only at parsed top-level ATX headings. The stored line refers to the
// published Markdown, which may include a legacy preface hidden by displayReport.
export function figurePlugin(figures: {section_line?: number | null}[], markdown: string, source: string) {
  const displayed = markdown.split(/\r?\n/);
  const original = source.split(/\r?\n/);
  let cursor = 0;
  const sourceLines = displayed.map(line => {
    while (cursor < original.length && original[cursor] !== line) cursor++;
    return cursor < original.length ? ++cursor : -1;
  });
  return () => (root: Node) => {
    const pending = new Set(figures.map((_, i) => i));
    const result: Node[] = [];
    const marker = (i: number): Node => ({ type: "visualization", data: { hName: "div", hProperties: { dataFigureIndex: String(i) } } });
    for (const child of root.children || []) {
      const line = child.position?.start.line;
      const text = line ? displayed[line - 1] : "";
      const isReference = child.type === "heading" && /^## 参考文献[ \t]*$/.test(text);
      if (isReference) {
        for (const i of pending) result.push(marker(i));
        pending.clear();
      }
      result.push(child);
      if (child.type !== "heading" || !line || !/^ {0,3}#{1,6}(?:[ \t]+|$)/.test(text) || isReference) continue;
      for (const i of pending) if (figures[i].section_line === sourceLines[line - 1]) {
        result.push(marker(i));
        pending.delete(i);
      }
    }
    for (const i of pending) result.push(marker(i));
    root.children = result;
  };
}
