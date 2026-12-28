param(
    [Parameter(Mandatory)][string]$Frozen,
    [Parameter(Mandatory)][string]$NativeStage,
    [Parameter(Mandatory)][string]$Destination,
    [Parameter(Mandatory)][string]$Iscc,
    [string]$DrumModelDirectory,
    [string]$SongModels,
    [string]$StemEngine,
    [Parameter(Mandatory)][string]$ExamplesDirectory,
    [Parameter(Mandatory)][string]$ReferenceHost,
    [switch]$BuildStemResources,
    [switch]$StageOnly
)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$editor=Join-Path $NativeStage 'QQ Score Editor.exe'
$bundle=Join-Path $NativeStage 'QQ Daddy.vst3'
foreach($path in @($editor,(Join-Path $Frozen 'QQ Daddy CLI.exe'),
                   (Join-Path $bundle 'Contents\Resources\moduleinfo.json'))){
    if(!(Test-Path -LiteralPath $path -PathType Leaf)){throw "Missing component: $path"}
}
foreach($name in @('01-Chords','02-Rock-Guitar')){
    foreach($leaf in @('Review.qqscore','Source.wav','A-Prism.mid','B-QQ-Daddy.mid')){
        $path=Join-Path (Join-Path $ExamplesDirectory $name) $leaf
        if(!(Test-Path -LiteralPath $path -PathType Leaf)){throw "Missing A/B comparison: $path"}
    }
}
$examples=Join-Path $Frozen 'Examples\Prism AB'
New-Item -ItemType Directory -Path $examples -Force | Out-Null
Get-ChildItem -LiteralPath $ExamplesDirectory | Copy-Item -Destination $examples -Recurse -Force
$referenceTools=Join-Path $Frozen 'Reference Tools'
New-Item -ItemType Directory -Path $referenceTools -Force | Out-Null
Copy-Item -LiteralPath $ReferenceHost -Destination (Join-Path $referenceTools 'QQ Prism Reference.exe') -Force
Copy-Item -LiteralPath (Join-Path $root 'App\prism\host\licenses') -Destination $referenceTools -Recurse -Force
Copy-Item -LiteralPath $editor -Destination $Frozen -Force
if ($BuildStemResources) {
    if (!$StemEngine -or !$DrumModelDirectory -or !$SongModels) {throw 'A fresh engine, drums and factory song models are required to build new stem resources.'}
    if (!(Test-Path -LiteralPath (Join-Path $StemEngine 'python.exe'))) {throw 'Incomplete engine stage'}
$configStage=Join-Path $StemEngine 'Models'
New-Item -ItemType Directory -Path $configStage -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $root 'App\Models\MSST') -Destination $configStage -Recurse -Force
Copy-Item -LiteralPath (Join-Path $root 'App\qq_bandit') -Destination $StemEngine -Recurse -Force
foreach($file in @('qq_stem_worker.py','stem_catalog.py','msst_assets.py','msst_inference.py')){
    Copy-Item -LiteralPath (Join-Path $root "App\$file") -Destination $StemEngine -Force
}
}
$manuals=Join-Path $Frozen 'Manuals'
New-Item -ItemType Directory -Path $manuals -Force | Out-Null
Get-ChildItem -LiteralPath (Join-Path $root 'Manuals') -Filter '*.md' -File | Copy-Item -Destination $manuals -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'verify_pitch_quality_zh.md') -Destination (Join-Path $manuals '识别与节拍评测.md') -Force
if ($BuildStemResources) {
$assets=@(
    @('drumsep.onnx','DrumSep5','drumsep.onnx','c1644a6354b92f16f1b2163857ac2e2b5f713c663a2bf0100c70835183c16740'),
    @('mdx5.yaml','DrumSep5','config.yaml','d2962f43d6682e8ea84e77fb50a2680e4641ba1749ee95f8ea6e96bba3278944'),
    @('drumsep6.onnx','DrumSep6','drumsep.onnx','3338505621305f43546b01bb1ab6e5d8b94ade2b63a6cdb9d142a90ba9a8cad3'),
    @('mdx6.yaml','DrumSep6','config.yaml','17d1649a227f841165bdb4c11a42082898192a1ea3ceab7e7e0b9293d6589dd6')
)
foreach($asset in $assets){
    $source=Join-Path $DrumModelDirectory $asset[0]
    if((Get-FileHash -LiteralPath $source).Hash -ne $asset[3]){throw "Unexpected model asset: $source"}
    $folder=Join-Path (Join-Path $Frozen 'Models') $asset[1]
    New-Item -ItemType Directory -Path $folder -Force | Out-Null
    Copy-Item -LiteralPath $source -Destination (Join-Path $folder $asset[2]) -Force
}
}
$pitchSrc=Join-Path $root 'App\Models\Pitch'
$pitch=Join-Path $Frozen 'Models\Pitch'
New-Item -ItemType Directory -Path $pitch -Force | Out-Null
Get-ChildItem -LiteralPath $pitchSrc -File | Copy-Item -Destination $pitch -Force
if ($BuildStemResources) {
$expected=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'song-models.json') -Raw -Encoding UTF8 | ConvertFrom-Json
foreach($item in $expected){
    $path=Join-Path $SongModels $item.file
    if((Get-FileHash -LiteralPath $path).Hash -ne $item.sha256){throw "Unexpected song model: $path"}
}
}
$version=(Get-Item -LiteralPath (Join-Path $Frozen 'QQ Daddy.exe')).VersionInfo.ProductVersion
& python -B (Join-Path $PSScriptRoot 'edition_docs.py') full $version installer $Frozen
if ($LASTEXITCODE) {throw 'Invalid manuals'}
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'agent-kits\full\请把这个喂给agent.zip') -Destination $Frozen -Force
$controllers=Join-Path $Frozen '宿主扩展'
New-Item -ItemType Directory -Path $controllers -Force | Out-Null
Get-ChildItem -LiteralPath (Join-Path $PSScriptRoot 'daw-controllers') | Copy-Item -Destination $controllers -Recurse -Force
if($StageOnly){return}
$stems=Join-Path $Destination 'StemResources'
$index=Join-Path $stems 'stems.json'
$stage=Join-Path (Split-Path $Frozen -Parent) 'stem-include'
if ($BuildStemResources) {
    & python -B (Join-Path $PSScriptRoot 'stem_packages.py') build $StemEngine (Join-Path $Frozen 'Models') $SongModels $stems
    if ($LASTEXITCODE) {throw 'Failed building stem resources'}
} else {
    # The app only needs the pinned manifest. No engine, weight, network or prior installation.
    New-Item -ItemType Directory -Path $stage -Force | Out-Null
    $index=Join-Path $stage 'stems.json'
    & python -B (Join-Path $PSScriptRoot 'stem_packages.py') index $index
    if ($LASTEXITCODE) {throw 'Invalid pinned stem index'}
}
& python -B (Join-Path $PSScriptRoot 'stem_include.py') $index $stage
if ($LASTEXITCODE) {throw 'Invalid stem resource catalog'}
& $Iscc "/DPayload=$Frozen" "/DAraBundle=$bundle" "/DDestination=$Destination" "/DStemInclude=$stage" "/DStemIndex=$index" (Join-Path $PSScriptRoot 'windows.iss')
if($LASTEXITCODE){throw "ISCC failed with $LASTEXITCODE"}
# The installer is versioned with the app. The weight archives keep their independent revision.
& $Iscc "/DDestination=$Destination" "/DStemInclude=$stage" "/DStemIndex=$index" (Join-Path $PSScriptRoot 'windows-resources.iss')
if ($LASTEXITCODE) { throw "Resources installer failed with $LASTEXITCODE" }
