$urls = @(
  'https://www.autodesk.com/products/bim-360',
  'https://www.autodesk.com/solutions/aec/architecture-engineering-and-construction',
  'https://apps.autodesk.com/bim360/zh-CN/',
  'https://www.pwc.co.uk/issues-analysis/',
  'https://www.pwc.com/gx/en/issues-analysis.html',
  'https://www.pwc.co.uk/issues-and-analysis.html',
  'https://www.pwc.com/us/en/industries/financial-services/real-estate.html',
  'http://www.home-touch.cn/news/list_0_1.html',
  'http://www.home-touch.cn/news/?page=1'
)
$results = @()
foreach ($u in $urls) {
  try {
    $r = Invoke-WebRequest -Uri $u -UseBasicParsing -TimeoutSec 12 -MaximumRedirection 3 -ErrorAction Stop
    $hrefs = ($r.Content | Select-String -Pattern 'href="([^"]+)"' -AllMatches).Matches | ForEach-Object { $_.Groups[1].Value }
    $unique = ($hrefs | Sort-Object -Unique | Where-Object { $_ -notmatch '^(#|javascript:|/$|//)' }) -join ', '
    $results += [PSCustomObject]@{ URL=$u; Status=$r.StatusCode; Size=$r.Content.Length; Hrefs=$unique.Substring(0, [Math]::Min(500, $unique.Length)) }
  } catch {
    $results += [PSCustomObject]@{ URL=$u; Status='ERR'; Size=0; Hrefs=$_.Exception.Message.Substring(0, [Math]::Min(150, $_.Exception.Message.Length)) }
  }
}
$results | Format-Table -Wrap -AutoSize | Out-String -Width 400
