# ShelfFolio one-command setup for Windows PowerShell.
# Run from this folder:   powershell -ExecutionPolicy Bypass -File .\setup.ps1
# Everything stays inside this folder (virtual environment, database, caches).
# Safe to run again: it never overwrites an existing .env, database or picture.

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
$env:PIP_CACHE_DIR = Join-Path $PSScriptRoot ".cache\pip"

function Step($text) { Write-Host ""; Write-Host "== $text" -ForegroundColor Cyan }

# 1. Python 3.12 or newer
Step "Looking for Python 3.12+"
$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    $found = $null
    foreach ($candidate in @(@("py", "-3.12"), @("py", "-3"), @("python"))) {
        try {
            $exe = $candidate[0]; $args2 = @($candidate | Select-Object -Skip 1)
            $v = & $exe @args2 -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($LASTEXITCODE -eq 0 -and [version]$v -ge [version]"3.12") { $found = $candidate; break }
        } catch { }
    }
    if (-not $found) { throw "Python 3.12 or newer was not found. Install it from python.org, then run this again." }
    Step "Creating the virtual environment (.venv)"
    $exe = $found[0]; $args2 = @($found | Select-Object -Skip 1)
    & $exe @args2 -m venv .venv
}

# 2. Packages (pinned versions) go into .venv only
Step "Installing packages into .venv"
& $venvPython -m pip install --quiet --disable-pip-version-check -r requirements.txt

# 3. .env with a fresh secret key and a strong owner password
Step "Preparing .env"
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    $secret = & $venvPython -c "import secrets; print(secrets.token_urlsafe(50))"
    $owner = & $venvPython -c "import secrets; print(secrets.token_urlsafe(18))"
    (Get-Content ".env") | ForEach-Object {
        if ($_ -like "SECRET_KEY=*") { "SECRET_KEY=$secret" }
        elseif ($_ -like "OWNER_PASSWORD=*") { "OWNER_PASSWORD=$owner" }
        else { $_ }
    } | Set-Content ".env" -Encoding ascii
    Write-Host ".env created. The owner password is inside it (OWNER_PASSWORD). Open .env to read it."
} else {
    Write-Host ".env already exists - left as it is."
}

# 4. Database, catalog, pictures, owner
Step "Creating the database"
& $venvPython manage.py migrate --noinput

$tsv = "data\Emel_James_Store_Price_List_-_All_Items.tsv"
if (Test-Path $tsv) {
    Step "Importing the price list"
    & $venvPython manage.py import_pricelist
    & $venvPython manage.py regroup_products
    Step "Drawing illustrations for products without a picture"
    & $venvPython manage.py generate_illustrations
} else {
    Write-Host "Price list not found at $tsv - skipping the import. Put it there and run setup again." -ForegroundColor Yellow
}

Step "Creating the owner account"
# --reset-password makes this safe to repeat: the account always matches the .env values.
& $venvPython manage.py create_owner --reset-password
if ($LASTEXITCODE -ne 0) { Write-Host "Owner account not changed. Check OWNER_USERNAME / OWNER_PASSWORD (12+ characters) in .env." -ForegroundColor Yellow }

Step "Checks"
& $venvPython manage.py check
& $venvPython -m pytest -q

Write-Host ""
Write-Host "Done. Start the shop with:" -ForegroundColor Green
Write-Host "  .\.venv\Scripts\python.exe manage.py runserver"
Write-Host "Shop: http://127.0.0.1:8000/    Owner area: http://127.0.0.1:8000/owner/"
