// 2brn window list: GNOME on Wayland gives apps no way to see which windows are on
// screen, so 2brn ships this extension. It adds one read-only D-Bus method on GNOME
// Shell's own session-bus connection (bus name org.gnome.Shell):
//
//   io.github.sasidharangs.TwoBrn.Windows.List() -> s
//   at /io/github/sasidharangs/TwoBrn
//
// which returns the visible windows as JSON (see windows.js). The 2brn daemon calls it
// before every capture, and captures nothing while it doesn't answer.
import Gio from 'gi://Gio';
import Shell from 'gi://Shell';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

import {visibleWindows} from './windows.js';

const OBJECT_PATH = '/io/github/sasidharangs/TwoBrn';
const INTERFACE = `
<node>
  <interface name="io.github.sasidharangs.TwoBrn.Windows">
    <method name="List">
      <arg type="s" direction="out" name="windows"/>
    </method>
  </interface>
</node>`;

export default class TwoBrnWindowList extends Extension {
    enable() {
        const tracker = Shell.WindowTracker.get_default();
        this._service = Gio.DBusExportedObject.wrapJSObject(INTERFACE, {
            List: () => JSON.stringify(visibleWindows(
                global.get_window_actors().map(actor => actor.meta_window),
                global.workspace_manager.get_active_workspace(),
                global.display.focus_window,
                window => tracker.get_window_app(window)?.get_name() ?? '',
            )),
        });
        this._service.export(Gio.DBus.session, OBJECT_PATH);
    }

    disable() {
        this._service.unexport();
        this._service = null;
    }
}
