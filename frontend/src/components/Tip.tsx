import type { ReactElement, ReactNode } from 'react';

export type TipSide = 'top' | 'bottom' | 'left' | 'right';

/**
 * A small accessible tooltip: the text is always in the DOM (role="tooltip")
 * and shown on hover or keyboard focus via CSS. The wrapper adds no layout
 * of its own beyond inline-flex, so it can wrap a button or a label.
 */
export function Tip({
  text,
  children,
  side = 'top',
}: {
  text: string;
  children: ReactNode;
  side?: TipSide;
}): ReactElement {
  return (
    <span className={`jv-tip jv-tip-${side}`} data-tip={text}>
      {children}
      <span className="jv-tip-bubble" role="tooltip">
        {text}
      </span>
    </span>
  );
}

export default Tip;
