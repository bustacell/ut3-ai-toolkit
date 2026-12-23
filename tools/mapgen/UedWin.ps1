# Win32 helpers for the UT3 editor: find its windows and controls, type into its command box with window messages
# (no mouse, no keyboard focus needed). Dot-source this file.
Add-Type @"
using System; using System.Text; using System.Collections.Generic; using System.Runtime.InteropServices;
public static class UedWin {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr p, EnumProc f, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc f, IntPtr l);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr GetParent(IntPtr h);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern IntPtr SendMessage(IntPtr h, uint m, IntPtr w, string l);
  [DllImport("user32.dll")] public static extern IntPtr SendMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
  // After a critical error the editor sits there with a message box and every command sent to it waits forever.
  // This closes it as soon as the error is in its log, so that the script goes on and can say what happened.
  public static void Watch(int pid, string log) {
    var start = System.Diagnostics.Process.GetProcessById(pid).StartTime;
    var t = new System.Threading.Thread(() => {
      while (true) {
        System.Threading.Thread.Sleep(1000);
        try {
          var p = System.Diagnostics.Process.GetProcessById(pid);
          if (p.HasExited || p.StartTime != start) return;
          if (System.IO.File.GetLastWriteTime(log) < start) continue;
          using (var f = new System.IO.FileStream(log, System.IO.FileMode.Open, System.IO.FileAccess.Read, System.IO.FileShare.ReadWrite | System.IO.FileShare.Delete)) {
            f.Seek(Math.Max(0, f.Length - 6000), System.IO.SeekOrigin.Begin);
            if (new System.IO.StreamReader(f).ReadToEnd().Contains("Critical: appError called")) { p.Kill(); return; }
          }
        } catch (ArgumentException) { return; } catch (System.IO.IOException) { }
      }
    });
    t.IsBackground = true; t.Start();
  }
  public static string Cls(IntPtr h) { var s = new StringBuilder(256); GetClassName(h, s, 256); return s.ToString(); }
  public static string Txt(IntPtr h) { var s = new StringBuilder(512); GetWindowText(h, s, 512); return s.ToString(); }
  public static List<IntPtr> Tops(uint pid) {
    var r = new List<IntPtr>();
    EnumWindows((h, l) => { uint p; GetWindowThreadProcessId(h, out p); if (p == pid) r.Add(h); return true; }, IntPtr.Zero);
    return r;
  }
  public static List<IntPtr> Kids(IntPtr top) {
    var r = new List<IntPtr>(); EnumChildWindows(top, (h, l) => { r.Add(h); return true; }, IntPtr.Zero); return r;
  }
}
"@
function Get-UedControls([int]$ProcessId) {
    foreach ($t in [UedWin]::Tops($ProcessId)) {
        [pscustomobject]@{ H = $t; Parent = 0; Class = [UedWin]::Cls($t); Text = [UedWin]::Txt($t); Visible = [UedWin]::IsWindowVisible($t) }
        foreach ($k in [UedWin]::Kids($t)) {
            [pscustomobject]@{ H = $k; Parent = [UedWin]::GetParent($k); Class = [UedWin]::Cls($k); Text = [UedWin]::Txt($k); Visible = [UedWin]::IsWindowVisible($k) }
        }
    }
}

# Run one command in the box at the bottom of the editor window. The box only notices typed characters, so every one
# is sent as WM_CHAR; setting the whole text at once shows it there but runs nothing. Returns when the command is done.
function Send-UedCommand([int]$ProcessId, [string]$Command) {
    $c = @(Get-UedControls $ProcessId)
    $bar = $c | Where-Object { $_.Class -eq 'msctls_statusbar32' } | Select-Object -First 1
    $combo = $c | Where-Object { $_.Class -eq 'ComboBox' -and $bar -and $_.Parent -eq $bar.H } | Select-Object -First 1
    $edit = $c | Where-Object { $_.Class -eq 'Edit' -and $combo -and $_.Parent -eq $combo.H } | Select-Object -First 1
    if (-not $edit) { throw 'The command box of the UT3 editor was not found.' }
    $h = [IntPtr]$edit.H
    [void][UedWin]::SendMessage($h, 0x000C, [IntPtr]::Zero, '')
    foreach ($ch in $Command.ToCharArray()) { [void][UedWin]::SendMessage($h, 0x0102, [IntPtr][int]$ch, [IntPtr]1) }
    [void][UedWin]::SendMessage($h, 0x0102, [IntPtr]0x0D, [IntPtr]0x001C0001)
}

# Press a button of one of the editor's dialogs; nothing happens when the dialog is not there.
function Invoke-UedButton([int]$ProcessId, [string]$Dialog, [string]$Button) {
    $c = @(Get-UedControls $ProcessId)
    $d = $c | Where-Object { $_.Class -eq '#32770' -and $_.Text -eq $Dialog } | Select-Object -First 1
    $b = $c | Where-Object { $d -and $_.Parent -eq $d.H -and $_.Text -eq $Button } | Select-Object -First 1
    if ($b) { [void][UedWin]::SendMessage([IntPtr]$b.H, 0xF5, [IntPtr]::Zero, [IntPtr]::Zero) }
}
