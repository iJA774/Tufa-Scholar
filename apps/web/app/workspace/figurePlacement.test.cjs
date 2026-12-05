const assert = require("node:assert/strict");
const { test } = require("node:test");
const { figurePlugin } = require(process.argv[2]);

const node = (type, line) => ({ type, position: { start: { line } } });
const marker = index => ({ type: "visualization", data: { hName: "div", hProperties: { dataFigureIndex: String(index) } } });

test("places repeated headings by source line and unmatched figures before references", () => {
  const markdown = "# Report\n## Same\ntext\n## Same\n```\n## Fake\n```\n## 参考文献\n- ref";
  const root = { type: "root", children: [node("heading", 1), node("heading", 2), node("paragraph", 3), node("heading", 4), node("code", 5), node("heading", 8), node("list", 9)] };
  figurePlugin([{section_line: 4}, {section_line: 2}, {section_line: 6}, {}], markdown, markdown)()(root);
  assert.deepEqual(root.children, [node("heading", 1), node("heading", 2), marker(1), node("paragraph", 3), node("heading", 4), marker(0), node("code", 5), marker(2), marker(3), node("heading", 8), node("list", 9)]);
});

test("matches original line when a legacy preface is hidden and appends unanchored figures", () => {
  const markdown = "# Report\n## Section\ntext";
  const source = "> legacy\n\n" + markdown;
  const root = {type: "root", children: [node("heading", 1), node("heading", 2), node("paragraph", 3)]};
  figurePlugin([{section_line: 4}, {}], markdown, source)()(root);
  assert.deepEqual(root.children, [node("heading", 1), node("heading", 2), marker(0), node("paragraph", 3), marker(1)]);
});
