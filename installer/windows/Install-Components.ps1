# Shared by Windows Setup and the Start menu repair shortcut.
function Read-GuidedSetupJson([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return @{} }
    $document=Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($document -isnot [pscustomobject]) { throw "Expected a JSON object in $Path." }
    $values=@{}
    foreach ($property in $document.PSObject.Properties) { $values[$property.Name]=$property.Value }
    return $values
}

function Save-GuidedSetupJson([string]$Path,[hashtable]$Document) {
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($Path))
    $pending=$Path+'.'+[Guid]::NewGuid().ToString('N')+'.pending'
    try {
        [IO.File]::WriteAllText($pending,($Document | ConvertTo-Json -Depth 10),[Text.UTF8Encoding]::new($false))
        if ([IO.File]::Exists($Path)) { [IO.File]::Replace($pending,$Path,[NullString]::Value) }
        else { [IO.File]::Move($pending,$Path) }
    } finally {
        if ([IO.File]::Exists($pending)) { [IO.File]::Delete($pending) }
    }
}

function Read-GuidedConsent([string]$Prompt) {
    # Only the explicit keyword is accepted; casing and surrounding spaces are not consent differences.
    return ([string](Read-Host $Prompt)).Trim().ToUpperInvariant() -ceq 'ACCEPT'
}

function Invoke-GuidedSetupCommand([string]$Executable,[string[]]$Arguments) {
    if (-not (Test-Path -LiteralPath $Executable -PathType Leaf)) { throw "Required executable was not found: $Executable" }
    # Windows PowerShell can surface ordinary native stderr output as an ErrorRecord.
    $ErrorActionPreference='Continue'
    $lastLine=''; $lastError=''
    & $Executable @Arguments 2>&1 | ForEach-Object {
        $line=([string]$_).Trim()
        if ($line) {
            $lastLine=$line
            if ($_ -is [Management.Automation.ErrorRecord] -and $_.FullyQualifiedErrorId -notmatch '^NativeCommandErrorMessage') {
                $lastError=$line
            }
            if ($line -match '^(INSTALLATION STOPPED|COMFY HI3D SETUP STOPPED|BLENDER SETUP STOPPED|PIXAL3D SETUP STOPPED|TOPOS SETUP STOPPED|HI3D SETUP STOPPED|MULTIVIEW TEXTURE SETUP STOPPED|ULTRATEX SETUP STOPPED|NATIVE WORKFLOWS SETUP STOPPED|Kimodo installation failed|UniMate installation failed|UniMate setup)\s*:') {
                $lastError=$line
            }
            Write-Host $line
        }
    }
    $code=$LASTEXITCODE
    if ($code -ne 0) {
        $detail=if ($lastError) {$lastError} else {$lastLine}
        throw "Component command exited with code $code. $detail"
    }
}

function Set-GuidedComponentResult([string]$Component,[string]$Status,[string]$Message) {
    $setupState.components[$Component]=@{status=$Status;message=$Message;checked_at=[DateTime]::UtcNow.ToString('o')}
    Save-GuidedSetupJson $setupStatePath $setupState
    Write-Host "$($Component): $Status. $Message"
}

function Invoke-GuidedComponent([string]$Component,[scriptblock]$Install,[scriptblock]$Verify,[string]$DeferredReason='') {
    if ($DeferredReason) {
        Set-GuidedComponentResult $Component 'deferred' $DeferredReason
        return
    }
    Set-GuidedComponentResult $Component 'installing' 'Checking prerequisites and existing files.'
    try {
        $verified=$false
        if ($Verify) {
            try { & $Verify; $verified=$true }
            catch { Write-Host "Existing $Component verification did not pass. Preparing only this component again." }
        }
        if (-not $verified) { & $Install }
        Set-GuidedComponentResult $Component 'ready' 'Verification completed.'
    } catch {
        Set-GuidedComponentResult $Component 'failed' $_.Exception.Message
    }
}

function Test-GuidedVcRuntime {
    # Query the 64-bit view even if a repair shortcut was started from a 32-bit host.
    $base=[Microsoft.Win32.RegistryKey]::OpenBaseKey([Microsoft.Win32.RegistryHive]::LocalMachine,[Microsoft.Win32.RegistryView]::Registry64)
    try {
        $key=$base.OpenSubKey('SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64')
        if (-not $key) { return $false }
        try {
            $version=$null
            return ($key.GetValue('Installed',0) -eq 1 -and
                    [version]::TryParse(([string]$key.GetValue('Version','')).TrimStart('v','V'),[ref]$version) -and
                    $version -ge [version]'14.44')
        } finally { $key.Dispose() }
    } finally { $base.Dispose() }
}

function Install-GuidedVcRuntime([string]$InstallRoot) {
    if (Test-GuidedVcRuntime) { return }
    $folder=Join-Path $InstallRoot '.downloads'
    [void][IO.Directory]::CreateDirectory($folder)
    if ((Get-Item -LiteralPath $folder -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'The Windows prerequisite download folder is redirected.'
    }
    $installer=Join-Path $folder ('microsoft-vc-'+[Guid]::NewGuid().ToString('N')+'.exe')
    try {
        Write-Host 'Downloading the Microsoft Visual C++ x64 runtime. Windows may ask for administrator approval.'
        Invoke-WebRequest -UseBasicParsing -Uri 'https://aka.ms/vc14/vc_redist.x64.exe' -OutFile $installer -TimeoutSec 120
        $signature=Get-AuthenticodeSignature -LiteralPath $installer
        if ($signature.Status -ne 'Valid' -or
            $signature.SignerCertificate.Subject -notmatch '(^|,\s*)CN=Microsoft Corporation(,|$)') {
            throw 'Microsoft Visual C++ signature verification failed. The downloaded file was not executed.'
        }
        try { $process=Start-Process -FilePath $installer -ArgumentList '/install','/passive','/norestart' -Verb RunAs -Wait -PassThru }
        catch { throw 'Windows did not grant permission to install Microsoft Visual C++ x64. Workshop remains available.' }
        if ($process.ExitCode -in @(1641,3010)) {
            throw 'Microsoft Visual C++ requests a Windows restart. Restart, then open Repair or resume components.'
        }
        if (-not (Test-GuidedVcRuntime)) {
            throw "Microsoft Visual C++ x64 is not ready (installer exit $($process.ExitCode))."
        }
    } finally {
        if (Test-Path -LiteralPath $installer -PathType Leaf) { Remove-Item -LiteralPath $installer -Force -ErrorAction SilentlyContinue }
    }
}

function Invoke-GuidedGenerationProfiles([string[]]$ProfileIds,[string[]]$AcceptedTerms) {
    $terms=Get-SetupProfileTerms
    $needed=@($ProfileIds | ForEach-Object {$profileOptions.$_.terms} | Sort-Object -Unique)
    foreach ($id in $AcceptedTerms) {
        if ($id -cnotin $needed) { throw "Agreement $id does not apply to a selected generation profile." }
    }
    foreach ($id in $needed) {
        $term=$terms[$id]
        if ($id -ne 'meshlib') {
            $printed=Join-Path $InstallRoot $term.Path
            if ((Get-FileHash -LiteralPath $printed -Algorithm SHA256).Hash -cne $term.Revision) {
                throw "The packaged $id agreement differs from the verified revision."
            }
        } else { $printed=$term.Path }
        $explicit=$id -cin $AcceptedTerms
        if (-not $explicit -and $ReviewLicenses -and -not (Test-SetupProfileConsent $setupState.licenses $id $term)) {
            Write-Host "Read the $id terms at $printed"
            $explicit=Read-GuidedConsent 'Type ACCEPT to accept these terms or leave blank to defer the affected profiles'
        }
        if ($explicit) { $setupState.licenses[$term.Key]=$term.Revision }
    }
    Save-GuidedSetupJson $setupStatePath $setupState
    foreach ($id in $ProfileIds) {
        $profile=$profileOptions.$id
        $reason=''
        if (-not (Test-SetupProfileHardware $probe $profile.hardware)) {
            $reason="The selected GPU does not meet the requirements for $($profile.name)."
        }
        $missing=@($profile.terms | Where-Object {-not (Test-SetupProfileConsent $setupState.licenses $_ $terms[$_])})
        if ($missing.Count) { $reason='Review these model agreements before installing: '+($missing -join ', ')+'.' }
        $arguments=@('-B','-u',(Join-Path $InstallRoot 'installer\install_generation_profiles.py'),
            '--root',$InstallRoot,'--profiles',$id,'--accept-model-licenses')
        if ($probe.Gpu.Uuid) { $arguments+=@('--gpu-uuid',$probe.Gpu.Uuid) }
        if ($probe.Blender.Ready) { $arguments+=@('--blender',$probe.Blender.Path) }
        Invoke-GuidedComponent $id {
            Install-GuidedVcRuntime $InstallRoot
            Invoke-GuidedSetupCommand $nativePython $arguments
        } {Invoke-GuidedSetupCommand $nativePython ($arguments+@('--verify-only'))} $reason
    }
}

function Invoke-GuidedSetup {
    param(
        [Parameter(Mandatory=$true)][string]$InstallRoot,
        [string]$RequestedComponents='',
        [string]$AcceptedProfileTerms='',
        [switch]$ReplaceGenerationProfiles,
        [string]$BlenderPath='',
        [string]$GpuUuid='',
        [string]$WslDistribution='',
        [switch]$Retry,
        [switch]$NeedsWorkshop,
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
        [switch]$ReviewLicenses
    )
    $env:UV_LINK_MODE='copy'
    $env:UV_NO_CACHE='1'
    . (Join-Path $PSScriptRoot 'Setup-Preflight.ps1')
    $profileOptions=Get-SetupProfileOptions
    $activeProfileIds=@($profileOptions.PSObject.Properties.Name)
    $setupOrder=@('workshop','blender','animations','workshop-cuda','topos','hi3d','multiview-texture','ultratex','unirig','kimodo','unimate')+$activeProfileIds
    $setupStatePath=Join-Path $InstallRoot 'config\component-install.json'
    $setupState=Read-GuidedSetupJson $setupStatePath
    if ($setupState.Count -and $setupState.schema -ne 1) { throw 'Unsupported component setup receipt. Existing settings were preserved.' }
    $setupState.schema=1
    foreach ($section in @('components','licenses')) {
        $entries=@{}
        if ($setupState[$section]) {
            foreach ($entry in $setupState[$section].PSObject.Properties) { $entries[$entry.Name]=$entry.Value }
        }
        $setupState[$section]=$entries
    }
    $requested=@($RequestedComponents -split ',' | ForEach-Object {$_.Trim().ToLowerInvariant()} | Where-Object {$_})
    $previous=@(ConvertTo-SetupCurrentRequests $setupState.requested | Select-Object -Unique)
    if ($Retry -and -not $requested.Count) { $requested=$previous }
    $requested=@(ConvertTo-SetupCurrentRequests $requested | Select-Object -Unique)
    if ($ReplaceGenerationProfiles) { $previous=@($previous | Where-Object {$_ -notin $activeProfileIds}) }
    $setupState.requested=$previous
    if ($WithKimodo) { $requested+=@('kimodo') }
    if ($WithUniMate) { $requested+=@('unimate') }
    if ($SkipUniMate) {
        $requested=@($requested | Where-Object { $_ -ne 'unimate' })
        $setupState.requested=@($setupState.requested | Where-Object { $_ -ne 'unimate' })
    }
    if ($SkipTopos) {
        $requested=@($requested | Where-Object { $_ -ne 'topos' })
        $setupState.requested=@($setupState.requested | Where-Object { $_ -ne 'topos' })
    }
    if ($SkipStandardAnimations) {
        $requested=@($requested | Where-Object { $_ -ne 'animations' })
        $setupState.requested=@($setupState.requested | Where-Object { $_ -ne 'animations' })
    }
    if ($SkipHi3d) {
        $requested=@($requested | Where-Object { $_ -ne 'hi3d' })
        $setupState.requested=@($setupState.requested | Where-Object { $_ -ne 'hi3d' })
    }
    if ($SkipMultiviewTexture) {
        $requested=@($requested | Where-Object { $_ -ne 'multiview-texture' })
        $setupState.requested=@($setupState.requested | Where-Object { $_ -ne 'multiview-texture' })
    }
    if ($SkipUltraTex) {
        $requested=@($requested | Where-Object { $_ -ne 'ultratex' })
        $setupState.requested=@($setupState.requested | Where-Object { $_ -ne 'ultratex' })
    }
    foreach ($name in $requested) {
        if ($name -notin $setupOrder) { throw "Unknown setup component: $name." }
    }
    if (@($requested | Where-Object { $_ -in @('hi3d','multiview-texture','ultratex','topos') }).Count) { $requested+=@('workshop-cuda') }
    $selected=@($setupOrder | Where-Object {$_ -in $requested})
    $setupState.requested=@($setupOrder | Where-Object {$_ -in $selected -or $_ -in $setupState.requested})
    Save-GuidedSetupJson $setupStatePath $setupState

    $setupConfigPath=Join-Path $InstallRoot 'config\runtime.json'
    $config=Read-GuidedSetupJson $setupConfigPath
    $probeArgs=@{InstallRoot=$InstallRoot}
    if ($GpuUuid) { $probeArgs.GpuUuid=$GpuUuid }
    if ($BlenderPath) { $probeArgs.BlenderPath=$BlenderPath }
    if ($WslDistribution) { $probeArgs.WslDistribution=$WslDistribution }
    $probe=Get-SetupPreflight @probeArgs
    if ($BlenderPath -and -not $probe.Blender.Ready) { throw $probe.Blender.Status }
    if ($probe.Blender.Ready) { $config.blender_path=$probe.Blender.Path }
    if ($probe.WSL.Ready) { $config.wsl_distribution=$probe.WSL.Distribution }
    if ($probe.Gpu.Supported -and @($selected | Where-Object {$_ -notin @('workshop','blender','animations','kimodo','unimate')}).Count) {
        if ($config.gpu_uuid -and $config.gpu_uuid -cne $probe.Gpu.Uuid) {
            foreach ($name in ($setupOrder | Where-Object {$_ -ne 'kimodo'})) {
                if ($setupState.components.ContainsKey($name)) {
                    Set-GuidedComponentResult $name 'deferred' 'GPU selection changed. Run Repair or resume components to verify it on the new GPU.'
                }
            }
        }
        $config.gpu_uuid=$probe.Gpu.Uuid
        $config.gpu_profile=$probe.Gpu.Profile
        if ($probe.Gpu.WindowsRuntime) { $config.windows_runtime=$probe.Gpu.WindowsRuntime }
        else { $config.Remove('windows_runtime') }
        if ($probe.Gpu.UniRigRuntime) { $config.unirig_runtime=$probe.Gpu.UniRigRuntime }
        else { $config.Remove('unirig_runtime') }
    }
    if ($config.Count) { Save-GuidedSetupJson $setupConfigPath $config }

    $windowsPowerShell=Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $bootstrapArgs=@('-NoLogo','-NoProfile','-ExecutionPolicy','Bypass','-File',(Join-Path $InstallRoot 'Install-Studio.ps1'),'-NoLaunch')
    $nativePython=Join-Path $InstallRoot '.venv\Scripts\python.exe'
    $kimodoSetup=Join-Path $PSScriptRoot 'Install-Kimodo.ps1'
    $workshopInstall={Invoke-GuidedSetupCommand $windowsPowerShell ($bootstrapArgs+@('-WorkshopOnly'))}
    $workshopVerify={Invoke-GuidedSetupCommand $windowsPowerShell ($bootstrapArgs+@('-WorkshopOnly','-VerifyOnly'))}
    if ($NeedsWorkshop -or 'workshop' -in $selected -or $setupState.components.workshop.status -ne 'ready') {
        Invoke-GuidedComponent 'workshop' $workshopInstall $workshopVerify
        if ($setupState.components.workshop.status -ne 'ready') {
            throw 'Workshop preparation failed. See logs/component-setup.log and open Repair or resume components from the Start menu.'
        }
    }

    if ('blender' -in $selected) {
        $portableBlender=Join-Path $InstallRoot '.tools\blender-5.2.5\blender.exe'
        $blenderArgs=@('-B','-u',(Join-Path $InstallRoot 'installer\install_blender.py'),'--root',$InstallRoot)
        if ($probe.Blender.Ready) {
            Set-GuidedComponentResult 'blender' 'ready' 'An existing Blender installation was reused.'
        } else {
            Invoke-GuidedComponent 'blender' {Install-GuidedVcRuntime $InstallRoot; Invoke-GuidedSetupCommand $nativePython $blenderArgs} {
                Invoke-GuidedSetupCommand $nativePython ($blenderArgs+@('--verify-only'))
            }
            if ($setupState.components.blender.status -eq 'ready') {
                $probe.Blender=Test-SetupBlender -Path $portableBlender
                if (-not $probe.Blender.Ready) {
                    Set-GuidedComponentResult 'blender' 'failed' $probe.Blender.Status
                } else {
                    $config.blender_path=$probe.Blender.Path
                    Save-GuidedSetupJson $setupConfigPath $config
                }
            }
        }
    }

    $animationArgs=@('-B',(Join-Path $InstallRoot 'installer\setup.py'),'--animations-only')
    $animationsInstall={Invoke-GuidedSetupCommand $nativePython $animationArgs}
    $animationsVerify={Invoke-GuidedSetupCommand $nativePython ($animationArgs+@('--verify-only'))}
    if ('animations' -in $selected) { Invoke-GuidedComponent 'animations' $animationsInstall $animationsVerify }

    if ($probe.Gpu.VramNotice) { Write-Host $probe.Gpu.VramNotice }
    $gpuReason=if ($probe.Gpu.Supported) {''} else {$probe.Gpu.Status}
    if ('workshop-cuda' -in $selected) {
        $cudaArgs=@('-B','-u',(Join-Path $InstallRoot 'installer\install_profile_high_detail.py'),'--cuda-only')
        Invoke-GuidedComponent 'workshop-cuda' {Invoke-GuidedSetupCommand $nativePython $cudaArgs} {
            Invoke-GuidedSetupCommand $nativePython ($cudaArgs+@('--verify-only'))
        } $gpuReason
    }
    if ('topos' -in $selected) {
        $toposReason=$gpuReason
        if (-not $toposReason -and $setupState.components['workshop-cuda'].status -ne 'ready') {
            $toposReason='Prepare the Workshop CUDA runtime on the selected GPU first.'
        }
        $toposSetup=Join-Path $InstallRoot 'installer\install_topos.py'
        $toposInstall={Invoke-GuidedSetupCommand $nativePython @('-B','-u',$toposSetup)}
        $toposVerify={Invoke-GuidedSetupCommand $nativePython @('-B','-u',$toposSetup,'--verify-only')}
        Invoke-GuidedComponent 'topos' $toposInstall $toposVerify $toposReason
    }
    $generationProfiles=@($selected | Where-Object {$_ -in $activeProfileIds})
    $accepted=@($AcceptedProfileTerms -split ',' | Where-Object {$_})
    if ($generationProfiles.Count -or $accepted.Count) {
        Invoke-GuidedGenerationProfiles $generationProfiles $accepted
    }

    if ('hi3d' -in $selected) {
        $hi3dReason=if ($probe.Hi3D.Supported) {''} else {$probe.Hi3D.Status}
        if ($probe.Hi3D.VramNotice) { Write-Host $probe.Hi3D.VramNotice }
        if (-not $hi3dReason -and $setupState.components['workshop-cuda'].status -ne 'ready') {
            $hi3dReason='Prepare the Workshop CUDA runtime on the selected GPU first.'
        }
        $hi3dLicense=Join-Path $InstallRoot 'licenses\Hi3D-1.0-LICENSE.md'
        $hi3dHash=(Get-FileHash -LiteralPath $hi3dLicense -Algorithm SHA256).Hash
        if ($ReviewLicenses -and $setupState.licenses.hi3d -cne $hi3dHash) {
            Write-Host "Hi3D, DINOv2 and CLIP model terms: $hi3dLicense"
            $AcceptHi3dModelLicenses=Read-GuidedConsent 'After reading the model terms, type ACCEPT to accept them, or leave blank to defer this component'
        }
        if ($AcceptHi3dModelLicenses) {
            $setupState.licenses.hi3d=$hi3dHash
            Save-GuidedSetupJson $setupStatePath $setupState
        }
        if (-not $hi3dReason -and $setupState.licenses.hi3d -cne $hi3dHash) {
            $hi3dReason='The Hi3D, DINOv2 and CLIP terms have not been accepted. Run Setup and select Hi3D again.'
        }
        $hi3dSetup=Join-Path $InstallRoot 'installer\install_hi3d.py'
        $hi3dInstall={Invoke-GuidedSetupCommand $nativePython @('-B','-u',$hi3dSetup,'--accept-model-licenses','--migrate-default-storage')}
        $hi3dVerify={Invoke-GuidedSetupCommand $nativePython @('-B','-u',$hi3dSetup,'--verify-only','--migrate-default-storage')}
        Invoke-GuidedComponent 'hi3d' $hi3dInstall $hi3dVerify $hi3dReason
    }

    if ('multiview-texture' -in $selected) {
        $textureReason=if ($probe.MultiviewTexture.Supported) {''} else {$probe.MultiviewTexture.Status}
        if ($probe.MultiviewTexture.VramNotice) { Write-Host $probe.MultiviewTexture.VramNotice }
        if (-not $textureReason -and $setupState.components['workshop-cuda'].status -ne 'ready') {
            $textureReason='Prepare the Workshop CUDA runtime on the selected GPU first.'
        }
        $textureLicense=Join-Path $InstallRoot 'licenses\Stable-Diffusion-2.1-OpenRAIL++-M.txt'
        $textureHash=(Get-FileHash -LiteralPath $textureLicense -Algorithm SHA256).Hash
        if ($ReviewLicenses -and $setupState.licenses.multiview_texture -cne $textureHash) {
            Write-Host "Stable Diffusion 2.1 and MV-Adapter model terms: $textureLicense"
            $AcceptMultiviewTextureModelLicenses=Read-GuidedConsent 'After reading the model terms, type ACCEPT to accept them, or leave blank to defer this component'
        }
        if ($AcceptMultiviewTextureModelLicenses) {
            $setupState.licenses.multiview_texture=$textureHash
            Save-GuidedSetupJson $setupStatePath $setupState
        }
        if (-not $textureReason -and $setupState.licenses.multiview_texture -cne $textureHash) {
            $textureReason='The Stable Diffusion 2.1 and MV-Adapter terms have not been accepted. Run Setup and select multiview texture refinement.'
        }
        $textureSetup=Join-Path $InstallRoot 'installer\install_multiview_texture.py'
        $textureInstall={Invoke-GuidedSetupCommand $nativePython @('-B','-u',$textureSetup,'--accept-model-licenses')}
        $textureVerify={Invoke-GuidedSetupCommand $nativePython @('-B','-u',$textureSetup,'--verify-only')}
        Invoke-GuidedComponent 'multiview-texture' $textureInstall $textureVerify $textureReason
    }

    if ('ultratex' -in $selected) {
        $ultraTexReason=if ($probe.UltraTex.Supported) {''} else {$probe.UltraTex.Status}
        Write-Host $probe.UltraTex.Guidance
        if (-not $ultraTexReason -and $setupState.components['workshop-cuda'].status -ne 'ready') {
            $ultraTexReason='Prepare the Workshop CUDA runtime on the selected GPU first.'
        }
        if (-not $ultraTexReason) {
            try {
                $ultraTexLicense=Join-Path $InstallRoot 'licenses\FLUX.2-klein-base-9B-LICENSE.md'
                $ultraTexHash=(Get-FileHash -LiteralPath $ultraTexLicense -Algorithm SHA256).Hash
                if ($ultraTexHash -cne (Read-SetupGpuManifest).ultratex.license_sha256) {
                    throw 'The packaged FLUX.2 [klein] 9B model terms could not be verified. Use the complete Setup package.'
                }
                if ($ReviewLicenses -and $setupState.licenses.ultratex -cne $ultraTexHash) {
                    Write-Host "FLUX.2 Klein 9B non-commercial model terms: $ultraTexLicense"
                    $AcceptUltraTexModelLicenses=Read-GuidedConsent 'After reading the terms, type ACCEPT to accept them, or leave blank to defer this component'
                }
                if ($AcceptUltraTexModelLicenses) {
                    $setupState.licenses.ultratex=$ultraTexHash
                    Save-GuidedSetupJson $setupStatePath $setupState
                }
                if ($setupState.licenses.ultratex -cne $ultraTexHash) {
                    $ultraTexReason='The FLUX.2 [klein] 9B model terms have not been accepted. Run Setup again to select UltraTex.'
                }
            } catch { $ultraTexReason=$_.Exception.Message }
        }
        $ultraTexSetup=Join-Path $InstallRoot 'installer\install_ultratex.py'
        $ultraTexInstall={Invoke-GuidedSetupCommand $nativePython @('-B','-u',$ultraTexSetup,'--accept-model-licenses')}
        $ultraTexVerify={Invoke-GuidedSetupCommand $nativePython @('-B','-u',$ultraTexSetup,'--verify-only')}
        Invoke-GuidedComponent 'ultratex' $ultraTexInstall $ultraTexVerify $ultraTexReason
    }

    if ('unirig' -in $selected) {
        $rigReason=$gpuReason
        if (-not $rigReason -and -not $probe.Gpu.UniRigSupported) {
            $rigReason=if ($probe.Gpu.UniRigStatus) { $probe.Gpu.UniRigStatus } else { 'This test build has no validated UniRig wheels for the selected GPU.' }
        }
        if (-not $rigReason -and -not $probe.Blender.Ready) { $rigReason=$probe.Blender.Status }
        if (-not $rigReason -and -not $probe.WSL.Ready) { $rigReason=$probe.WSL.Status }
        if (-not $rigReason) {
            $wsl=(Get-Command wsl.exe -ErrorAction SilentlyContinue).Source
            if (-not $wsl) { $rigReason='WSL is unavailable. Install and initialize Ubuntu 22.04 under WSL2, then resume UniRig.' }
            else {
                $test=Invoke-SetupProcess -FilePath $wsl -Arguments @('-d',$probe.WSL.Distribution,'--exec','true') -TimeoutSeconds 20
                if ($test.ExitCode -ne 0) { $rigReason='Open and finish the first-run setup of the selected WSL2 distribution, then resume UniRig.' }
            }
        }
        $rigArgs=$bootstrapArgs+@('-RigOnly','-WslDistribution',$probe.WSL.Distribution)
        $rigInstall={Invoke-GuidedSetupCommand $windowsPowerShell $rigArgs}
        $rigVerify={Invoke-GuidedSetupCommand $windowsPowerShell ($rigArgs+@('-VerifyOnly'))}
        Invoke-GuidedComponent 'unirig' $rigInstall $rigVerify $rigReason
    }
    if ('kimodo' -in $selected) {
        $kimodoHash=(Get-FileHash -LiteralPath (Join-Path $InstallRoot 'installer\kimodo-manifest.json') -Algorithm SHA256).Hash
        if ($AcceptKimodoModelLicenses) {
            $setupState.licenses.kimodo=$kimodoHash
            Save-GuidedSetupJson $setupStatePath $setupState
        }
        $kimodoArgs=@('-NoLogo','-NoProfile','-ExecutionPolicy','Bypass','-File',$kimodoSetup,'-InstallRoot',$InstallRoot)
        if ($setupState.licenses.kimodo -ceq $kimodoHash) { $kimodoArgs+=@('-AcceptModelLicenses') }
        Invoke-GuidedComponent 'kimodo' {
            Invoke-GuidedSetupCommand $windowsPowerShell $kimodoArgs
            $kimodo=Read-GuidedSetupJson (Join-Path $InstallRoot 'config\generated-animation-runtime.json')
            if (-not $kimodo.enabled) { throw 'Kimodo is not enabled in the existing runtime settings.' }
            $setupState.licenses.kimodo=$kimodoHash
        }
    }
    if ('unimate' -in $selected) {
        $uniMateReason=''
        try {
            $uniMateHash=Get-SetupUniMateManifestHash
            if ($AcceptUniMateModelLicenses) {
                $setupState.licenses.unimate=$uniMateHash
                Save-GuidedSetupJson $setupStatePath $setupState
            }
            if (-not $probe.UniMate.Supported) { $uniMateReason=$probe.UniMate.Status }
        } catch { $uniMateReason=$_.Exception.Message }
        Invoke-GuidedComponent 'unimate' {
            if ($setupState.licenses.unimate -cne $uniMateHash) {
                Write-Host 'UniMate v3 motion model (non-commercial CC BY-NC 4.0): https://huggingface.co/Linzhan/UniMate/blob/174fc755ec248d0c98f27759b7a95648e7f05905/LICENSE'
                Write-Host 'FLAN-T5 text encoder (Apache 2.0): https://huggingface.co/google/flan-t5-base/blob/7bcac572ce56db69c1ea7c8af255c5d7c9672fc2/README.md'
                if (-not (Read-GuidedConsent 'After reading both model terms, type ACCEPT to install UniMate for non-commercial use')) {
                    throw 'UniMate model terms were not accepted. Rerun Setup or Repair or resume components to try again.'
                }
                $setupState.licenses.unimate=$uniMateHash
                Save-GuidedSetupJson $setupStatePath $setupState
            }
            Write-Host "Preparing UniMate in WSL distribution: $($probe.UniMate.Distribution)"
            $uniMateArgs=@('-u',(Join-Path $InstallRoot 'installer\install_unimate.py'),'--install-root',$InstallRoot,
                '--distribution',$probe.UniMate.Distribution,'--accept-model-licenses')
            Invoke-GuidedSetupCommand $nativePython $uniMateArgs
            $uniMate=Read-GuidedSetupJson (Join-Path $InstallRoot 'runtime\unimate\local.json')
            if ($uniMate.enabled -isnot [bool]) { throw 'UniMate did not return verified local runtime settings. Run Repair or resume components again.' }
            if (-not $uniMate.enabled) { Write-Host 'The existing disabled UniMate preference was preserved.' }
        } $null $uniMateReason
    }
    $pending=@($selected | Where-Object {$setupState.components[$_].status -ne 'ready'})
    if ($pending.Count) {
        Write-Host ('Components to resume: '+($pending -join ', ')+'. Open Repair or resume components from the Start menu.')
        return 3
    }
    Write-Host 'The selected components are ready.'
    return 0
}
