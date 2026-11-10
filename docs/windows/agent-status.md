---
tags: [windows, agent-status, parity]
---
# Windows agent status

Notification routing and click behavior follow [agent status](../agent-status.md).
This page lists only the Windows differences.

## Idle window behavior

In native fallback mode, the 30-minute idle window rule counts PowerShell and cmd panes with no child processes as idle.
Mac counts other process categories.

## Click and select

Click, select and drag behave as on [Mac](../agent-status.md#agent-click-and-select-behavior).
Cmd is the mouse-capture bypass key on Windows too; Shift is not a bypass key on either platform.

*See also: [Windows setup](./setup.md) · [Windows index](../windows.md)*
