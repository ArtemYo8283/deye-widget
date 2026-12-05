"""Native Windows 10/11 toast notifications under our own app id (no extra packages).

Registers an AppUserModelID in HKCU and shows the toast through PowerShell's WinRT bridge.
"""
import os
import subprocess
import winreg
from xml.sax.saxutils import escape

AUMID = "DeyeWidget"
DISPLAY_NAME = "Deye Widget"


def register(icon_path: str | None = None):
    key = rf"Software\Classes\AppUserModelId\{AUMID}"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
        winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, DISPLAY_NAME)
        if icon_path and os.path.exists(icon_path):
            winreg.SetValueEx(k, "IconUri", 0, winreg.REG_SZ, icon_path)


_PS = r"""
[Console]::InputEncoding = New-Object System.Text.UTF8Encoding $false
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml([Console]::In.ReadToEnd())
$toast = New-Object Windows.UI.Notifications.ToastNotification $xml
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('%s').Show($toast)
""" % AUMID


def show(title: str, message: str, urgent: bool = False):
    """Show a toast. Non-blocking (spawns a hidden PowerShell)."""
    scenario = ' scenario="reminder"' if urgent else ""
    actions = '<actions><action content="OK" arguments="dismiss" activationType="system"/></actions>' if urgent else ""
    xml = (f'<toast{scenario}><visual><binding template="ToastGeneric">'
           f"<text>{escape(title)}</text><text>{escape(message)}</text>"
           f"</binding></visual>{actions}</toast>")
    p = subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _PS],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    p.stdin.write(xml.encode("utf-8"))
    p.stdin.close()
    return p


if __name__ == "__main__":
    register()
    show("Deye — test", "Widget notifications work").wait()
