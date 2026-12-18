# Instala Sereno de cero: Python, dependencias, Ollama con su modelo, modelos de voz y una configuración inicial.
# Se puede repetir: lo que ya está instalado se salta.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # Invoke-WebRequest descarga mucho más rápido sin la barra
Set-Location $PSScriptRoot
$Modelo = if ($env:SERENO_MODELO) { $env:SERENO_MODELO } else { "qwen3.5:9b" }

function Paso($texto) { Write-Host "`n==> $texto" -ForegroundColor Cyan }
function Ok($texto) { Write-Host "    $texto" -ForegroundColor Green }
# Programas externos: cuenta su código de salida, no lo que escriban en stderr (pip y ollama avisan por ahí).
function Ejecutar {
    $antes = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    & $args[0] $args[1..($args.Count - 1)] 2>&1 | ForEach-Object { "    $_" } | Write-Host
    $codigo = $LASTEXITCODE; $ErrorActionPreference = $antes
    if ($codigo) { throw "Falló: $($args -join ' ') (código $codigo)" }
}
function Refrescar-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}
function Descargar($url, $destino) {
    if (Test-Path $destino) { Ok "ya está: $destino"; return }
    Write-Host "    descargando $(Split-Path $destino -Leaf)..."
    Invoke-WebRequest -Uri $url -OutFile "$destino.part" -UseBasicParsing
    Move-Item "$destino.part" $destino
}

Paso "Python 3.12"
$py = $null
try { & py -3.12 --version *> $null; if ($LASTEXITCODE -eq 0) { $py = @("py", "-3.12") } } catch {}
if (-not $py) {
    Ejecutar winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
    Refrescar-Path
    $py = @("py", "-3.12")
}
Ok (& $py[0] $py[1] --version)

Paso "Dependencias de Python"
Ejecutar $py[0] $py[1] -m pip install -r requirements.txt --quiet --disable-pip-version-check
Ok "instaladas"

Paso "Ollama y el modelo $Modelo"
if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
    Ejecutar winget install -e --id Ollama.Ollama --accept-package-agreements --accept-source-agreements
    Refrescar-Path
}
# Ollama arranca como servicio tras instalarse; si no responde aún, se lanza a mano.
try { Invoke-RestMethod http://127.0.0.1:11434/api/tags -TimeoutSec 3 | Out-Null }
catch { Start-Process ollama -ArgumentList "serve" -WindowStyle Hidden; Start-Sleep 5 }
Ejecutar ollama pull $Modelo
Ok "modelo listo"

Paso "Modelos de voz"
New-Item -ItemType Directory -Force models, models\kokoro, models\whisper | Out-Null
if (-not (Test-Path models\vosk-model-small-es-0.42)) {
    Descargar "https://alphacephei.com/vosk/models/vosk-model-small-es-0.42.zip" "models\vosk.zip"
    Expand-Archive models\vosk.zip -DestinationPath models -Force
    Remove-Item models\vosk.zip
}
Ok "palabra de activación (Vosk)"
$kokoro = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
Descargar "$kokoro/kokoro-v1.0.int8.onnx" "models\kokoro\kokoro-v1.0.int8.onnx"
Descargar "$kokoro/voices-v1.0.bin" "models\kokoro\voices-v1.0.bin"
Ok "voz (Kokoro). Whisper se descarga solo la primera vez que arranca."

Paso "Configuración"
if (Test-Path panel-config.json) {
    Ok "ya tienes panel-config.json; no lo toco"
} else {
    $cfg = Get-Content panel-config.example.json -Raw -Encoding UTF8 | ConvertFrom-Json
    $cfg.pin = "{0:D6}" -f (Get-Random -Minimum 0 -Maximum 1000000)
    $cfg.allowed_ips = @()
    $ciudad = Read-Host "    ¿En qué ciudad vives? (para el tiempo, Enter para saltar)"
    if ($ciudad) { $cfg | Add-Member -NotePropertyName ciudad -NotePropertyValue $ciudad -Force }
    $cfg | Add-Member -NotePropertyName local_model -NotePropertyValue $Modelo -Force
    [IO.File]::WriteAllText("$PSScriptRoot\panel-config.json", ($cfg | ConvertTo-Json -Depth 20), [Text.UTF8Encoding]::new($false))
    Ok "creada. Tu PIN para la tablet o el móvil: $($cfg.pin)"
}

Write-Host "`nListo. Arranca Sereno con 'Iniciar panel.bat' y abre http://localhost:8800" -ForegroundColor Green
Write-Host "Opcional: Gmail, Spotify, calendario y Claude están explicados en el README.`n"
