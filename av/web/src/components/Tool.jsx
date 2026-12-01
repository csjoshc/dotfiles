// The one header tool: a line icon and a visible label on a button, with a tooltip that says what a
// press does. Every tool of the header is this component, so the toolbar reads as one row.
import { Tooltip } from "@base-ui/react/tooltip";
import "./Tool.css";

/**
 * @param {object} props
 * @param {string} props.id the button's element id
 * @param {string} props.icon the path of a line drawing on a 16 by 16 grid, drawn in the text's colour
 * @param {string} props.label the tool's name, always shown
 * @param {string} props.tip what a press does, or why the tool takes none
 * @param {number} [props.count] a number shown after the label, marked while it is above 0
 * @param {number} [props.urgent] how many of `count` need the owner now: while some do, that number
 *   is shown and marked; while none does, `count` is shown unmarked. Without it `count` is marked.
 * @param {boolean} [props.disabled] the tool takes no press; it still takes focus and shows its tip
 * @param {() => void} [props.onPress]
 */
export function Tool({ id, icon, label, tip, count, urgent, disabled = false, onPress }) {
  const quiet = urgent === 0;
  return (
    <Tooltip.Root>
      <Tooltip.Trigger
        id={id}
        className="tool"
        // Not the disabled attribute: a disabled button takes no pointer and no focus, and the tip
        // is where the tool says why it is off.
        aria-disabled={disabled || undefined}
        aria-description={tip}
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
      </Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Positioner className="tool-tip-place" sideOffset={6}>
          <Tooltip.Popup className="tool-tip">{tip}</Tooltip.Popup>
        </Tooltip.Positioner>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}
