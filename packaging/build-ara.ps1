param(
    [Parameter(Mandatory)][string]$CMake,
    [Parameter(Mandatory)][string]$BuildRoot,
    [Parameter(Mandatory)][string]$Juce,
    [Parameter(Mandatory)][string]$Ara,
    [Parameter(Mandatory)][string]$Vst,
    [Parameter(Mandatory)][string]$SdkLibs,
    [string]$NativeStage
)
$ErrorActionPreference='Stop'
$source=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\App\prism\bridge')).Path
if(!$NativeStage){$NativeStage=Join-Path $BuildRoot 'release-stage'}
$sdkSettings=@("-DARA_SDK_DIR=$Ara","-DVST3_SDK_DIR=$Vst","-DSDK_RELEASE_LIBS=$SdkLibs")
foreach($part in 'verification','plugin','reference-host'){
    $dir=Join-Path $BuildRoot $part
    $inputDir=if($part -eq 'reference-host'){Join-Path (Split-Path -Parent $source) 'host'}else{Join-Path $source $part}
    $options=if($part -eq 'plugin'){@("-DJUCE_PATH=$Juce","-DARA_SDK_PATH=$Ara")}else{$sdkSettings}
    & $CMake -S $inputDir -B $dir -G 'Visual Studio 17 2022' -A x64 @options
    if($LASTEXITCODE){throw "Configure failed for $part"}
    & $CMake --build $dir --config Release --parallel 4
    if($LASTEXITCODE){throw "Build failed for $part"}
}
$built=Join-Path $BuildRoot 'plugin\QQAIDaddy_artefacts\Release\VST3\QQ Daddy.vst3'
$bundle=Join-Path $NativeStage 'QQ Daddy.vst3'
foreach($item in 'Contents\x86_64-win\QQ Daddy.vst3','Contents\Resources\moduleinfo.json'){
    $dest=Join-Path $bundle $item
    New-Item -ItemType Directory -Path (Split-Path -Parent $dest) -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $built $item) -Destination $dest -Force
}
$editor=Join-Path $BuildRoot 'plugin\QQScoreEditor_artefacts\Release\QQ Score Editor.exe'
Copy-Item -LiteralPath $editor -Destination $NativeStage -Force
$tools=Join-Path $NativeStage 'Reference Tools'
New-Item -ItemType Directory -Path $tools -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $BuildRoot 'reference-host\Release\prism-archive-host.exe') -Destination (Join-Path $tools 'QQ Prism Reference.exe') -Force
Write-Output $NativeStage
