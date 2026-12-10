param(
    [ValidateSet('Workshop','PrepareWorkshop','Generation','Rig','Pixal3D','Kimodo','UniMate','Full','Retry','Stop','Server','ServerSetup','ConfigureServer','StopServer')]
    [string]$Mode='Workshop',
    [switch]$NoBrowser,
    [switch]$FullStudio,
    [switch]$WithKimodo,
    [switch]$AcceptKimodoModelLicenses,
    [switch]$WithUniMate,
    [switch]$AcceptUniMateModelLicenses,
    [switch]$SkipUniMate,
    [switch]$AcceptHi3dModelLicenses,
    [switch]$SkipHi3d,
    [switch]$SkipStandardAnimations,
    [switch]$AcceptMultiviewTextureModelLicenses,
    [switch]$SkipMultiviewTexture,
    [switch]$AcceptUltraTexModelLicenses,
    [switch]$SkipUltraTex,
    [switch]$SkipTopos,
    [switch]$Guided,
    [switch]$ReviewLicenses,
    [string]$Components='',
    [string]$AcceptedProfileTerms='',
    [switch]$ReplaceGenerationProfiles,
    [string]$BlenderPath='',
    [string]$GpuUuid='',
    [string]$WslDistribution=''
)
$ErrorActionPreference='Stop'
$taskRoot=Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not (Test-Path -LiteralPath (Join-Path $taskRoot 'bundled-web.json'))) { throw 'Run this launcher from the Windows Setup installation.' }
$taskPreview=Test-Path -LiteralPath (Join-Path $taskRoot '.trellis-setup-test') -PathType Leaf
$taskGuidedInstall=$taskPreview -or (Test-Path -LiteralPath (Join-Path $taskRoot '.trellis-guided-setup') -PathType Leaf)
if (-not $taskPreview) {
    if (-not $env:TRELLIS_PORT) { $env:TRELLIS_PORT='7870' }
    if (-not $env:TRELLIS_MCP_PORT) { $env:TRELLIS_MCP_PORT='7871' }
}
if ($Mode -eq 'Stop') { & (Join-Path $taskRoot 'Arreter-TRELLIS.ps1') -WithBridge -IdleOnly; return }
if ($Mode -eq 'StopServer') { & (Join-Path $taskRoot 'Stop-Server.ps1'); return }
if ($Mode -eq 'Server') {
    $taskTrayArguments=@('--mode','server','--start')
    if($NoBrowser){$taskTrayArguments+='--no-browser'}
    Start-Process -FilePath (Join-Path $taskRoot 'TRELLIS Studio Tray.exe') -ArgumentList $taskTrayArguments
    return
}
if ($Mode -eq 'ConfigureServer') {
    & (Join-Path $taskRoot 'installer\windows\Configure-Server.ps1') -ConfigPath (Join-Path $taskRoot 'config\server.json') -Python (Join-Path $taskRoot '.venv\Scripts\python.exe')
    return
}

$taskBootstrap=Join-Path $taskRoot 'Install-Studio.ps1'
$taskMarker=Join-Path $taskRoot '.studio-workshop-ready'
$taskPython=Join-Path $taskRoot '.venv\Scripts\python.exe'
$taskMcpPython=Join-Path $taskRoot '.mcp-venv\Scripts\python.exe'

$taskNeedsWorkshop= -not ((Test-Path -LiteralPath $taskMarker) -and (Test-Path -LiteralPath $taskPython) -and (Test-Path -LiteralPath $taskMcpPython))
if (-not $taskNeedsWorkshop) {
    try {
        $taskInstalled=Get-Content -LiteralPath $taskMarker -Raw | ConvertFrom-Json
        foreach ($taskFile in @('installer/setup.py','requirements-windows.txt','requirements-mcp-lock.txt')) {
            $taskHash=(Get-FileHash -LiteralPath (Join-Path $taskRoot $taskFile) -Algorithm SHA256).Hash.ToLowerInvariant()
            if ($taskInstalled.$taskFile -cne $taskHash) { $taskNeedsWorkshop=$true; break }
        }
    } catch { $taskNeedsWorkshop=$true }
}
$taskGuided=$Guided -or $WithUniMate -or $FullStudio -or $Mode -in @('Retry','UniMate','Generation','Rig','Pixal3D','Full') -or
    ($taskGuidedInstall -and $Mode -in @('PrepareWorkshop','ServerSetup','Kimodo'))
$taskGuidedStatus=0
function Wait-ComponentReviewIdle([scriptblock]$Check) {
    while ($true) {
        try { [void](& $Check); return $true }
        catch {
            Write-Host $_.Exception.Message
            Write-Host 'Component review has not started. Finish current work, stop Desktop or Server from its tray, and disconnect MCP clients using this installation. Keep this window open.'
            if (([string](Read-Host 'Press Enter to check again after stopping Studio, or type CANCEL to leave')).Trim().ToUpperInvariant() -ceq 'CANCEL') {
                Write-Host 'Component review cancelled. No installation was started.'
                return $false
            }
        }
    }
}
if ($Mode -ne 'Workshop' -or $taskNeedsWorkshop -or $WithKimodo -or $WithUniMate) {
    $idleCheck={ & (Join-Path $PSScriptRoot 'check-idle.ps1') -InstallRoot $taskRoot -IgnoreCurrentProcess -IgnoreTray:$taskGuided }
    if ($ReviewLicenses) {
        if (-not (Wait-ComponentReviewIdle $idleCheck)) { exit 0 }
    } else { & $idleCheck }
    $taskLockPath=Join-Path $taskRoot '.component-install.lock'
    try { $taskLock=[IO.File]::Open($taskLockPath,'OpenOrCreate','ReadWrite','None') }
    catch [IO.IOException] { throw 'Another TRELLIS component installation is running.' }
    $taskTranscript=$false
    try {
        if ($taskGuided) {
            $taskLogDirectory=Join-Path $taskRoot 'logs'
            New-Item -ItemType Directory -Path $taskLogDirectory -Force | Out-Null
            Start-Transcript -LiteralPath (Join-Path $taskLogDirectory 'component-setup.log') -Append | Out-Null
            $taskTranscript=$true
            if (-not $Components) {
                $Components=switch ($Mode) {
                    'Full' {'high_detail_native,unirig'}
                    'Generation' {'high_detail_native'}
                    'Rig' {'unirig'}
                    'Pixal3D' {'high_detail_pixal3d_multiview'}
                    'Kimodo' {'kimodo'}
                    'UniMate' {'unimate'}
                    'ServerSetup' {if ($FullStudio) {'high_detail_native,unirig'}}
                }
            }
            . (Join-Path $PSScriptRoot 'Install-Components.ps1')
            $taskOptions=@{
                InstallRoot=$taskRoot; RequestedComponents=$Components; BlenderPath=$BlenderPath; GpuUuid=$GpuUuid
                WslDistribution=$WslDistribution; Retry=($Mode -eq 'Retry'); NeedsWorkshop=$taskNeedsWorkshop
                ReplaceGenerationProfiles=$ReplaceGenerationProfiles; AcceptedProfileTerms=$AcceptedProfileTerms
                ReviewLicenses=($ReviewLicenses -or $FullStudio -or $Mode -in @('Generation','Pixal3D','Full','Retry'))
                WithKimodo=$WithKimodo; AcceptKimodoModelLicenses=$AcceptKimodoModelLicenses
                WithUniMate=$WithUniMate; AcceptUniMateModelLicenses=$AcceptUniMateModelLicenses; SkipUniMate=$SkipUniMate
                AcceptHi3dModelLicenses=$AcceptHi3dModelLicenses; SkipHi3d=$SkipHi3d
                SkipStandardAnimations=$SkipStandardAnimations
                AcceptMultiviewTextureModelLicenses=$AcceptMultiviewTextureModelLicenses
                SkipMultiviewTexture=$SkipMultiviewTexture
                AcceptUltraTexModelLicenses=$AcceptUltraTexModelLicenses; SkipUltraTex=$SkipUltraTex
                SkipTopos=$SkipTopos
            }
            $taskGuidedStatus=Invoke-GuidedSetup @taskOptions
        } elseif ($taskNeedsWorkshop) {
            Write-Host 'Preparing the local workshop. No generation models will be downloaded.'
            & $taskBootstrap -WorkshopOnly -NoLaunch
            if ($LASTEXITCODE -ne 0) { throw 'Workshop installation stopped.' }
        }
        if (-not $taskGuided -and ($WithKimodo -or $Mode -eq 'Kimodo')) {
            & (Join-Path $PSScriptRoot 'Install-Kimodo.ps1') -InstallRoot $taskRoot -AcceptModelLicenses:$AcceptKimodoModelLicenses
        }
    } catch {
        if ($taskTranscript) { Write-Host ('Setup stopped. ' + $_.Exception.Message) }
        throw
    } finally {
        try { if ($taskTranscript) { Stop-Transcript | Out-Null } }
        finally { $taskLock.Dispose() }
    }
}
if ($Mode -eq 'ServerSetup') {
    & (Join-Path $taskRoot 'Start-Server.ps1') -Configure -NoBrowser:$NoBrowser
    Start-Process -FilePath (Join-Path $taskRoot 'TRELLIS Studio Tray.exe') -ArgumentList '--mode server'
} elseif ($Mode -eq 'Workshop') {
    $taskTrayArguments=@('--mode','desktop','--start')
    if($NoBrowser){$taskTrayArguments+='--no-browser'}
    Start-Process -FilePath (Join-Path $taskRoot 'TRELLIS Studio Tray.exe') -ArgumentList $taskTrayArguments
}
elseif($Mode -eq 'PrepareWorkshop'){Write-Host 'The Workshop is ready. Use the TRELLIS tray icon to start and stop it.'}
elseif (-not $taskGuided -and $Mode -notin @('Full','Kimodo')) { Write-Host 'Component ready. Reopen TRELLIS Studio from the Start menu.' }
if ($taskGuidedStatus -ne 0) { exit $taskGuidedStatus }
