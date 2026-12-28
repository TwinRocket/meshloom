import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { keepScrolledTo } from '../utils/keepScrolledTo';

describe('keepScrolledTo', () => {
  let resize: () => void;
  let connected: boolean;
  const target = document.createElement('h3');
  const scroll = vi.fn();

  beforeEach(() => {
    vi.useFakeTimers();
    connected = false;
    scroll.mockClear();
    target.scrollIntoView = scroll;
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(callback: () => void) {
          resize = () => connected && callback();
        }
        observe() {
          connected = true;
        }
        disconnect() {
          connected = false;
        }
      }
    );
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it('scrolls at once, and again when a panel above grows', () => {
    const stop = keepScrolledTo(target, document.body);
    expect(scroll).toHaveBeenCalledTimes(1);
    resize();
    expect(scroll).toHaveBeenCalledTimes(2);
    stop();
    resize();
    expect(scroll).toHaveBeenCalledTimes(2);
  });

  it.each(['wheel', 'touchstart', 'pointerdown', 'keydown'])(
    'leaves the page alone after a %s',
    (type) => {
      keepScrolledTo(target, document.body);
      window.dispatchEvent(new Event(type));
      resize();
      expect(scroll).toHaveBeenCalledTimes(1);
    }
  );

  it('stops by itself once the page had time to settle', () => {
    keepScrolledTo(target, document.body);
    vi.advanceTimersByTime(3000);
    resize();
    expect(scroll).toHaveBeenCalledTimes(1);
  });
});
