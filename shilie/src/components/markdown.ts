import { computed, defineComponent, h, type VNodeChild } from "vue";

type InlineNode =
  | { type: "text"; text: string }
  | { type: "strong"; children: InlineNode[] }
  | { type: "em"; children: InlineNode[] }
  | { type: "code"; text: string }
  | { type: "link"; href: string; children: InlineNode[] };

function safeLink(raw: string): string | null {
  const href = raw.trim();
  return /^(?:https?:\/\/|mailto:)/i.test(href) ? href : null;
}

/**
 * 解析常用 Markdown 行内语法，直接生成 Vue 节点，不经过 v-html。
 * 原始 HTML 始终按文本显示；链接只允许 http(s) 与 mailto。
 */
function parseInline(source: string): InlineNode[] {
  const nodes: InlineNode[] = [];
  let buffer = "";
  let index = 0;
  const flush = () => {
    if (buffer) nodes.push({ type: "text", text: buffer });
    buffer = "";
  };

  while (index < source.length) {
    const char = source[index];
    if (char === "\\" && index + 1 < source.length && /[\\`*_{}\[\]()#+\-.!|>]/.test(source[index + 1])) {
      buffer += source[index + 1];
      index += 2;
      continue;
    }
    if (char === "`") {
      let width = 1;
      while (source[index + width] === "`") width += 1;
      const fence = "`".repeat(width);
      const close = source.indexOf(fence, index + width);
      if (close > index + width) {
        flush();
        let code = source.slice(index + width, close);
        if (code.startsWith(" ") && code.endsWith(" ") && code.trim()) code = code.slice(1, -1);
        nodes.push({ type: "code", text: code });
        index = close + width;
        continue;
      }
    }
    if ((source.startsWith("**", index) || source.startsWith("__", index)) && source[index + 2] !== " ") {
      const marker = source.slice(index, index + 2);
      const close = source.indexOf(marker, index + 2);
      if (close > index + 2 && !/\s/.test(source[close - 1])) {
        flush();
        nodes.push({ type: "strong", children: parseInline(source.slice(index + 2, close)) });
        index = close + 2;
        continue;
      }
    }
    if (char === "*" && source[index + 1] !== "*" && source[index + 1] !== " " && source[index - 1] !== "*") {
      const close = source.indexOf("*", index + 1);
      if (close > index + 1 && source[close - 1] !== " " && source[close + 1] !== "*") {
        flush();
        nodes.push({ type: "em", children: parseInline(source.slice(index + 1, close)) });
        index = close + 1;
        continue;
      }
    }
    if (char === "[") {
      const match = /^\[([^\]\n]+)\]\(([^)\s]+)\)/.exec(source.slice(index));
      const href = match ? safeLink(match[2]) : null;
      if (match && href) {
        flush();
        nodes.push({ type: "link", href, children: parseInline(match[1]) });
        index += match[0].length;
        continue;
      }
    }
    if (char === "<") {
      const match = /^<((?:https?:\/\/|mailto:)[^>\s]+)>/i.exec(source.slice(index));
      if (match) {
        flush();
        nodes.push({ type: "link", href: match[1], children: [{ type: "text", text: match[1] }] });
        index += match[0].length;
        continue;
      }
    }
    buffer += char;
    index += 1;
  }
  flush();
  return nodes;
}

function renderInline(nodes: InlineNode[]): VNodeChild[] {
  return nodes.map((node) => {
    if (node.type === "text") return node.text;
    if (node.type === "strong") return h("strong", renderInline(node.children));
    if (node.type === "em") return h("em", renderInline(node.children));
    if (node.type === "code") return h("code", { class: "md-inline-code" }, node.text);
    return h("a", {
      href: node.href,
      target: node.href.startsWith("mailto:") ? undefined : "_blank",
      rel: node.href.startsWith("mailto:") ? undefined : "noopener noreferrer",
    }, renderInline(node.children));
  });
}

function renderLines(text: string): VNodeChild[] {
  const result: VNodeChild[] = [];
  text.split("\n").forEach((line, index) => {
    if (index) result.push(h("br"));
    result.push(...renderInline(parseInline(line)));
  });
  return result;
}

const BLOCK_START = /^(?:#{1,6}\s+|```|\s*(?:[-*+]|\d+[.)])\s+|\s*>|\s*(?:---+|\*\*\*+|___+)\s*$)/;

function parseBlocks(source: string): VNodeChild[] {
  const lines = source.replace(/\r\n?/g, "\n").split("\n");
  const blocks: VNodeChild[] = [];
  let index = 0;

  while (index < lines.length) {
    const line = lines[index];
    if (!line.trim()) {
      index += 1;
      continue;
    }
    if (/^\s*```/.test(line)) {
      const code: string[] = [];
      index += 1;
      while (index < lines.length && !/^\s*```\s*$/.test(lines[index])) {
        code.push(lines[index]);
        index += 1;
      }
      if (index < lines.length) index += 1;
      blocks.push(h("pre", { class: "md-code" }, [h("code", code.join("\n"))]));
      continue;
    }
    const heading = /^(#{1,6})\s+(.+?)\s*#*\s*$/.exec(line);
    if (heading) {
      const level = Math.min(6, Math.max(3, heading[1].length + 2));
      blocks.push(h(`h${level}`, { class: "md-heading md-h" + heading[1].length }, renderInline(parseInline(heading[2]))));
      index += 1;
      continue;
    }
    if (/^\s*(?:---+|\*\*\*+|___+)\s*$/.test(line)) {
      blocks.push(h("hr", { class: "md-hr" }));
      index += 1;
      continue;
    }
    if (/^\s*>/.test(line)) {
      const quote: string[] = [];
      while (index < lines.length && /^\s*>/.test(lines[index])) {
        quote.push(lines[index].replace(/^\s*>\s?/, ""));
        index += 1;
      }
      blocks.push(h("blockquote", parseBlocks(quote.join("\n"))));
      continue;
    }
    const listItem = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/.exec(line);
    if (listItem) {
      const ordered = /\d/.test(listItem[2]);
      const items: VNodeChild[] = [];
      while (index < lines.length) {
        const match = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/.exec(lines[index]);
        if (!match || /\d/.test(match[2]) !== ordered) break;
        let text = match[3];
        index += 1;
        while (index < lines.length && lines[index].trim() && !BLOCK_START.test(lines[index])) {
          text += "\n" + lines[index].trim();
          index += 1;
        }
        items.push(h("li", renderLines(text)));
      }
      blocks.push(h(ordered ? "ol" : "ul", { class: "md-list" }, items));
      continue;
    }
    const paragraph = [line];
    index += 1;
    while (index < lines.length && lines[index].trim() && !BLOCK_START.test(lines[index])) {
      paragraph.push(lines[index]);
      index += 1;
    }
    blocks.push(h("p", renderLines(paragraph.join("\n"))));
  }
  return blocks;
}

/**
 * 阅读态 Markdown：支持标题、粗体、斜体、行内代码、围栏代码、列表、引用、分隔线与安全链接。
 * 全部输出为 VNode 文本/元素，不把用户或模型内容拼进 innerHTML。
 */
export default defineComponent({
  name: "MarkdownText",
  props: {
    text: { type: String, default: "" },
    compact: { type: Boolean, default: false },
  },
  setup(props) {
    const body = computed(() => parseBlocks(props.text || ""));
    return () => h("div", { class: ["md-text", { "is-compact": props.compact }] }, body.value);
  },
});
