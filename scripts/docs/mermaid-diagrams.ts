import { fileURLToPath } from 'node:url';
import type { RspressPlugin } from '@rspress/core';
import type { Root } from 'mdast';
import type { MdxJsxFlowElement } from 'mdast-util-mdx-jsx';
import { visit } from 'unist-util-visit';

/** Render Mermaid fences in HTML while preserving them in the Markdown export. */
export function mermaidDiagrams(): RspressPlugin {
  return {
    name: 'cafe-mermaid-diagrams',
    markdown: {
      globalComponents: [fileURLToPath(new URL('./mermaid.tsx', import.meta.url))],
      remarkPlugins: [remarkMermaid],
    },
  };
}

function remarkMermaid() {
  return (tree: Root) => {
    visit(tree, 'code', (node, index, parent) => {
      if (node.lang !== 'mermaid' || index === undefined || !parent) return;
      const diagram: MdxJsxFlowElement = {
        type: 'mdxJsxFlowElement',
        name: 'Mermaid',
        attributes: [{ type: 'mdxJsxAttribute', name: 'code', value: node.value }],
        children: [],
      };
      parent.children[index] = diagram;
    });
  };
}
