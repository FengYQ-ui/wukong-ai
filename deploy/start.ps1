$env:PATH = 'E:\Docker\Desktop\resources\bin;' + $env:PATH
docker compose -f "$PSScriptRoot\compose.local.json" up -d

