param([string]$Checkpoint = "$HOME\Downloads\final_anomaly_model.pth")
$ErrorActionPreference = "Stop"
$models = Join-Path $PSScriptRoot "models"
New-Item -ItemType Directory -Force $models | Out-Null
$target = Join-Path $models "final_anomaly_model.pth"
if (!(Test-Path -LiteralPath $target)) { Copy-Item -LiteralPath $Checkpoint -Destination $target }
function Get-ReviewWeights($Name, $Url, $Digest) {
    $path = Join-Path $models $Name
    if (!(Test-Path -LiteralPath $path)) { Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $path }
    if ((Get-FileHash -LiteralPath $path).Hash -ne $Digest) { throw "Unexpected model hash for $Name" }
}
$zoo = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models"
Get-ReviewWeights "yunet.onnx" "$zoo/face_detection_yunet/face_detection_yunet_2023mar.onnx" "8F2383E4DD3CFBB4553EA8718107FC0423210DC964F9F4280604804ED2552FA4"
Get-ReviewWeights "sface.onnx" "$zoo/face_recognition_sface/face_recognition_sface_2021dec.onnx" "0BA9FBFA01B5270C96627C4EF784DA859931E02F04419C829E83484087C34E79"
Get-ReviewWeights "yolov8n.pt" "https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt" "F59B3D833E2FF32E194B5BB8E08D211DC7C5BDF144B90D2C8412C47CCFC83B36"
python -c "import timm; timm.create_model('efficientnet_b0', pretrained=True,num_classes=0)"
if ($LASTEXITCODE) { throw "Could not cache EfficientNet weights" }
