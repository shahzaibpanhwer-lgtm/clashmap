param(
    [Parameter(Mandatory = $false)]
    [switch]$CheckOnly,
    [Parameter(Mandatory = $false)]
    [switch]$FromClipboard
)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

if (-not $CheckOnly) {
    if ($FromClipboard) {
        Write-Host "Reading the key from the clipboard without displaying it."
        $clipboardText = Get-Clipboard -Raw
        $key = if ($null -eq $clipboardText) { "" } else { $clipboardText.Trim() }
    } else {
        $secureKey = Read-Host "Paste your full Gemini API key (input is hidden)" -AsSecureString
        $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureKey)
        try {
            $key = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
        } finally {
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
        }
    }

    if ([string]::IsNullOrWhiteSpace($key) -or $key.Length -lt 20) {
        throw "The key is missing or too short. Copy the complete Gemini API key from Google AI Studio and rerun; use -FromClipboard to read it without terminal input."
    }

    $escapedKey = $key.Replace("`r", "").Replace("`n", "")
    @(
        "GEMINI_BACKEND=api_key",
        "GEMINI_API_KEY=$escapedKey"
    ) | Set-Content -Encoding ASCII ".env"
    Write-Host "Wrote GEMINI_API_KEY to .env (gitignored)." -ForegroundColor Green
}

& .\.venv\Scripts\python.exe -m backend.scripts.doctor
