import { useCallback, useEffect, useRef } from 'react';

const INTERACTIVE_SELECTOR = [
  'button',
  'a',
  'input',
  'textarea',
  'select',
  '[role="button"]',
  '[contenteditable="true"]',
  '.ant-btn',
  '.ant-checkbox-wrapper',
  '.ant-input',
  '.ant-input-affix-wrapper',
  '.ant-select',
  '.ant-picker',
  '.ant-pagination',
  '.ant-table-thead',
  '.ant-table-selection-column',
].join(', ');

const findHorizontalScrollEl = (wrapper) => {
  if (!wrapper) return null;
  const candidates = [
    wrapper.querySelector('.ant-table-body'),
    wrapper.querySelector('.ant-table-content'),
  ];
  return (
    candidates.find((el) => el && el.scrollWidth > el.clientWidth + 1) || null
  );
};

/**
 * Enables left-mouse-button horizontal drag-to-scroll on Ant Design tables
 * wrapped by `containerRef`. Hold Shift to keep native text-selection drag.
 */
export default function useTableDragScroll(containerRef) {
  const cleanupRef = useRef(null);

  useEffect(() => () => {
    cleanupRef.current?.();
  }, []);

  const onMouseDown = useCallback(
    (e) => {
      if (e.button !== 0 || e.shiftKey) return;
      const target = e.target;
      if (!target || typeof target.closest !== 'function') return;
      if (!target.closest('.ant-table-tbody')) return;
      if (target.closest(INTERACTIVE_SELECTOR)) return;

      const wrapper = containerRef?.current;
      if (!wrapper) return;
      const scrollEl = findHorizontalScrollEl(wrapper);
      if (!scrollEl) return;

      const startX = e.clientX;
      const startScrollLeft = scrollEl.scrollLeft;
      let dragging = false;

      const cleanup = () => {
        window.removeEventListener('mousemove', onMouseMove);
        window.removeEventListener('mouseup', onMouseUp);
        wrapper.classList.remove('rms-drag-scrolling');
        document.body.style.cursor = '';
        cleanupRef.current = null;
      };

      const onMouseMove = (moveEvent) => {
        const dx = moveEvent.clientX - startX;
        if (!dragging) {
          if (Math.abs(dx) < 5) return;
          dragging = true;
          wrapper.classList.add('rms-drag-scrolling');
          document.body.style.cursor = 'grabbing';
          try {
            window.getSelection?.()?.removeAllRanges?.();
          } catch {
            // ignore selection clear errors
          }
        }
        moveEvent.preventDefault();
        scrollEl.scrollLeft = startScrollLeft - dx;
      };

      const onMouseUp = () => {
        const didDrag = dragging;
        cleanup();
        if (didDrag) {
          const suppressClick = (clickEv) => {
            clickEv.preventDefault();
            clickEv.stopPropagation();
          };
          window.addEventListener('click', suppressClick, true);
          window.setTimeout(() => {
            window.removeEventListener('click', suppressClick, true);
          }, 0);
        }
      };

      cleanupRef.current?.();
      cleanupRef.current = cleanup;
      window.addEventListener('mousemove', onMouseMove);
      window.addEventListener('mouseup', onMouseUp);
    },
    [containerRef]
  );

  return onMouseDown;
}
