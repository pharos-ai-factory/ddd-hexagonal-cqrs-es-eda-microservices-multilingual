import { useEffect, useRef } from 'react';

let nextRenderId = 0;
// Mermaid keeps its configuration in a shared renderer.
let pendingRender = Promise.resolve();

/** Render a documentation diagram in the active colour theme. */
export default function Mermaid({ code }: { code: string }) {
  const diagram = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const container = diagram.current;
    if (!container) return;

    const root = document.documentElement;
    const currentTheme = () => (root.classList.contains('dark') ? 'dark' : 'default');
    let theme: ReturnType<typeof currentTheme> | undefined;
    let disposed = false;

    const update = () => {
      const nextTheme = currentTheme();
      if (theme === nextTheme) return;
      theme = nextTheme;

      const isCurrent = () => !disposed && currentTheme() === nextTheme;
      pendingRender = pendingRender.then(async () => {
        if (!isCurrent()) return;
        try {
          const { default: mermaid } = await import('mermaid');
          if (!isCurrent()) return;
          mermaid.initialize({
            securityLevel: 'strict',
            startOnLoad: false,
            suppressErrorRendering: true,
            theme: nextTheme,
          });
          const renderId = `mermaid-diagram-${++nextRenderId}`;
          const { svg, bindFunctions } = await mermaid.render(renderId, code);
          if (!isCurrent()) return;
          const rendered = new DOMParser().parseFromString(svg, 'text/html').body.firstElementChild;
          if (rendered?.localName !== 'svg' || rendered.namespaceURI !== 'http://www.w3.org/2000/svg') {
            throw new Error('Mermaid did not produce an SVG diagram');
          }
          container.replaceChildren(rendered);
          bindFunctions?.(container);
        } catch {
          if (isCurrent() && !container.firstElementChild) {
            const source = document.createElement('pre');
            source.textContent = code;
            container.replaceChildren(source);
          }
        }
      });
    };

    const observer = new MutationObserver(update);
    observer.observe(root, { attributes: true, attributeFilter: ['class'] });
    update();

    return () => {
      disposed = true;
      observer.disconnect();
    };
  }, [code]);

  return (
    <>
      <div ref={diagram} data-mermaid-diagram />
      <noscript>
        <pre>{code}</pre>
      </noscript>
    </>
  );
}
