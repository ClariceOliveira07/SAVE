$ErrorActionPreference = 'Stop'

$modelDirectory = Join-Path $PSScriptRoot 'models'
$modelPath = Join-Path $modelDirectory 'food-objects-coco-int8.onnx'
$licensePath = Join-Path $modelDirectory 'LICENSE-OpenCV-Zoo'
$revision = '78c368f74ce73ee28fc7a1be418a598c71b58b52'
$modelUrl = "https://huggingface.co/opencv/object_detection_yolox/resolve/$revision/object_detection_yolox_2022nov_int8.onnx?download=true"
$licenseUrl = "https://huggingface.co/opencv/object_detection_yolox/resolve/$revision/LICENSE?download=true"
$expectedHash = '01a3b0f400b30bc1e45230e991b2e499ab42622485a330021947333fbaf03935'

New-Item -ItemType Directory -Force $modelDirectory | Out-Null
Invoke-WebRequest -Uri $modelUrl -OutFile $modelPath

$actualHash = (Get-FileHash -Path $modelPath -Algorithm SHA256).Hash.ToLowerInvariant()
if ($actualHash -ne $expectedHash) {
    Remove-Item -LiteralPath $modelPath
    throw 'O hash dos pesos não corresponde ao modelo esperado.'
}

Invoke-WebRequest -Uri $licenseUrl -OutFile $licensePath
Write-Output "Modelo OpenCV Zoo verificado: $modelPath"