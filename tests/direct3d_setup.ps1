# Exercise Setup choices and receipts against a disposable host, without downloads.
$ErrorActionPreference='Stop'
$repo=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$scripts=Join-Path $repo 'installer/windows'
$fixture=Join-Path ([IO.Path]::GetTempPath()) ('trellis-direct3d-'+[Guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($fixture)
try {
    Copy-Item -LiteralPath (Join-Path $scripts 'Install-Components.ps1') -Destination $fixture
    [void][IO.Directory]::CreateDirectory((Join-Path $fixture 'licenses'))
    foreach ($file in 'DINOv3-LICENSE.md','FLUX.2-klein-base-9B-LICENSE.md') {
        Copy-Item -LiteralPath (Join-Path $repo "licenses/$file") -Destination (Join-Path $fixture 'licenses')
    }
    $script:preflightPath=Join-Path $scripts 'Setup-Preflight.ps1'
    . $script:preflightPath
    foreach ($compute in '7.5','8.6','8.9','12.0') {
        $gpu=@{Supported=$true; WindowsRuntime='torch28-cu128'; Compute=$compute}
        if (-not (Get-SetupDirect3D $gpu).Supported) {throw "Missing supported Direct3D CUDA target $compute."}
    }
    $stub=@'
. $script:preflightPath
function Get-SetupPreflight {
    $gpu=@{Uuid='GPU-fixture'; Supported=$true; WindowsRuntime='torch28-cu128'; Compute=$script:compute}
    return @{Gpu=$gpu; Direct3D=(Get-SetupDirect3D $gpu); Blender=@{Ready=$false}; WSL=@{Ready=$false}}
}
'@
    [IO.File]::WriteAllText((Join-Path $fixture 'Setup-Preflight.ps1'),$stub)
    . (Join-Path $fixture 'Install-Components.ps1')
    $script:compute='8.9'
    $script:installed=$false
    $script:workshopReady=$false
    $script:calls=@()
    function Install-GuidedVcRuntime([string]$InstallRoot) {}
    function Invoke-GuidedSetupCommand([string]$Executable,[string[]]$Arguments) {
        if ('-WorkshopOnly' -in $Arguments) { $script:workshopReady=$true }
        if ($Arguments -match 'install_generation_profiles\.py$') {
            if (-not $script:workshopReady -or $Executable -ne (Join-Path $fixture '.venv\Scripts\python.exe')) {
                throw 'Direct3D V3 requires the installed Workshop interpreter in both editions.'
            }
            if ('--accept-model-licenses' -notin $Arguments -or $fixture -notin $Arguments -or 'GPU-fixture' -notin $Arguments -or 'direct3d_low_vram' -notin $Arguments) {
                throw 'Direct3D setup lost its license, host or selected GPU binding.'
            }
            $verify='--verify-only' -in $Arguments
            $script:calls+=@($verify)
            if ($verify -and -not $script:installed) {throw 'Component absent'}
            if (-not $verify) {$script:installed=$true}
        }
        if ($Arguments -match 'install_comfy_hi3d|--animations-only') { throw 'Unexpected additional component.' }
    }
    $receipt=Join-Path $fixture 'config/component-install.json'
    if ((Invoke-GuidedSetup -InstallRoot $fixture -RequestedComponents direct3d_low_vram) -ne 3 -or $script:calls.Count) {throw 'Missing terms should defer.'}
    if ((Invoke-GuidedSetup -InstallRoot $fixture -RequestedComponents direct3d_low_vram -AcceptedProfileTerms 'dinov3,flux') -ne 0) {throw 'Fresh optional install failed.'}
    $state=Read-GuidedSetupJson $receipt
    if (($state.requested -join ',') -ne 'direct3d_low_vram') {throw 'Selecting one profile enrolled another profile.'}
    if ($state.licenses.dinov3 -ceq $state.licenses.ultratex -or $state.licenses.comfy_hi3d) {throw 'Separate model terms were not recorded.'}
    if ((Invoke-GuidedSetup -InstallRoot $fixture -Retry) -ne 0 -or ($script:calls -join ',') -ne 'True,False,True') {throw 'Expected repair to verify before installing.'}
    $script:compute='6.1'
    if ((Invoke-GuidedSetup -InstallRoot $fixture -Retry) -ne 3 -or $script:calls.Count -ne 3) {throw 'Incompatible hardware executed Direct3D.'}
    if ((Invoke-GuidedSetup -InstallRoot $fixture -RequestedComponents workshop -ReplaceGenerationProfiles) -ne 0 -or 'direct3d_low_vram' -in (Read-GuidedSetupJson $receipt).requested) {throw 'Deselecting should clear the request.'}
    'PASS: Direct3D consent, GPU scope, component-only install, repair and deselection.'
} finally {
    $checked=(Resolve-Path -LiteralPath $fixture).Path
    if ((Split-Path -Parent $checked) -eq ([IO.Path]::GetTempPath()).TrimEnd('\') -and (Split-Path -Leaf $checked) -match '^trellis-direct3d-[a-f0-9]{32}$') {
        Remove-Item -LiteralPath $checked -Recurse -Force
    }
}
