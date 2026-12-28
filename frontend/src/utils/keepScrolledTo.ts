/** How long a page may still settle after it opened. */
const SETTLE_MS = 3000;

/** What says the reader took over: from then on the page is never moved again. */
const TAKEOVER_EVENTS = ['wheel', 'touchstart', 'pointerdown', 'keydown'] as const;

/**
 * Scroll to `target` and stay there while `container` still changes height (panels
 * above it load on their own), until the reader does something or `SETTLE_MS` passed.
 * Not every browser anchors the scroll by itself. Returns the cleanup.
 */
export function keepScrolledTo(target: Element, container: Element): () => void {
  const align = () => target.scrollIntoView?.({ block: 'start' });
  const observer = new ResizeObserver(align);
  const stop = () => {
    observer.disconnect();
    window.clearTimeout(timer);
    for (const type of TAKEOVER_EVENTS) window.removeEventListener(type, stop, true);
  };
  const timer = window.setTimeout(stop, SETTLE_MS);
  for (const type of TAKEOVER_EVENTS) {
    window.addEventListener(type, stop, { capture: true, passive: true });
  }
  align();
  observer.observe(container);
  return stop;
}
