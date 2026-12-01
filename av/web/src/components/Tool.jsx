// The board's shared tooltip wrapper (`Tip`) and header tool (`Tool`): every tooltip goes through
// `Tip` so spacing, collision padding, and `aria-description` stay uniform, and every header button
// or switch is a `Tool`.
import { Tooltip } from "@base-ui/react/tooltip";
import "./Tool.css";

export const TipProvider = Tooltip.Provider;

/**
 * Shared tooltip wrapper: owns Tooltip.Root, Trigger (carrying `aria-description` whenever `tip`
 * is set), Portal, Positioner (`sideOffset={6}`, `collisionPadding={8}`), and Popup.
 * @param {object} props
 * @param {string} [props.tip] tooltip text; when empty, no portal is rendered
 * @param {import("react").ReactElement} [props.render] custom trigger element
 * @param {"top" | "bottom" | "left" | "right"} [props.side]
 * @param {"start" | "center" | "end"} [props.align]
 * @param {number | (() => number)} [props.alignOffset]
 * @param {unknown} [props.anchor]
 * @param {boolean} [props.open]
 * @param {(open: boolean, details: unknown) => void} [props.onOpenChange]
 * @param {boolean} [props.disableHoverablePopup]
 * @param {string} [props.positionerClassName]
 * @param {string} [props.popupClassName]
 * @param {string} [props.popupId]
 * @param {import("react").Ref<unknown>} [props.triggerRef]
 * @param {import("react").ReactNode} [props.children]
 */
export function Tip({
  tip,
  render,
  side,
  align,
  alignOffset,
  anchor,
  open,
  onOpenChange,
  disableHoverablePopup,
  positionerClassName,
  popupClassName = "tool-tip",
  popupId,
  triggerRef,
  children,
  ...triggerProps
}) {
  return (
    <Tooltip.Root open={open} onOpenChange={onOpenChange} disableHoverablePopup={disableHoverablePopup}>
      <Tooltip.Trigger
        ref={triggerRef}
        render={render}
        aria-description={tip || undefined}
        {...triggerProps}
      >
        {children}
      </Tooltip.Trigger>
      {tip ? (
        <Tooltip.Portal>
          <Tooltip.Positioner
            className={positionerClassName}
            anchor={anchor}
            side={side}
            align={align}
            alignOffset={alignOffset}
            sideOffset={6}
            collisionPadding={8}
          >
            <Tooltip.Popup className={popupClassName} id={popupId}>
              {tip}
            </Tooltip.Popup>
          </Tooltip.Positioner>
        </Tooltip.Portal>
      ) : null}
    </Tooltip.Root>
  );
}

/**
 * @param {object} props
 * @param {string} props.id the button's element id
 * @param {string} props.icon the path of a line drawing on a 16 by 16 grid, drawn in the text's colour
 * @param {string} props.label the tool's name, always shown
 * @param {string} props.tip what a press does, or why the tool takes none
 * @param {number} [props.count] a number shown after the label, marked while it is above 0
 * @param {number} [props.urgent] how many of `count` need the owner now: while some do, that number
 *   is shown and marked; while none does, `count` is shown unmarked. Without it `count` is marked.
 * @param {boolean} [props.pressed] sets `aria-pressed` for toggle/switch tools
 * @param {boolean} [props.expanded] sets `aria-expanded` for disclosure/popover tools
 * @param {boolean} [props.disabled] the tool takes no press; it still takes focus and shows its tip
 * @param {() => void} [props.onPress]
 */
export function Tool({ id, icon, label, tip, count, urgent, pressed, expanded, disabled = false, onPress }) {
  const quiet = urgent === 0;
  return (
    <Tip
      tip={tip}
      positionerClassName="tool-tip-place"
      id={id}
      className="tool"
      aria-pressed={pressed}
      aria-expanded={expanded}
      // Not the disabled attribute: a disabled button takes no pointer and no focus, and the tip
      // is where the tool says why it is off.
      aria-disabled={disabled || undefined}
      data-count={count}
      data-urgent={urgent}
      onClick={disabled ? undefined : onPress}
    >
      <svg className="tool-icon" viewBox="0 0 16 16" aria-hidden="true">
        <path d={icon} />
      </svg>
      <span>{label}</span>
      {count != null && (
        <span className="tool-count" data-quiet={quiet || undefined}>
          {urgent || count}
        </span>
      )}
    </Tip>
  );
}
