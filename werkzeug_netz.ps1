# Prüft beim Bauen, ob die App etwas ins Internet überträgt. Braucht Administratorrechte (auf GitHub vorhanden).
#   -Start                            Aufzeichnung einschalten, bevor die App zum ersten Mal läuft
#   -Gegenprobe <Ordner>              baut absichtlich eine Verbindung auf: Sie muss später gefunden werden
#   -Auswerten <Ordner>               Fehler, wenn ein Programm aus dem Ordner (oder eines, das es gestartet hat) nach außen wollte
param([switch]$Start, [string]$Gegenprobe, [string]$Auswerten)
$ErrorActionPreference = "Stop"
$merker = Join-Path $env:RUNNER_TEMP "netz-beginn.txt"
$probe = "netz-gegenprobe.exe"
$dns = "Microsoft-Windows-DNS-Client/Operational"

if ($Start) {
    # Kennungen statt Namen: die Namen hängen von der Sprache des Systems ab
    foreach ($art in "{0CCE9226-69AE-11D9-BED3-505054503030}", "{0CCE922B-69AE-11D9-BED3-505054503030}") {      # Verbindungen, neue Programme
        auditpol /set /subcategory:$art /success:enable /failure:enable | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Aufzeichnung lässt sich nicht einschalten ($art)" }
    }
    wevtutil sl Security /ms:1073741824
    wevtutil sl $dns /e:true /ms:104857600
    if ($LASTEXITCODE -ne 0) { throw "Aufzeichnung der Namensabfragen lässt sich nicht einschalten" }
    (Get-Date).ToString("o") | Set-Content $merker
    Write-Output "Aufzeichnung läuft"
}

if ($Gegenprobe) {
    $kopie = Join-Path $Gegenprobe $probe
    Copy-Item "$env:SystemRoot\System32\curl.exe" $kopie
    & $kopie -s -o NUL --max-time 20 https://example.com
    Write-Output "Gegenprobe beendet mit $LASTEXITCODE"
    Start-Sleep 2
    Remove-Item $kopie
    exit 0
}

if ($Auswerten) {
    Start-Sleep 5                                                       # die letzten Einträge abwarten
    $beginn = [datetime](Get-Content $merker)
    $aeltester = (Get-WinEvent -LogName Security -Oldest -MaxEvents 1).TimeCreated
    $voll = (Get-WinEvent -ListLog Security).IsLogFull
    if ($aeltester -gt $beginn -or $voll) { throw "Die Aufzeichnung ist unvollständig" }
    # Ohne Laufwerk vergleichen: Windows schreibt hier \device\harddiskvolume4\users\...
    $ordner = (Get-Item $Auswerten).FullName.Substring(2).TrimEnd("\") + "\"
    $eigen = { param($pfad) "$pfad".IndexOf($ordner, [StringComparison]::OrdinalIgnoreCase) -ge 0 }

    # Programme aus dem Ordner und alles, was sie gestartet haben
    $programme = @{}
    foreach ($e in Get-WinEvent -FilterHashtable @{LogName = "Security"; Id = 4688; StartTime = $beginn} -Oldest) {
        $id, $pfad, $eltern = [long]$e.Properties[4].Value, $e.Properties[5].Value, [long]$e.Properties[7].Value
        if ((& $eigen $pfad) -or $programme.ContainsKey($eltern)) { $programme[$id] = $pfad } else { $programme.Remove($id) }
    }

    $funde, $intern = @(), 0
    foreach ($e in Get-WinEvent -FilterHashtable @{LogName = "Security"; Id = 5156, 5157; StartTime = $beginn} -Oldest) {
        $p = $e.Properties
        $id, $pfad, $ziel = [long]$p[0].Value, $p[1].Value, "$($p[5].Value)"
        if (-not ((& $eigen $pfad) -or $programme.ContainsKey($id))) { continue }
        if ($ziel -like "127.*" -or $ziel -eq "::1") { $intern++; continue }
        $funde += [pscustomobject]@{Zeit = $e.TimeCreated.ToString("HH:mm:ss"); Programm = Split-Path $pfad -Leaf; Ziel = "${ziel}:$($p[6].Value)"}
    }
    foreach ($e in Get-WinEvent -FilterHashtable @{LogName = $dns; Id = 3006; StartTime = $beginn} -Oldest -ErrorAction SilentlyContinue) {
        $name = "$($e.Properties[0].Value)".TrimEnd(".")
        if ($programme.ContainsKey([long]$e.ProcessId) -and $name -notin "localhost", $env:COMPUTERNAME) {
            $funde += [pscustomobject]@{Zeit = $e.TimeCreated.ToString("HH:mm:ss"); Programm = Split-Path $programme[[long]$e.ProcessId] -Leaf; Ziel = "Adresse gesucht: $name"}
        }
    }

    $absicht, $echt = @($funde | Where-Object Programm -eq $probe), @($funde | Where-Object Programm -ne $probe)
    Write-Output "Beobachtet: $(($programme.Values | ForEach-Object { Split-Path $_ -Leaf } | Sort-Object -Unique) -join ', '); $intern Verbindungen innerhalb des Computers"
    Write-Output "Gegenprobe:"; $absicht | Format-Table | Out-String | Write-Output
    if (-not ($absicht.Ziel -match ":443$") -or -not ($absicht.Ziel -match "example\.com")) { throw "Die Gegenprobe wurde nicht erkannt: Der Test ist kaputt" }
    if ($echt) {
        $echt | Format-Table | Out-String | Write-Output
        throw "Die App wollte $($echt.Count)-mal ins Internet. Diese Version wird nicht veröffentlicht."
    }
    Write-Output "Keine einzige Verbindung ins Internet"
}
