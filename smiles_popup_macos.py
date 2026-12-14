"""Native macOS menu bar and popup for the shared SMILES core."""
import argparse
import fcntl
import json
import logging
import os
from pathlib import Path
import subprocess
import time

import AppKit as A
import ApplicationServices as AX
from Foundation import NSData, NSBundle, NSFileManager, NSObject, NSTimer, NSURL
import objc
import Quartz as Q

from macos_hotkey import Hotkey, parse_hotkey
import smiles_core as core

DATA_DIR = Path.home() / "Library" / "Application Support" / "SmilesPopup"
DEFAULTS = {"hotkey": "ctrl+option+s", "show_properties": True, "watch_clipboard": False,
            "image_scale": 1.0}
LOG = logging.getLogger(__name__)
COPY_KEY = 8  # ANSI C
MODIFIER_MASK = (A.NSEventModifierFlagCommand | A.NSEventModifierFlagOption |
                 A.NSEventModifierFlagControl | A.NSEventModifierFlagShift)


def blank_item(data):
    item = A.NSPasteboardItem.alloc().init()
    for kind, value in data:
        if not item.setData_forType_(value, kind):
            raise OSError(f"Could not preserve clipboard format {kind}")
    return item


def snapshot(board):
    items = []
    for original in board.pasteboardItems() or []:
        formats = []
        for kind in original.types():
            value = original.dataForType_(kind)
            if value is None:
                raise OSError(f"Could not read clipboard format {kind}")
            formats.append((kind, value))
        items.append(blank_item(formats))
    return items


class PopupPanel(A.NSPanel):
    def cancelOperation_(self, _sender):
        self.close()


class Controller(NSObject):
    @objc.python_method
    def configure(self, demo):
        self.demo = demo
        self.settings = dict(DEFAULTS)
        self.settings_path = DATA_DIR / "settings.json"
        if self.settings_path.exists():
            try:
                saved = json.loads(self.settings_path.read_text())
                for key, default in DEFAULTS.items():
                    value = saved.get(key, default)
                    if isinstance(value, type(default)) or (
                        key == "image_scale" and type(value) is int
                    ):
                        self.settings[key] = value
            except (OSError, ValueError, AttributeError):
                LOG.exception("Could not load settings")
        self.board = A.NSPasteboard.generalPasteboard()
        self.last_change = self.board.changeCount()
        self.panels = {}
        self.hotkey = None
        self.pending = None
        self.offered_selection_setup = False
        self.access_timer = None
        self.monitors = []
        self.timer = None

    @objc.python_method
    def save(self):
        temporary = self.settings_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.settings, indent=2) + "\n")
        temporary.replace(self.settings_path)

    def applicationDidFinishLaunching_(self, _notification):
        if self.demo is not None:
            self.show(self.demo)
            return
        self.status = A.NSStatusBar.systemStatusBar().statusItemWithLength_(A.NSVariableStatusItemLength)
        self.status.button().setTitle_("⬡")
        self.status.button().setToolTip_("SMILES Popup")
        menu = A.NSMenu.alloc().init()
        self.status.setMenu_(menu)
        menu.setDelegate_(self)
        self.shortcut = self.add_item(menu, "", None)
        self.add_item(menu, "Show Structure from Clipboard", "showClipboard:")
        menu.addItem_(A.NSMenuItem.separatorItem())
        self.properties = self.add_item(menu, "Show Properties", "toggleProperties:")
        self.watch = self.add_item(menu, "Pop Up When a SMILES Is Copied", "toggleWatch:")
        self.access = self.add_item(menu, "Enable Selection Capture…", "enableAccess:")
        self.add_item(menu, "Edit Settings…", "editSettings:")
        if self.can_relaunch():
            self.add_item(menu, "Relaunch SmilesPopup", "relaunch:")
        self.login_service = None
        if NSBundle.mainBundle().bundleIdentifier() == "org.smilespopup.app":
            try:
                from ServiceManagement import SMAppService
                self.login_service = SMAppService.mainAppService()
            except (ImportError, AttributeError):
                LOG.exception("Start at Login is unavailable")
            if self.login_service is not None:
                self.login = self.add_item(menu, "Start at Login", "toggleLogin:")
        menu.addItem_(A.NSMenuItem.separatorItem())
        if NSBundle.mainBundle().bundleIdentifier() == "org.smilespopup.app":
            self.add_item(menu, "Uninstall SmilesPopup…", "uninstall:")
        self.add_item(menu, "Quit SmilesPopup", "quit:", "q")
        self.register_shortcut()
        self.refresh_menu()
        mask = A.NSEventMaskLeftMouseDown | A.NSEventMaskRightMouseDown | A.NSEventMaskOtherMouseDown
        self.monitors = [
            A.NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(mask, self.global_click),
            A.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(mask, self.local_click),
        ]
        self.timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            0.05, self, "tick:", None, True,
        )
    @objc.python_method
    def add_item(self, menu, title, action, key=""):
        item = A.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, action, key)
        item.setTarget_(self)
        menu.addItem_(item)
        return item

    @objc.python_method
    def register_shortcut(self):
        spec = self.settings["hotkey"]
        try:
            key, mods = parse_hotkey(spec)
        except ValueError:
            LOG.warning("Invalid shortcut %r; using default", spec)
            spec = DEFAULTS["hotkey"]
            key, mods = parse_hotkey(spec)
        try:
            self.hotkey = Hotkey(key, mods, self.schedule_capture)
            self.shortcut.setTitle_(f"Shortcut: {spec}")
        except OSError as error:
            LOG.warning("%s", error)
            self.shortcut.setTitle_(f"Shortcut unavailable: {spec}")

    @objc.python_method
    def refresh_menu(self):
        self.properties.setState_(int(self.settings["show_properties"]))
        self.watch.setState_(int(self.settings["watch_clipboard"]))
        self.access.setHidden_(AX.AXIsProcessTrusted())
        if hasattr(self, "login"):
            from ServiceManagement import SMAppServiceStatusEnabled, SMAppServiceStatusRequiresApproval
            status = self.login_service.status()
            self.login.setState_(int(status == SMAppServiceStatusEnabled))
            self.login.setTitle_("Approve Start at Login…" if status == SMAppServiceStatusRequiresApproval
                                 else "Start at Login")

    def toggleProperties_(self, _sender):
        self.toggle("show_properties")

    def toggleWatch_(self, _sender):
        self.last_change = self.board.changeCount()
        self.toggle("watch_clipboard")

    @objc.python_method
    def toggle(self, key):
        self.settings[key] = not self.settings[key]
        self.save()
        self.refresh_menu()

    def toggleLogin_(self, _sender):
        from ServiceManagement import (SMAppService, SMAppServiceStatusEnabled,
                                       SMAppServiceStatusRequiresApproval)
        status = self.login_service.status()
        if status == SMAppServiceStatusRequiresApproval:
            SMAppService.openSystemSettingsLoginItems()
            return
        operation = (self.login_service.unregisterAndReturnError_
                     if status == SMAppServiceStatusEnabled else self.login_service.registerAndReturnError_)
        ok, error = operation(None)
        if not ok:
            self.show_error(str(error), A.NSEvent.mouseLocation())
        self.refresh_menu()

    def editSettings_(self, _sender):
        if not self.settings_path.exists():
            self.save()
        A.NSWorkspace.sharedWorkspace().openFile_(str(self.settings_path))

    def enableAccess_(self, _sender):
        AX.AXIsProcessTrustedWithOptions({AX.kAXTrustedCheckOptionPrompt: True})
        settings_url = NSURL.URLWithString_(
            "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"
        )
        A.NSWorkspace.sharedWorkspace().openURL_(settings_url)
        if self.access_timer is None and not AX.AXIsProcessTrusted():
            self.access_timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                1.0, self, "pollAccess:", None, True,
            )

    def pollAccess_(self, _timer):
        if not AX.AXIsProcessTrusted():
            return
        self.access_timer.invalidate()
        self.access_timer = None
        self.refresh_menu()
        alert = A.NSAlert.alloc().init()
        alert.setMessageText_("Accessibility access enabled")
        alert.setInformativeText_(
            "Select a SMILES and press the shortcut. If it doesn’t respond, "
            "choose Relaunch."
        )
        alert.addButtonWithTitle_("OK")
        if self.can_relaunch():
            alert.addButtonWithTitle_("Relaunch")
        A.NSApp.activateIgnoringOtherApps_(True)
        if alert.runModal() == A.NSAlertSecondButtonReturn:
            self.relaunch_(None)

    @objc.python_method
    def can_relaunch(self):
        return NSBundle.mainBundle().bundleIdentifier() == "org.smilespopup.app"

    def relaunch_(self, _sender):
        # The instance lock is released when this process exits, so wait for that.
        path = str(NSBundle.mainBundle().bundlePath())
        subprocess.Popen(["/bin/sh", "-c", 'sleep 1; exec /usr/bin/open "$0"', path],
                         start_new_session=True)
        self.stop()

    def offerSelectionSetup_(self, _sender):
        alert = A.NSAlert.alloc().init()
        alert.setMessageText_("Enable selection capture?")
        alert.setInformativeText_(
            "Allow SmilesPopup in System Settings → Privacy & Security → Accessibility "
            "to display selected SMILES with the shortcut. If SmilesPopup is missing "
            "from the list, click + and add it from Applications. Then return to your "
            "document and press the shortcut again. If it doesn’t respond, choose "
            "Relaunch SmilesPopup from the menu."
        )
        alert.addButtonWithTitle_("Open Accessibility Settings")
        alert.addButtonWithTitle_("Not Now")
        A.NSApp.activateIgnoringOtherApps_(True)
        if alert.runModal() == A.NSAlertFirstButtonReturn:
            self.enableAccess_(None)

    @objc.python_method
    def clipboard_text(self):
        return self.board.stringForType_(A.NSPasteboardTypeString) or ""

    def showClipboard_(self, _sender):
        self.show(self.clipboard_text(), clipboard=True)

    @objc.python_method
    def schedule_capture(self):
        # Leave the Carbon event callback before making Accessibility requests.
        # macOS can attribute requests made inside the callback to the event sender.
        self.performSelector_withObject_afterDelay_("captureSelection:", None, 0)

    def captureSelection_(self, _sender):
        self.start_capture()

    @objc.python_method
    def start_capture(self):
        if self.pending is not None:
            return
        front = A.NSWorkspace.sharedWorkspace().frontmostApplication()
        point = A.NSEvent.mouseLocation()
        if not AX.AXIsProcessTrusted():
            if not self.offered_selection_setup:
                self.offered_selection_setup = True
                self.performSelector_withObject_afterDelay_("offerSelectionSetup:", None, 0)
            else:
                self.show_error(
                    "Selection capture needs Accessibility access. Choose Enable Selection Capture… "
                    "from the SmilesPopup menu to open System Settings.", point,
                )
            return
        if front is None or front.processIdentifier() == os.getpid():
            LOG.info("capture: frontmost app is %s", "none" if front is None else "SmilesPopup itself")
            self.show_selection_error(point)
            return
        pid = front.processIdentifier()
        LOG.info("capture: started for %s (pid %s)", front.bundleIdentifier(), pid)
        # Copy the selection, as the Windows version does, then restore the clipboard.
        try:
            items = snapshot(self.board)
        except OSError:
            LOG.exception("Could not preserve clipboard")
            items = None
        change = self.board.changeCount()
        pending = {"pid": pid, "point": point, "change": change, "items": items}
        # Edit > Copy is unaffected by the shortcut's modifier keys still being held.
        if self.press_copy_menu(pid):
            LOG.info("capture: pressed Edit > Copy")
            pending.update(stage="copying", method="menu", deadline=time.monotonic() + 1.0)
        else:
            pending.update(stage="keys", deadline=time.monotonic() + 1.5)
        self.pending = pending

    @objc.python_method
    def finish_capture(self, point, text=None):
        self.pending = None
        if text is None:
            LOG.info("capture: copy did not happen; using clipboard")
            self.show(self.clipboard_text(), point, clipboard=True)
        else:
            self.show(text, point)

    @objc.python_method
    def capture_tick(self, now):
        p = self.pending
        change = self.board.changeCount()
        if p["stage"] == "keys":
            if now < p["deadline"] and A.NSEvent.modifierFlags() & MODIFIER_MASK:
                return
            front = A.NSWorkspace.sharedWorkspace().frontmostApplication()
            if front is None or front.processIdentifier() != p["pid"]:
                self.finish_capture(p["point"])
                return
            for down in (True, False):
                event = Q.CGEventCreateKeyboardEvent(None, COPY_KEY, down)
                Q.CGEventSetFlags(event, Q.kCGEventFlagMaskCommand)
                # Post to the session stream like a real keypress; web content
                # processes ignore events addressed to the app's pid.
                Q.CGEventPost(Q.kCGSessionEventTap, event)
            LOG.info("capture: sent Cmd+C")
            p.update(stage="copying", method="keys", deadline=now + 0.8)
        elif change != p["change"]:
            text = self.clipboard_text()
            if change == self.board.changeCount() and p["items"] is not None:
                self.board.clearContents()
                if p["items"] and not self.board.writeObjects_(p["items"]):
                    LOG.error("Could not restore clipboard")
            self.last_change = self.board.changeCount()
            LOG.info("capture: copied via %s", p["method"])
            self.finish_capture(p["point"], text)
        elif now >= p["deadline"]:
            if p["method"] == "menu":
                p.update(stage="keys", deadline=now + 1.5)
            else:
                self.finish_capture(p["point"])

    @objc.python_method
    def press_copy_menu(self, pid):
        # Find the menu item whose shortcut is plain Command+C (locale-independent).
        def attr(element, name):
            error, value = AX.AXUIElementCopyAttributeValue(element, name, None)
            return None if error else value

        def search(element, depth):
            for child in attr(element, AX.kAXChildrenAttribute) or []:
                if attr(child, AX.kAXRoleAttribute) == AX.kAXMenuItemRole:
                    char = attr(child, "AXMenuItemCmdChar")
                    if isinstance(char, str) and char.lower() == "c" and not attr(child, "AXMenuItemCmdModifiers"):
                        return child
                if depth:
                    found = search(child, depth - 1)
                    if found is not None:
                        return found
            return None

        bar = attr(AX.AXUIElementCreateApplication(pid), AX.kAXMenuBarAttribute)
        item = search(bar, 3) if bar is not None else None
        if item is None or attr(item, AX.kAXEnabledAttribute) is False:
            return False
        return AX.AXUIElementPerformAction(item, AX.kAXPressAction) == 0

    @objc.python_method
    def show_selection_error(self, point):
        self.show_error(
            "Couldn’t read the selected text. This app may not expose its selection. "
            "Copy the SMILES and choose Show Structure from Clipboard in the SmilesPopup menu.", point,
        )

    def tick_(self, _timer):
        change = self.board.changeCount()
        if self.pending is not None:
            self.capture_tick(time.monotonic())
        elif change != self.last_change:
            self.last_change = change
            if self.settings["watch_clipboard"]:
                text = self.clipboard_text()
                if core.looks_like_smiles(text):
                    self.show(text)

    def menuWillOpen_(self, _menu):
        self.refresh_menu()

    @objc.python_method
    def show(self, text, point=None, clipboard=False):
        point = A.NSEvent.mouseLocation() if point is None else point
        result = core.find_smiles(text)
        if not result.found:
            error = result.error
            if clipboard and not text.strip():
                error = "Select and copy a SMILES with Command+C, then try again."
            self.show_error(error, point)
            return
        found = result.found
        title = found[0].canonical if len(found) == 1 else f"{len(found)} structures"
        try:
            scale = min(2.0, max(0.5, self.settings["image_scale"]))
            png = core.render_png([entry.mol for entry in found], scale=scale)
            data = NSData.dataWithBytes_length_(png, len(png))
            image = A.NSImage.alloc().initWithData_(data)
        except Exception:
            LOG.exception("Could not render structure")
            self.show_error("Could not draw the structure.", point)
            return
        self.make_panel(title, point, found, image, data)

    @objc.python_method
    def show_error(self, error, point):
        self.make_panel("SMILES Popup", point, error=error)

    @objc.python_method
    def make_panel(self, title, point, found=(), image=None, data=None, error=None):
        self.dismiss_unpinned()
        screens = A.NSScreen.screens()
        screen = next((s for s in screens if A.NSPointInRect(point, s.frame())), A.NSScreen.mainScreen())
        frame = screen.visibleFrame()
        panel = PopupPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            ((0, 0), (400, 200)), A.NSWindowStyleMaskTitled | A.NSWindowStyleMaskClosable |
            A.NSWindowStyleMaskUtilityWindow, A.NSBackingStoreBuffered, False,
        )
        panel.setReleasedWhenClosed_(False)
        panel.setTitle_(title if len(title) <= 60 else title[:57] + "…")
        panel.setFloatingPanel_(True)
        panel.setHidesOnDeactivate_(False)
        panel.setDelegate_(self)

        stack = A.NSStackView.alloc().init()
        stack.setOrientation_(A.NSUserInterfaceLayoutOrientationVertical)
        stack.setSpacing_(8)
        buttons = A.NSStackView.alloc().init()
        pin = A.NSButton.checkboxWithTitle_target_action_("Keep open", self, "pin:")
        buttons.addArrangedSubview_(pin)
        if image is not None:
            width, height = image.size()
            ratio = min(1.0, (frame.size.width - 40) / width, (frame.size.height - 175) / height)
            view = A.NSImageView.imageViewWithImage_(image)
            view.setImageScaling_(A.NSImageScaleProportionallyUpOrDown)
            view.widthAnchor().constraintEqualToConstant_(width * ratio).setActive_(True)
            view.heightAnchor().constraintEqualToConstant_(height * ratio).setActive_(True)
            stack.addArrangedSubview_(view)
            if len(found) == 1 and self.settings["show_properties"]:
                stack.addArrangedSubview_(A.NSTextField.labelWithString_(core.properties_line(found[0].mol)))
            for label, action in (("Copy Image", "copyImage:"), ("Copy SMILES", "copySmiles:")):
                buttons.addArrangedSubview_(A.NSButton.buttonWithTitle_target_action_(label, self, action))
            if len(found) == 1:
                buttons.addArrangedSubview_(
                    A.NSButton.buttonWithTitle_target_action_("Copy Molfile", self, "copyMolfile:")
                )
        else:
            label = A.NSTextField.wrappingLabelWithString_(error or "No SMILES found.")
            label.setPreferredMaxLayoutWidth_(360)
            stack.addArrangedSubview_(label)
        stack.addArrangedSubview_(buttons)
        status = A.NSTextField.labelWithString_(" ")
        stack.addArrangedSubview_(status)
        content = panel.contentView()
        content.addSubview_(stack)
        stack.setTranslatesAutoresizingMaskIntoConstraints_(False)
        A.NSLayoutConstraint.activateConstraints_([
            stack.topAnchor().constraintEqualToAnchor_constant_(content.topAnchor(), 10),
            stack.bottomAnchor().constraintEqualToAnchor_constant_(content.bottomAnchor(), -10),
            stack.leadingAnchor().constraintEqualToAnchor_constant_(content.leadingAnchor(), 12),
            stack.trailingAnchor().constraintEqualToAnchor_constant_(content.trailingAnchor(), -12),
        ])
        width, height = stack.fittingSize()
        panel.setContentSize_((width + 24, height + 20))
        width, height = panel.frame().size
        x = point.x + 16 if point.x + 16 + width <= A.NSMaxX(frame) else point.x - 16 - width
        y = point.y - 16 - height if point.y - 16 - height >= A.NSMinY(frame) else point.y + 16
        panel.setFrameOrigin_((max(A.NSMinX(frame), min(x, A.NSMaxX(frame) - width)),
                               max(A.NSMinY(frame), min(y, A.NSMaxY(frame) - height))))
        self.panels[panel] = (pin, status, found, data)
        A.NSApp.activateIgnoringOtherApps_(True)
        panel.makeKeyAndOrderFront_(None)

    @objc.python_method
    def dismiss_unpinned(self, except_panel=None):
        for panel, (pin, _, _, _) in list(self.panels.items()):
            if panel != except_panel and not pin.state():
                panel.close()

    @objc.python_method
    def global_click(self, _event):
        self.dismiss_unpinned()

    @objc.python_method
    def local_click(self, event):
        self.dismiss_unpinned(event.window())
        return event

    def pin_(self, _sender):
        # The checkbox state is read when deciding whether to close a panel.
        pass

    def windowWillClose_(self, notification):
        self.panels.pop(notification.object(), None)
        if self.demo is not None:
            self.stop()

    @objc.python_method
    def copy(self, sender, kind, value, label):
        _, status, _, _ = self.panels[sender.window()]
        item = A.NSPasteboardItem.alloc().init()
        if kind == A.NSPasteboardTypeString:
            ok = item.setString_forType_(value, kind)
        else:
            ok = item.setData_forType_(value, kind)
        if ok:
            self.board.clearContents()
            ok = self.board.writeObjects_([item])
            self.last_change = self.board.changeCount()
        status.setStringValue_(f"{label} copied" if ok else "Copy failed")

    def copyImage_(self, sender):
        self.copy(sender, A.NSPasteboardTypePNG, self.panels[sender.window()][3], "Image")

    def copySmiles_(self, sender):
        found = self.panels[sender.window()][2]
        self.copy(sender, A.NSPasteboardTypeString, "\n".join(f.canonical for f in found), "SMILES")

    def copyMolfile_(self, sender):
        found = self.panels[sender.window()][2]
        self.copy(sender, A.NSPasteboardTypeString, core.mol_block(found[0].mol), "Molfile")

    def quit_(self, _sender):
        self.stop()

    def uninstall_(self, _sender):
        bundle_url = NSBundle.mainBundle().bundleURL()
        alert = A.NSAlert.alloc().init()
        alert.setMessageText_("Uninstall SmilesPopup?")
        alert.setInformativeText_(
            "SmilesPopup will quit and move this copy to the Trash. "
            "Your settings and Accessibility permission will be kept."
        )
        alert.addButtonWithTitle_("Cancel")
        alert.addButtonWithTitle_("Move to Trash")
        A.NSApp.activateIgnoringOtherApps_(True)
        if alert.runModal() != A.NSAlertSecondButtonReturn:
            return

        error = self.move_to_trash(bundle_url)
        if error is None:
            self.stop()
            return

        alert = A.NSAlert.alloc().init()
        alert.setMessageText_("Couldn’t uninstall SmilesPopup")
        alert.setInformativeText_(str(error.localizedDescription()))
        alert.addButtonWithTitle_("Show in Finder")
        alert.addButtonWithTitle_("Close")
        if alert.runModal() == A.NSAlertFirstButtonReturn:
            A.NSWorkspace.sharedWorkspace().activateFileViewerSelectingURLs_([bundle_url])

    @objc.python_method
    def move_to_trash(self, bundle_url):
        if self.login_service is not None:
            from ServiceManagement import SMAppServiceStatusEnabled, SMAppServiceStatusRequiresApproval

            if self.login_service.status() in (
                SMAppServiceStatusEnabled, SMAppServiceStatusRequiresApproval,
            ):
                ok, error = self.login_service.unregisterAndReturnError_(None)
                if not ok:
                    return error
                self.refresh_menu()
        ok, _, error = NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(
            bundle_url, None, None,
        )
        return None if ok else error

    def applicationShouldTerminate_(self, _sender):
        self.stop()
        return A.NSTerminateCancel

    @objc.python_method
    def stop(self):
        # Wake AppKit so run() can return before Python tears down callbacks.
        app = A.NSApplication.sharedApplication()
        app.stop_(None)
        event = A.NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
            A.NSEventTypeApplicationDefined, (0, 0), 0, 0, 0, None, 0, 0, 0,
        )
        app.postEvent_atStart_(event, False)

    @objc.python_method
    def cleanup(self):
        if self.hotkey:
            self.hotkey.close()
        if self.timer:
            self.timer.invalidate()
        for monitor in self.monitors:
            if monitor is not None:
                A.NSEvent.removeMonitor_(monitor)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", nargs="?", const="CCO", metavar="SMILES")
    args = parser.parse_args()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=DATA_DIR / "log.txt", level=logging.INFO)
    with (DATA_DIR / "instance.lock").open("a") as lock:
        if args.demo is None:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print("SMILES Popup is already running in the menu bar.")
                return
        app = A.NSApplication.sharedApplication()
        app.setActivationPolicy_(A.NSApplicationActivationPolicyAccessory)
        controller = Controller.alloc().init()
        controller.configure(args.demo)
        app.setDelegate_(controller)
        try:
            app.run()
        finally:
            controller.cleanup()
            app.setDelegate_(None)


if __name__ == "__main__":
    main()
