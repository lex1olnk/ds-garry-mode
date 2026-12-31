param(
    [Parameter(Mandatory = $true)][string]$Url,
    [Parameter(Mandatory = $true)][string]$Token,
    [Parameter(Mandatory = $true)][string]$DiscordId,
    [ValidateSet("dead", "alive")][string]$State = "dead"
)

$body = @{
    token      = $Token
    discord_id = $DiscordId
    alive      = ($State -eq "alive")
} | ConvertTo-Json -Compress

Invoke-RestMethod -Method Post -Uri $Url -ContentType "application/json" -Body $body
