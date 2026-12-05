// The window list the extension reports. No GNOME imports here, so it can be
// unit-tested (windows.test.ts) with stand-ins for Meta.Window.

/**
 * The windows showing on the active workspace, front to back.
 *
 * Skips minimised windows (and those whose parent is minimised, or hidden by "show
 * desktop") and windows on other workspaces. Everything else is reported, menus and
 * dialogs included: reporting a window that isn't really visible only means a
 * screenshot is skipped, while missing one could mean saving an excluded app.
 *
 * @param {object[]} windows - Meta.Window objects in stacking order, bottom first.
 * @param {object} workspace - The active Meta.Workspace.
 * @param {object | null} focus - The focused Meta.Window.
 * @param {(window: object) => string} appName - The name GNOME shows for the window's app.
 * @returns {object[]} One plain object per window. The frame rect is in global
 *   (stage) coordinates: logical pixels across all monitors.
 */
export function visibleWindows(windows, workspace, focus, appName) {
    return windows
        .filter(w => w.showing_on_its_workspace() && w.located_on_workspace(workspace))
        .reverse()
        .map(w => {
            const rect = w.get_frame_rect();
            return {
                app: appName(w),
                wm_class: w.get_wm_class() ?? '',
                title: w.get_title() ?? '',
                x: rect.x,
                y: rect.y,
                width: rect.width,
                height: rect.height,
                monitor: w.get_monitor(),
                focused: w === focus,
            };
        });
}
