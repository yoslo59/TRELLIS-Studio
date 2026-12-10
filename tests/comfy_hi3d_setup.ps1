# Guided component consent and recovery without machine changes.
$ErrorActionPreference='Stop'
$scripts=Join-Path $PSScriptRoot '..\installer\windows'
$root=Join-Path ([IO.Path]::GetTempPath()) ('trellis-comfy-'+[Guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($root)
try {
 Copy-Item -LiteralPath (Join-Path $scripts 'Install-Components.ps1') -Destination $root
 $script:preflightPath=Join-Path $scripts 'Setup-Preflight.ps1'
 $repo=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
 [void][IO.Directory]::CreateDirectory((Join-Path $root 'licenses'))
 foreach ($name in 'DINOv3-LICENSE.md','FLUX.2-klein-base-9B-LICENSE.md','Hi3D-1.0-LICENSE.md') {
     Copy-Item -LiteralPath (Join-Path $repo "licenses/$name") -Destination (Join-Path $root "licenses/$name")
 }
 $stub=@'
. $script:preflightPath
function Get-SetupPreflight {
 return @{Gpu=@{Supported=$true; Uuid='GPU-fixture'; Profile='fixture'}
          ComfyHi3D=@{Supported=$script:ready}; NativeWorkflows=@{Supported=$true}
          Blender=@{Ready=$false}; WSL=@{Ready=$false}}
}
'@
 [IO.File]::WriteAllText((Join-Path $root 'Setup-Preflight.ps1'),$stub)
 . (Join-Path $root 'Install-Components.ps1')
 . $script:preflightPath
 $script:ready=$true
 $script:installed=$false
 $script:calls=@()
 function Install-GuidedVcRuntime([string]$InstallRoot) {}
 function Invoke-GuidedSetupCommand([string]$Executable,[string[]]$Arguments) {
  if ($Arguments -match 'install_generation_profiles\.py$') {
   if ('--accept-model-licenses' -notin $Arguments -or '--gpu-uuid' -notin $Arguments -or 'hi3d_comfy_1024' -notin $Arguments) { throw 'Missing consent or GPU selection' }
   $verify='--verify-only' -in $Arguments
   $script:calls+=@($verify)
   if ($verify -and -not $script:installed) {throw 'fixture runtime not installed'}
   if (-not $verify) {$script:installed=$true}
  }
  if ($Arguments -match '--animations-only') { throw 'Animation downloads were not requested' }
 }
 $receipt=Join-Path $root 'config\component-install.json'
 if ((Invoke-GuidedSetup -InstallRoot $root -RequestedComponents hi3d_comfy_1024) -ne 3 -or $script:calls.Count) {throw 'Missing consent did not defer'}
 if ((Invoke-GuidedSetup -InstallRoot $root -RequestedComponents hi3d_comfy_1024 -AcceptedProfileTerms 'dinov3,flux,hi3d') -ne 0) {throw 'Fresh fixture install failed'}
 if (($script:calls -join ',') -ne 'True,False') {throw 'Expected verify first, then installer'}
 if ((Invoke-GuidedSetup -InstallRoot $root -Retry) -ne 0 -or ($script:calls -join ',') -ne 'True,False,True') {throw 'Repair did not reuse the receipt'}
 $script:ready=$false
 if ((Invoke-GuidedSetup -InstallRoot $root -Retry) -ne 3 -or $script:calls.Count -ne 3) {throw 'Unsupported hardware must defer'}
 if ((Invoke-GuidedSetup -InstallRoot $root -RequestedComponents workshop -ReplaceGenerationProfiles) -ne 0) {throw 'Explicit opt-out must not block Workshop'}
 $state=Read-GuidedSetupJson $receipt
 if ('hi3d_comfy_1024' -in $state.requested -or -not $script:installed) {throw 'Opt-out should not uninstall existing files'}
 $state.requested=@('trellis','pixal3d','native-workflows','comfy-hi3d','unirig')
 Save-GuidedSetupJson $receipt $state
 $probe=@{NativeWorkflows=@{Supported=$true}; ComfyHi3D=@{Supported=$true}; Direct3D=@{Supported=$true}}
 $choices=Get-SetupProfilePage $root $probe
 $profileIds=@((Get-SetupProfileOptions).PSObject.Properties.Name)
 $wizard=Get-Content -LiteralPath (Join-Path $scripts 'StudioSetup.nsi') -Raw
 $checkboxIds=@([regex]::Matches($wizard,'(?m)^  !insertmacro \$\{Action\} ([a-z0-9_]+) \d+u') | ForEach-Object {$_.Groups[1].Value})
 if (($profileIds -join ',') -cne ($checkboxIds -join ',') -or $profileIds.Count -ne 12) {
     throw 'The packaged wizard and the downloadable profile catalogue disagree.'
 }
 $noGpu=@{NativeWorkflows=@{Supported=$false}; ComfyHi3D=@{Supported=$false}; Direct3D=@{Supported=$false}}
 $freshRoot=Join-Path $root 'fresh'
 $fresh=Get-SetupProfilePage $freshRoot $noGpu
 foreach ($id in $profileIds) {
     if ($fresh.($id+'_selected') -or $fresh.($id+'_supported')) {throw "Workshop-only install offered $id."}
 }
 $fresh=Get-SetupProfilePage $freshRoot $probe
 if ((@($profileIds | Where-Object { $fresh.($_+'_selected') }) -join ',') -ne 'hi3d_comfy_1024') {
     throw 'A new installation suggested unrelated weights.'
 }
 if (-not $choices.high_detail_native_selected -or -not $choices.hi3d_comfy_1536_selected -or
     $choices.game_asset_pixal3d_multiview_selected -or $choices.direct3d_max_detail_selected) {
     throw 'Upgrade selected an unrelated profile or discarded a direct successor.'
 }
 if ((Invoke-GuidedSetup -InstallRoot $root -RequestedComponents workshop -ReplaceGenerationProfiles) -ne 0) {throw 'Upgrade opt-out failed'}
 $state=Read-GuidedSetupJson $receipt
 if (($state.requested -join ',') -ne 'workshop,unirig' -or -not $state.licenses.dinov3) {
     throw 'Retired bundles survived or an unrelated selection/consent was lost.'
 }
 Set-Content -LiteralPath (Join-Path $root 'licenses/Hi3D-1.0-LICENSE.md') -Value 'changed'
 try {
     Invoke-GuidedSetup -InstallRoot $root -RequestedComponents hi3d_comfy_1024 -AcceptedProfileTerms 'hi3d' | Out-Null
     throw 'Modified terms were accepted.'
 } catch { if ($_.Exception.Message -notlike '*agreement differs*') { throw } }
 if ($script:calls.Count -ne 3) {throw 'Changed agreements or opt-out started a download.'}
 'PASS: fresh selection, explicit consent, repair, hardware deferral and non-destructive opt-out.'
} finally {
 $checked=(Resolve-Path -LiteralPath $root).Path
 if ((Split-Path -Parent $checked) -eq ([IO.Path]::GetTempPath()).TrimEnd('\') -and (Split-Path -Leaf $checked) -match '^trellis-comfy-[a-f0-9]{32}$') {
  Remove-Item -LiteralPath $checked -Recurse -Force
 }
}
