# Run via check_access.py --test-rsdb. Uses the installed database component's
# public surface, independently of ReliaSoftAPI.Repository's private session.
param(
    [Parameter(Mandatory = $true)][string]$Folder,
    [Parameter(Mandatory = $true)][ValidateSet('Repository','RSDB')][string]$Mode
)
$ErrorActionPreference = 'Stop'
$demoHash = '82c017208017944f9d5f322f7fee35174f0938459fc4f29284b962e9bd24b071'
$stage = 'checking the disposable sample'
$cn = $null
$repo = $null

function Set-Stage([string]$Name) {
    $script:stage = $Name
    Write-Host "STEP $Name"
}

function Test-DemoEffect($connection) {
    if (-not $connection.Connected) { throw 'No connection' }
    Write-Host 'Connected through RSDB.'
    if ($connection.UserID -le 0 -or -not $connection.UserCanAccessProject(1, $connection.UserID)) {
        Write-Host 'STOP Project 1 access was not confirmed.'
        return $false
    }
    # The spelling of this indexed property is from the 2023 assembly.
    $rights = $connection.get_UserProjectPermisions(1)
    if ($rights -notcontains [RSOfficeDataStructures.DBEnums.Permission]::Read) {
        Write-Host 'STOP Read permission was not confirmed.'
        return $false
    }
    $script:stage = 'reading effect 1'
    $read = $connection.CreateCommand('SELECT [Dsc] FROM [fmEffect] WHERE [AnalysisID] = 1 AND [EffectID] = 1')
    try {
        if ($read.ExecuteScalar() -cne 'Effect 1') {
            Write-Host 'STOP Unexpected sample description.'
            return $false
        }
        Write-Host 'PASS Direct read of Effect 1.'
        $script:stage = 'checking edit permission'
        if ($connection.IsAccessDBReadOnly -or $connection.TransactionInProgress -or
            $rights -notcontains [RSOfficeDataStructures.DBEnums.Permission]::EditCreateProjectItems) {
            Write-Host 'STOP Edit permission or writable idle session was not confirmed.'
            return $false
        }
        $script:stage = 'starting a transaction'
        $tx = $read.Connection.BeginTransaction()
        try {
            $read.Transaction = $tx
            $script:stage = 'updating one effect'
            $write = $read.Connection.CreateCommand()
            try {
                $write.Transaction = $tx
                $write.CommandText = 'UPDATE [fmEffect] SET [Dsc] = ? WHERE [AnalysisID] = 1 AND [EffectID] = 1'
                $text = 'Effect 1 - rollback test'
                $param = $write.CreateParameter()
                $param.ParameterName = 'description'
                $param.DbType = [System.Data.DbType]::String
                $param.Size = 64
                $param.Value = $text
                [void]$write.Parameters.Add($param)
                if ($write.ExecuteNonQuery() -ne 1) { throw 'Unexpected row count' }
                $script:stage = 'reading the edit in the transaction'
                if ($read.ExecuteScalar() -cne $text) { throw 'Unexpected edit' }
                Write-Host 'PASS Direct update and read-back in the same transaction.'
            } finally { $write.Dispose() }
        } finally {
            $previous = $script:stage
            $script:stage = 'rolling back'
            try { $tx.Rollback() } finally { $tx.Dispose() }
            $script:stage = $previous
        }
        $script:stage = 'checking the rollback'
        $read.Transaction = $null
        if ($read.ExecuteScalar() -cne 'Effect 1') { throw 'Rollback verification failed' }
        Write-Host 'PASS Rollback restored Effect 1.'
        return $true
    } finally { $read.Dispose() }
}

try {
    if ([IntPtr]::Size -ne 4) { throw 'Expected 32-bit Windows PowerShell' }
    $path = Join-Path $Folder 'RSDatabase1.rsr23'
    if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $demoHash) {
        throw 'Unexpected sample'
    }
    # Even a manual invocation with the original folder must never open the source in RSDB.
    $copy = Join-Path $Folder (([Guid]::NewGuid().ToString('N')) + '.rsr23')
    [IO.File]::Copy($path, $copy, $false)
    $stage = 'finding ReliaSoft 2023'
    $dirs = @($env:XFMEA_API_DIR)
    if (-not $env:XFMEA_API_DIR) {
        foreach ($root in @(${env:ProgramFiles(x86)}, $env:ProgramFiles, $env:ProgramW6432)) {
            if ($root) { $dirs += Join-Path $root 'ReliaSoft\ReliaSoft 2023' }
        }
    }
    $install = $dirs | Where-Object {
        $_ -and (Test-Path -LiteralPath (Join-Path $_ 'RSDB.DLL') -PathType Leaf) -and
        (Test-Path -LiteralPath (Join-Path $_ 'RSOfficeDataStructures.DLL') -PathType Leaf)
    } | Select-Object -First 1
    if (-not $install) {
        Write-Host 'Set XFMEA_API_DIR to your trusted installed ReliaSoft 2023 folder.'
        exit 2
    }
    $stage = 'loading the installed libraries'
    Add-Type -AssemblyName System.Data
    [void][Reflection.Assembly]::LoadFrom((Join-Path $install 'RSOfficeDataStructures.DLL'))
    $lib = [Reflection.Assembly]::LoadFrom((Join-Path $install 'RSDB.DLL'))
    $version = $lib.GetName().Version
    Write-Host "RSDB $version"
    if ($version.Major -ne 23) { throw 'Expected RSDB 23' }
    if ($Mode -eq 'Repository') {
        Set-Stage 'loading the installed ReliaSoft API'
        [void][Reflection.Assembly]::LoadFrom((Join-Path $install 'ReliaSoftAPI23.dll'))
        $repo = [ReliaSoftAPI.Repository]::new()
        Set-Stage 'opening a copy with Repository.ConnectToAccessRepository'
        if (-not $repo.ConnectToAccessRepository($copy)) {
            Write-Host 'STOP The official API did not open the demo.'
            exit 1
        }
        Set-Stage 'selecting project 1 through the API'
        if (-not $repo.Project.SetCurrentProject(1)) {
            Write-Host 'STOP The official API could not select project 1.'
            exit 1
        }
        Write-Host 'PASS Official API opened the demo and selected project 1.'
    } else {
        Set-Stage 'preparing Access configuration and temporary backup folder'
        $backup = Join-Path $Folder 'Backup'
        [void][IO.Directory]::CreateDirectory($backup)
        # Use the public configuration overload used by the 2023 API. Leave
        # optional profile details empty and retain the normal user login.
        $config = [RSDB.Utilities+DBConfig]::new(
            [RSOfficeDataStructures.Enums.ConnectionType]::Access, [string]$copy,
            '', '', 0, '', $false, '', '', '', $false, $false, '', $false, $false)
        $settings = [RSDB.Settings]::new('', '', '', '', '', '', '', $true, $backup, 3)
        Set-Stage 'opening a separate RSConnection with the default login'
        $cn = [RSDB.RSConnection]::new([RSOfficeDataStructures.DBEnums.AppTypeID]::SynthesisAPI,
            $config, $settings, $true, $false, $false, $true, '', $false)
        Set-Stage 'checking connection and project access'
        if (-not (Test-DemoEffect $cn)) { exit 1 }
    }
} catch {
    $err = $_.Exception.GetBaseException()
    Write-Host ("FAIL during {0} ({1} 0x{2:X8})" -f $stage, $err.GetType().Name, $err.HResult)
    if ($err -is [NullReferenceException]) {
        # Method names help locate initialization failures without logging
        # paths, argument values, or exception messages.
        $trace = [System.Diagnostics.StackTrace]::new($err, $false)
        foreach ($frame in ($trace.GetFrames() | Select-Object -First 5)) {
            $method = $frame.GetMethod()
            if ($method -and $method.DeclaringType) {
                Write-Host ("  at {0}.{1}" -f $method.DeclaringType.FullName, $method.Name)
            }
        }
    }
    if ($err -is [IO.FileNotFoundException] -or $err -is [IO.FileLoadException]) {
        if ($err.FileName) { Write-Host ("Missing or incompatible component: " + [IO.Path]::GetFileName($err.FileName)) }
    }
    if ($err -is [System.Data.OleDb.OleDbException]) {
        foreach ($detail in $err.Errors) {
            Write-Host ("NativeError={0} SQLState={1}" -f $detail.NativeError, $detail.SQLState)
        }
    }
    exit 1
} finally {
    if ($null -ne $repo) { $repo.DisconnectFromRepository() }
    if ($null -ne $cn) { $cn.Dispose() }
    # The Python parent removes the entire temporary folder after this process exits.
}
[IO.File]::WriteAllText((Join-Path $Folder "$Mode.passed"), 'PASS')
