param(
    [string]$Hwnd = ""
)
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes

function Find-Inject($root) {
    if (-not $root) { return $null }
    $btnCond = New-Object System.Windows.Automation.PropertyCondition(
        [System.Windows.Automation.AutomationElement]::NameProperty, 'Inject')
    return $root.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $btnCond)
}

$win = $null

if ($Hwnd -ne "") {
    try {
        $win = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr][int]$Hwnd)
    } catch { $win = $null }
}

if (-not $win) {
    $root = [System.Windows.Automation.AutomationElement]::RootElement
    $cond = New-Object System.Windows.Automation.PropertyCondition(
        [System.Windows.Automation.AutomationElement]::NameProperty, 'Rosemary')
    $win = $root.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cond)
}

if (-not $win) { 'window not found'; exit 1 }

$btn = Find-Inject $win
if (-not $btn) {
    for ($i = 0; $i -lt 10; $i++) {
        Start-Sleep -Milliseconds 400
        $btn = Find-Inject $win
        if ($btn) { break }
    }
}

if (-not $btn) { 'inject button not found'; exit 1 }

'button: ' + $btn.Current.Name
$pattern = $btn.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
$pattern.Invoke()
'invoked'
