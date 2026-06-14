param(
    [string]$BaseUrl = "http://127.0.0.1:8000",
    [string]$Username = "admin",
    [string]$Password = "admin"
)

$ErrorActionPreference = "Stop"

function Invoke-ChargingApi {
    param(
        [string]$Method,
        [string]$Path,
        [object]$Body = $null,
        [string]$Token = ""
    )

    $headers = @{}
    if ($Token) {
        $headers.Authorization = "Bearer $Token"
    }

    $json = $null
    if ($null -ne $Body) {
        $json = $Body | ConvertTo-Json -Depth 20
    }

    $response = Invoke-RestMethod -Method $Method -Uri "$BaseUrl$Path" -Headers $headers -ContentType "application/json" -Body $json
    if (-not $response.ok) {
        throw $response.error
    }
    return $response.data
}

Write-Host "Logging in as $Username ..."
$login = Invoke-ChargingApi -Method "POST" -Path "/api/login" -Body @{ username = $Username; password = $Password }
$token = $login.token

Write-Host "Generating single extension dispatch demo..."
Invoke-ChargingApi -Method "POST" -Path "/api/demo/extension-single" -Body @{} -Token $token | Out-Null

Write-Host "Generating batch extension dispatch demo..."
$batch = Invoke-ChargingApi -Method "POST" -Path "/api/demo/extension-batch" -Body @{} -Token $token

Write-Host "Extension dispatch demo generated."
Write-Host "Batch id: $($batch.batch.active_id)"
Write-Host "Required vehicles: $($batch.batch.required_vehicle_count)"
Write-Host "Planned backlog vehicles: $($batch.batch.backlog_count)"
Write-Host "Open or refresh $BaseUrl and enter the acceptance demo tab to inspect the result."
