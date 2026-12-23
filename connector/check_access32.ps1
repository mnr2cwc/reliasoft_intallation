# Run through check_access.py --test-32. Only disposable demo copies are accepted.
param([Parameter(Mandatory = $true)][string]$Folder)
$ErrorActionPreference = 'Stop'
if ([IntPtr]::Size -ne 4) { throw 'Expected 32-bit Windows PowerShell.' }
Add-Type -AssemblyName System.Data

$providers = 'Microsoft.ACE.OLEDB.16.0', 'Microsoft.ACE.OLEDB.12.0', 'Microsoft.Jet.OLEDB.4.0'
$demoHash = '82c017208017944f9d5f322f7fee35174f0938459fc4f29284b962e9bd24b071'
$query = 'SELECT [Dsc] FROM [fmEffect] WHERE [EffectID] = 1'
$edited = 'Effect 1 - temporary check'

function Test-EffectCopy([string]$Provider, [string]$FilePath) {
    $options = New-Object System.Data.OleDb.OleDbConnectionStringBuilder
    $options.Provider = $Provider
    $options.DataSource = $FilePath
    $options['OLE DB Services'] = -2
    $stage = 'open'
    try {
        foreach ($expected in @('Effect 1', $edited)) {
            $db = New-Object System.Data.OleDb.OleDbConnection
            try {
                $db.ConnectionString = $options.ConnectionString
                $db.Open()
                $cmd = $db.CreateCommand()
                try {
                    $cmd.CommandText = $query
                    if ($cmd.ExecuteScalar() -cne $expected) {
                        Write-Host "$Provider unexpected effect during $stage"
                        return $false
                    }
                    if ($expected -ceq $edited) { return $true }
                    Write-Host "$Provider read Effect 1"
                    $stage = 'update'
                    $cmd.CommandText = 'UPDATE [fmEffect] SET [Dsc] = ? WHERE [EffectID] = 1'
                    $param = $cmd.Parameters.Add('description', [System.Data.OleDb.OleDbType]::VarWChar, 64)
                    $param.Value = $edited
                    if ($cmd.ExecuteNonQuery() -ne 1) {
                        Write-Host "$Provider unexpected update count"
                        return $false
                    }
                    $stage = 'reopen and verify'
                } finally { $cmd.Dispose() }
            } finally { $db.Dispose() }
        }
    } catch {
        $err = $_.Exception.GetBaseException()
        Write-Host ("{0} failed during {1} ({2} 0x{3:X8})" -f $Provider, $stage, $err.GetType().Name, $err.HResult)
        return $false
    }
}

for ($i = 0; $i -lt $providers.Count; $i++) {
    $path = Join-Path $Folder "sample$i.mdb"
    if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $demoHash) {
        throw 'The temporary file does not match the original demo.'
    }
    if (Test-EffectCopy $providers[$i] $path) {
        Write-Host "PASS 32-bit $($providers[$i]) read, edited and reopened the temporary effect."
        exit 0
    }
}
exit 1
