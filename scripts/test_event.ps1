param(
    [Parameter(Mandatory = $true)][string]$Url,
    [Parameter(Mandatory = $true)][string]$Token,
    [Parameter(Mandatory = $true)][string]$SteamId,
    [ValidateSet("dead", "alive")][string]$State = "dead"
)

# Sends the same snapshot the GMod addon sends. "alive" sends an empty dead list.
$dead = @()
if ($State -eq "dead") {
    $dead += @{ steamid = $SteamId; name = "TestPlayer" }
}
$players = @(@{ steamid = $SteamId; name = "TestPlayer" })

$body = @{
    token   = $Token
    dead    = $dead
    players = $players
} | ConvertTo-Json -Depth 5 -Compress

Invoke-RestMethod -Method Post -Uri $Url -ContentType "application/json" -Body $body
