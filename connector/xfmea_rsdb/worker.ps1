# Private worker for xfmea_rsdb.bridge. Receives parameterized commands over stdin.
param([string]$FilePath, [int]$ProjectId, [switch]$Writable)
$ErrorActionPreference = 'Stop'
$cn = $anchor = $tx = $null
$stage = 'loading ReliaSoft 2023'

function Send-Reply($message) {
    $json = ConvertTo-Json -InputObject $message -Compress -Depth 8
    $bytes = [Text.Encoding]::UTF8.GetBytes($json)
    [Console]::WriteLine('XFMEA ' + [Convert]::ToBase64String($bytes))
    [Console]::Out.Flush()
}

function Confirm-Access {
    if (-not $cn.Connected -or $cn.UserID -le 0 -or
        -not $cn.UserCanAccessProject($ProjectId, $cn.UserID)) {
        throw 'Project access unavailable'
    }
    $rights = $cn.get_UserProjectPermisions($ProjectId)
    if ($rights -notcontains [RSOfficeDataStructures.DBEnums.Permission]::Read) {
        throw 'Read access unavailable'
    }
    if ($Writable -and ($cn.IsAccessDBReadOnly -or $cn.TransactionInProgress -or
        $rights -notcontains [RSOfficeDataStructures.DBEnums.Permission]::EditCreateProjectItems)) {
        throw 'Edit access unavailable'
    }
}

function Invoke-Statement($request) {
    $cmd = $anchor.Connection.CreateCommand()
    try {
        if ($null -ne $tx) { $cmd.Transaction = $tx }
        $cmd.CommandText = $request.sql
        foreach ($binding in $request.bindings) {
            $p = $cmd.CreateParameter()
            $p.ParameterName = 'p' + $cmd.Parameters.Count
            $p.DbType = [System.Data.DbType]$binding.type
            $v = $binding.value
            if ($null -eq $v) { $p.Value = [DBNull]::Value }
            elseif ($binding.type -eq 'DateTime') {
                $p.Value = [datetime]::ParseExact($v, 'yyyyMMddHHmmss', [Globalization.CultureInfo]::InvariantCulture)
            } else { $p.Value = $v }
            if ($binding.type -eq 'String') { $p.Size = [Math]::Max(1, ([string]$v).Length) }
            [void]$cmd.Parameters.Add($p)
        }
        if ($request.op -eq 'write') {
            if (-not $Writable -or $null -eq $tx -or $cmd.CommandText -notmatch '^(UPDATE|INSERT INTO) ') {
                throw 'Invalid write'
            }
            if ($cmd.ExecuteNonQuery() -ne 1) { throw 'Unexpected affected row count' }
            return @{written = 1}
        }
        if ($cmd.CommandText -notmatch '^SELECT ') { throw 'Invalid query' }
        $reader = $cmd.ExecuteReader()
        try {
            $rows = [Collections.Generic.List[object]]::new()
            while ($reader.Read()) {
                $row = [object[]]::new($reader.FieldCount)
                [void]$reader.GetValues($row)
                for ($i = 0; $i -lt $row.Length; $i++) {
                    if ($row[$i] -is [DBNull]) { $row[$i] = $null }
                }
                $rows.Add($row)
            }
            return @{rows = $rows.ToArray()}
        } finally { $reader.Dispose() }
    } finally { $cmd.Dispose() }
}

try {
    if ([IntPtr]::Size -ne 4 -or $ProjectId -le 0) { throw 'Invalid host or project' }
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
    if (-not $install) { throw 'Missing installed libraries' }
    Add-Type -AssemblyName System.Data
    [void][Reflection.Assembly]::LoadFrom((Join-Path $install 'RSOfficeDataStructures.DLL'))
    $lib = [Reflection.Assembly]::LoadFrom((Join-Path $install 'RSDB.DLL'))
    if ($lib.GetName().Version.Major -ne 23) { throw 'Expected RSDB 23' }
    $stage = 'opening the working copy'
    $backup = Join-Path (Split-Path -Parent $FilePath) 'Backup'
    [void][IO.Directory]::CreateDirectory($backup)
    $config = [RSDB.Utilities+DBConfig]::new(
        [RSOfficeDataStructures.Enums.ConnectionType]::Access, $FilePath,
        '', '', 0, '', $false, '', '', '', $false, $false, '', $false, $false)
    $settings = [RSDB.Settings]::new('', '', '', '', '', '', '', $true, $backup, 3)
    $cn = [RSDB.RSConnection]::new([RSOfficeDataStructures.DBEnums.AppTypeID]::SynthesisAPI,
        $config, $settings, $true, $false, $false, $true, '', $false)
    $stage = 'checking project permissions'
    Confirm-Access
    $anchor = $cn.CreateCommand('SELECT 1')
    Send-Reply @{user = $cn.UserID}
    while ($null -ne ($line = [Console]::ReadLine())) {
        $stage = 'reading command'
        $request = ConvertFrom-Json -InputObject $line
        $stage = $request.op
        if ($stage -eq 'close') {
            if ($null -ne $tx) { throw 'Transaction still open' }
            $anchor.Dispose()
            $anchor = $null
            $cn.Dispose()
            $cn = $null
            Send-Reply @{closed = $true}
            break
        }
        switch ($stage) {
            'query' { Send-Reply (Invoke-Statement $request) }
            'write' { Send-Reply (Invoke-Statement $request) }
            'begin' {
                if (-not $Writable -or $null -ne $tx) { throw 'Invalid transaction' }
                Confirm-Access
                $tx = $anchor.Connection.BeginTransaction()
                Send-Reply @{ok = $true}
            }
            'commit' {
                $tx.Commit()
                $tx.Dispose()
                $tx = $null
                Send-Reply @{ok = $true}
            }
            'rollback' {
                $tx.Rollback()
                $tx.Dispose()
                $tx = $null
                Send-Reply @{ok = $true}
            }
            default { throw 'Unknown request' }
        }
    }
} catch {
    $err = $_.Exception.GetBaseException()
    $msg = "RSDB failed during {0} ({1} 0x{2:X8})" -f $stage, $err.GetType().Name, $err.HResult
    if ($err -is [System.Data.OleDb.OleDbException]) {
        foreach ($detail in $err.Errors) { $msg += " SQLState=$($detail.SQLState) NativeError=$($detail.NativeError)" }
    }
    Send-Reply @{error = $msg}
    exit 1
} finally {
    if ($null -ne $tx) { try { $tx.Rollback() } finally { $tx.Dispose() } }
    if ($null -ne $anchor) { $anchor.Dispose() }
    if ($null -ne $cn) { $cn.Dispose() }
}
