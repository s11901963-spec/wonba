# Goes through the installer the way a person does, in Arabic and in English, and takes a picture of each step for the page that explains it.
$ErrorActionPreference = "Continue"
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
Add-Type @"
using System; using System.Runtime.InteropServices; using System.Text;
public static class Win {
  [StructLayout(LayoutKind.Sequential)] public struct Rect { public int L, T, R, B; }
  public delegate bool Each(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(Each f, IntPtr l);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("dwmapi.dll")] public static extern int DwmGetWindowAttribute(IntPtr h, int a, out Rect r, int s);
  public static IntPtr Find(string kind) { IntPtr found = IntPtr.Zero; EnumWindows((h, l) => { var s = new StringBuilder(200); GetClassName(h, s, 200); if (IsWindowVisible(h) && s.ToString() == kind) { found = h; return false; } return true; }, IntPtr.Zero); return found; }
}
"@
New-Item -ItemType Directory -Force report\pictures | Out-Null
function Whole($name) { $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds; Cut $name $b.X $b.Y $b.Width $b.Height }
function Cut($name, $x, $y, $w, $h) { $bmp = New-Object System.Drawing.Bitmap $w, $h; $g = [System.Drawing.Graphics]::FromImage($bmp); $g.CopyFromScreen($x, $y, 0, 0, (New-Object System.Drawing.Size $w, $h)); $bmp.Save((Join-Path $PWD "report\pictures\$name.png")); $g.Dispose(); $bmp.Dispose() }
function Window($name) {
  $h = [Win]::Find("TWizardForm"); if ($h -eq [IntPtr]::Zero) { Whole "$name-whole"; return $false }
  [Win]::SetForegroundWindow($h) | Out-Null; Start-Sleep -Milliseconds 500
  $r = New-Object Win+Rect; [Win]::DwmGetWindowAttribute($h, 9, [ref]$r, 16) | Out-Null
  Cut $name $r.L $r.T ($r.R - $r.L) ($r.B - $r.T); return $true
}
& "$env:LOCALAPPDATA\Programs\NEXORA\python\python.exe" -I -m nexora.desktop stop
foreach ($key in "HKLM:\SOFTWARE\Policies\Microsoft\Edge", "HKLM:\SOFTWARE\Policies\Google\Chrome") { New-Item -Force $key | Out-Null; New-ItemProperty -Force $key -Name HideFirstRunExperience -Value 1 -PropertyType DWord | Out-Null; New-ItemProperty -Force $key -Name PromotionalTabsEnabled -Value 0 -PropertyType DWord | Out-Null }
foreach ($lang in "ar", "en") {
  $setup = Start-Process -PassThru .\dist\NEXORA-Setup.exe -ArgumentList "/LANG=$lang", "/NORESTART"
  for ($i = 0; $i -lt 60 -and [Win]::Find("TWizardForm") -eq [IntPtr]::Zero; $i++) { Start-Sleep -Milliseconds 500 }
  Start-Sleep 1
  Window "$lang-1" | Out-Null
  [System.Windows.Forms.SendKeys]::SendWait("{ENTER}")
  Start-Sleep 4
  Window "$lang-2" | Out-Null
  for ($i = 0; $i -lt 120; $i++) { Start-Sleep 1; if ((Get-Item "$env:LOCALAPPDATA\Programs\NEXORA\unins000.exe" -ErrorAction SilentlyContinue).LastWriteTime -gt $setup.StartTime) { break } }
  Start-Sleep 4
  Window "$lang-3" | Out-Null
  [System.Windows.Forms.SendKeys]::SendWait("{ENTER}")
  $setup.WaitForExit(20000) | Out-Null
  Start-Sleep 25
  Whole "$lang-4"
  Get-Process msedge, chrome, firefox -ErrorAction SilentlyContinue | Stop-Process -Force
  if (-not $setup.HasExited) { $setup.Kill() }
}
