import { useEffect, useRef } from 'react';

/** Render a documentation diagram in the active colour theme. */
export default function Mermaid({ code }: { code: string }) {
  const diagram = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const container = diagram.current;
    if (!container) return;

    const root = document.documentElement;
    let theme: 'dark' | 'default' | undefined;
    let pending = Promise.resolve();
    let disposed = false;

    const update = () => {
      const nextTheme = root.classList.contains('dark') ? 'dark' : 'default';
      if (theme === nextTheme) return;
      theme = nextTheme;

      pending = pending.then(async () => {
        if (disposed || theme !== nextTheme) return;
        const source = document.createElement('pre');
        source.textContent = code;
        try {
          const { default: mermaid } = await import('mermaid');
          if (disposed || theme !== nextTheme) return;
          container.replaceChildren(source);
          mermaid.initialize({ securityLevel: 'strict', startOnLoad: false, theme: nextTheme });
          await mermaid.run({ nodes: [source] });
        } catch {
          if (!disposed && theme === nextTheme) {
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
