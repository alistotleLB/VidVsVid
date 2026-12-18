# Writes the list of everything the installer puts on a computer (VidVsVid.files): one path per line, folders
# first and ending in "\". An update and the uninstaller remove exactly what this list names and nothing else.
# Run by installer\VidVsVid.nsi while it is compiled.
param([Parameter(Mandatory)][string]$Source, [Parameter(Mandatory)][string]$Out)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $Source).Path.TrimEnd('\') + '\'
$all = @(Get-ChildItem -LiteralPath $root -Recurse -Force | Sort-Object FullName)
$dirs = @($all | Where-Object { $_.PSIsContainer } | ForEach-Object { $_.FullName.Substring($root.Length) + '\' })
$files = @($all | Where-Object { -not $_.PSIsContainer } | ForEach-Object { $_.FullName.Substring($root.Length) })
if ($files.Count -eq 0) { throw "nothing to install in $root" }
$odd = @($dirs + $files | Where-Object { $_ -match '[^\x20-\x7e]' })
if ($odd.Count) { throw "the installer's list holds plain letters only: $($odd[0])" }
[IO.File]::WriteAllText($Out, (($dirs + $files) -join "`r`n") + "`r`n", [Text.Encoding]::ASCII)
